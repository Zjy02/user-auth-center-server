"""用户业务逻辑：注册、查询、修改、软删除。

**这一层是唯一允许开启事务的地方**（api 层不开、repository 层不开）。
理由：一个业务操作可能涉及多张表（用户 + 角色关联），事务边界必须和"业务操作"对齐；
放在更外层会太粗（一个请求包住无关操作），放在更内层会太细（无法整体回滚）。
"""

from __future__ import annotations

from loguru import logger
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import ErrorCode, RoleCode, UserStatus
from app.core.exceptions import BizError
from app.core.security import hash_password
from app.infra.db import transaction
from app.models.base import utc_now
from app.models.role import Role
from app.models.user import User, UserRole
from app.repositories.base import BaseRepository
from app.repositories.role_repo import RoleRepository
from app.repositories.user_repo import UserRepository
from app.schemas.user import UserAdminCreateIn, UserRegisterIn, UserUpdateIn

# 常见弱口令（P5 会替换成完整的 Top-10000 列表）。
# 现在只挡最离谱的几种：这类口令在任何一个泄露库里都排前几。
WEAK_PASSWORDS: frozenset[str] = frozenset(
    {
        "12345678",
        "123456789",
        "password",
        "password1",
        "passw0rd",
        "qwerty123",
        "abc12345",
        "admin123",
        "iloveyou",
        "11111111",
        "88888888",
    }
)

MIN_PASSWORD_LEN = 8
MAX_PASSWORD_LEN = 64


def validate_password_strength(password: str, username: str) -> None:
    """校验密码强度（P1 版：长度 + 与用户名关系 + 弱口令黑名单）。

    为什么放在 service 而不是 Pydantic 的 validator 里？
        这条规则需要 `username` 作为上下文，且 P5 会扩展成"可配置的策略 + 历史密码比对"。
        放进 schema 会让校验器越来越重且难以复用。

    为什么一次性返回**所有**不满足项？
        只报第一条的话，用户改完再提交还是报错，体验极差（"改一个报一个"是反模式）。
    """
    problems: list[str] = []

    if not (MIN_PASSWORD_LEN <= len(password) <= MAX_PASSWORD_LEN):
        problems.append(f"长度必须在 {MIN_PASSWORD_LEN}-{MAX_PASSWORD_LEN} 位之间")
    if password.lower() == username.lower():
        problems.append("密码不能与用户名相同")
    if username and username.lower() in password.lower():
        problems.append("密码不能包含用户名")
    if password.lower() in WEAK_PASSWORDS:
        problems.append("密码过于简单（常见弱口令）")

    if problems:
        raise BizError(
            ErrorCode.INVALID_PARAMS,
            "密码不符合要求",
            data={"field": "password", "reasons": problems},
        )


class UserService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.users = UserRepository(session)
        self.roles = RoleRepository(session)

    # ------------------------------------------------------------------ 注册
    async def register(self, payload: UserRegisterIn) -> User:
        """用户注册（公开接口）。

        关键点：**不做"先查重再插入"**。
        先查再插在并发下必然出问题（两个请求同时查到"不存在"，然后都插入成功）。
        正确做法是让数据库的唯一索引做最终裁决，捕获 `IntegrityError` 后翻译成 409。
        """
        return await self._create_user(
            username=payload.username,
            password=payload.password,
            email=payload.email,
            phone=payload.phone,
            nickname=payload.nickname,
            status=UserStatus.ACTIVE,
            role_codes=[RoleCode.USER],
        )

    async def create_by_admin(self, payload: UserAdminCreateIn) -> User:
        """管理端创建用户。

        与注册的差别：可以指定初始状态（例如直接建一个禁用账号），
        且不需要用户自己设密码（由管理员设置初始密码，用户下次登录后可改）。
        """
        return await self._create_user(
            username=payload.username,
            password=payload.password,
            email=payload.email,
            phone=payload.phone,
            nickname=payload.nickname,
            status=UserStatus(payload.status),
            role_codes=[RoleCode.USER],
        )

    async def _create_user(
        self,
        *,
        username: str,
        password: str,
        email: str | None,
        phone: str | None,
        nickname: str,
        status: UserStatus,
        role_codes: list[str],
    ) -> User:
        validate_password_strength(password, username)

        user = User(
            username=username,
            email=email,
            phone=phone,
            nickname=nickname,
            status=int(status),
            password_hash=hash_password(password),
            pwd_changed_at=utc_now(),
        )

        try:
            async with transaction(self.session):
                role_rows = await self.roles.get_by_codes(role_codes)
                if len(role_rows) != len(role_codes):
                    # 生产环境种子数据没跑时会走到这里：用户能注册成功但没有任何角色，
                    # 表现为"登录了但什么都干不了"。这种问题必须留痕，否则排查时毫无头绪。
                    logger.warning("注册时未找到默认角色 {}，请先执行 scripts/seed.py", role_codes)
                # 关联对象直接挂在待插入的用户上，SQLAlchemy 会在 flush 时按依赖顺序先写主表
                user.roles = list(role_rows)
                self.session.add(user)
                await self.session.flush()
        except IntegrityError as exc:
            # 唯一索引裁决：并发下的重复注册会走到这里，而不是 500
            BaseRepository.raise_for_unique_conflict(
                exc,
                {
                    "username": "用户名已被占用",
                    "email": "邮箱已被占用",
                    "phone": "手机号已被占用",
                },
            )
            raise  # 理论上到不了，raise_for_unique_conflict 要么抛业务异常要么原样抛出

        return user

    # ------------------------------------------------------------------ 查询
    async def get_user(self, user_id: int) -> User:
        return await self.users.get_active_or_404(user_id)

    async def list_users(
        self,
        *,
        page: int,
        page_size: int,
        keyword: str | None = None,
        status: int | None = None,
    ) -> tuple[list[User], int]:
        rows, total = await self.users.list_page(
            page=page, page_size=page_size, keyword=keyword, status=status
        )
        return list(rows), total

    # ------------------------------------------------------------------ 修改
    async def update_user(self, user_id: int, payload: UserUpdateIn) -> User:
        """部分更新。

        `exclude_unset=True` 是 PATCH 语义的核心：它只返回"客户端真的传了"的字段。
        没有它，`{"nickname": "x"}` 会把 email/phone 一起改成 None（把数据清空）。
        """
        user = await self.users.get_active_or_404(user_id)
        changes = payload.model_dump(exclude_unset=True)

        if not changes:
            raise BizError(ErrorCode.INVALID_PARAMS, "没有需要修改的字段")

        try:
            async with transaction(self.session):
                for field, value in changes.items():
                    setattr(user, field, value)
        except IntegrityError as exc:
            BaseRepository.raise_for_unique_conflict(
                exc, {"email": "邮箱已被占用", "phone": "手机号已被占用"}
            )
            raise

        return user

    async def soft_delete_user(self, user_id: int) -> None:
        """软删除：写 `deleted_at` 并同时禁用账号。

        为什么同时禁用？因为"已删除"的用户如果 status 还是启用态，
        任何漏了 `deleted_at` 过滤的查询都可能把它当成正常用户放进来。
        双保险的成本是一行代码，收益是少一类越权漏洞。

        注意：`username` 仍然被占用（唯一索引还在），这符合需求 FR-1.6 ——
        防止"删号后立刻被他人抢注"用于钓鱼。
        """
        user = await self.users.get_active_or_404(user_id)
        async with transaction(self.session):
            user.deleted_at = utc_now()
            user.status = int(UserStatus.DISABLED)

    async def unlock_user(self, user_id: int) -> User:
        """解锁账号（P5 的登录锁定功能会用到，先提供接口，避免那时再改表/改服务）。"""
        user = await self.users.get_active_or_404(user_id)
        async with transaction(self.session):
            user.locked_until = None
            user.failed_login_count = 0
        return user

    # ------------------------------------------------------------------ 角色
    async def assign_roles(self, user_id: int, role_codes: list[str]) -> User:
        """全量覆盖用户角色（P3 会加权限校验，这里先提供能力给种子数据/测试用）。"""
        user = await self.users.get_active_or_404(user_id)
        roles = await self.roles.get_by_codes(role_codes)
        found = {role.code for role in roles}
        missing = sorted(set(role_codes) - found)
        if missing:
            raise BizError(
                ErrorCode.INVALID_PARAMS,
                "存在不存在的角色",
                data={"missing": missing},
            )
        # 同样是"别碰 relationship"的坑：对已持久化对象 `user.roles = [...]` 会先加载旧集合。
        # 直接操作关联表最省事，也最容易看懂。
        async with transaction(self.session):
            await self.session.execute(delete(UserRole).where(UserRole.user_id == user.id))
            for role in roles:
                self.session.add(UserRole(user_id=user.id, role_id=role.id))

        # 提交后把关系重新加载一次，保证返回给调用方的数据里 roles 是最新的
        await self.session.refresh(user, ["roles"])
        return user


__all__ = ["UserService", "validate_password_strength", "Role", "WEAK_PASSWORDS"]
