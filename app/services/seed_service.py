"""种子数据：权限点、内置角色、超级管理员账号。

**为什么种子数据要写成"可重复执行"（幂等）？**
它会在这些场景被反复执行：新环境初始化、CI 跑测试前、改完权限清单后补数据。
如果脚本第一次跑成功、第二次报"重复键"，那它就只能用一次 —— 维护成本极高。

幂等策略：按业务唯一键（`code`）查询，存在就更新、不存在才插入。
"""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import RoleCode
from app.core.security import hash_password
from app.infra.db import transaction
from app.models.base import utc_now
from app.models.permission import Permission
from app.models.role import Role, RolePermission
from app.models.user import User, UserRole
from app.repositories.role_repo import RoleRepository
from app.repositories.user_repo import UserRepository

# (code, name, resource, action)
PERMISSION_SEEDS: list[tuple[str, str, str, str]] = [
    ("user:read", "用户查询", "user", "read"),
    ("user:write", "用户新增/修改", "user", "write"),
    ("user:delete", "用户删除", "user", "delete"),
    ("role:read", "角色查询", "role", "read"),
    ("role:write", "角色新增/修改/删除", "role", "write"),
    ("role:assign", "给用户分配角色", "role", "assign"),
    ("permission:read", "权限查询", "permission", "read"),
    ("permission:write", "权限维护", "permission", "write"),
    ("client:read", "服务客户端查询", "client", "read"),
    ("client:write", "服务客户端维护", "client", "write"),
    ("audit:read", "审计日志查询", "audit", "read"),
    ("system:manage", "系统运维（密钥轮换/缓存清理）", "system", "manage"),
]

# 超级管理员的通配权限码。P3 的鉴权逻辑遇到 `*` 直接放行全部权限。
SUPER_PERMISSION: tuple[str, str, str, str] = ("*", "全部权限（超级管理员）", "*", "*")

# (角色 code, 显示名, 是否内置, 排序, 拥有的权限码)
# 内置角色不可删除、不可改 code —— 否则可能把系统锁死（没有超管能进后台了）。
ROLE_SEEDS: list[tuple[str, str, bool, int, list[str]]] = [
    (RoleCode.SUPER_ADMIN, "超级管理员", True, 10, ["*"]),
    (
        RoleCode.ADMIN,
        "管理员",
        True,
        20,
        # 管理员拥有除"系统运维"外的全部业务权限：密钥轮换这类高危操作只给超管
        [code for code, *_ in PERMISSION_SEEDS if code != "system:manage"],
    ),
    (RoleCode.USER, "普通用户", True, 30, []),  # 只能访问"当前用户"接口，不需要权限码
]

DEFAULT_ADMIN_USERNAME = "admin"
# 仅作为初始口令；首次登录后应立即修改（P5 会加"默认口令未改禁止上线"的自检）
DEFAULT_ADMIN_PASSWORD = "Admin_12345678"


async def _ensure_permissions(session: AsyncSession) -> dict[str, Permission]:
    """把权限清单同步进库，返回 code → Permission 映射。"""
    existing_rows = await session.execute(select(Permission))
    existing = {perm.code: perm for perm in existing_rows.scalars().all()}

    for code, name, resource, action in [*PERMISSION_SEEDS, SUPER_PERMISSION]:
        perm = existing.get(code)
        if perm is None:
            perm = Permission(code=code, name=name, resource=resource, action=action)
            session.add(perm)
            existing[code] = perm
        else:
            # 已存在的只更新展示信息，不动 id —— 避免关联表被破坏
            perm.name = name
            perm.resource = resource
            perm.action = action

    await session.flush()  # 让新插入的权限拿到自增 ID，下面建关联时要用
    return existing


async def _ensure_roles(session: AsyncSession, perms: dict[str, Permission]) -> dict[str, Role]:
    """同步内置角色及其权限关联。"""
    existing_rows = await session.execute(select(Role))
    existing = {role.code: role for role in existing_rows.scalars().all()}

    for code, name, is_builtin, sort, permission_codes in ROLE_SEEDS:
        role = existing.get(code)
        if role is None:
            role = Role(code=code, name=name, is_builtin=is_builtin, sort=sort)
            session.add(role)
            existing[code] = role
        else:
            role.name = name
            role.is_builtin = is_builtin
            role.sort = sort
        await session.flush()

        # 权限关联采用"先清后建"：最简单也最不容易出错的全量同步方式。
        # 只在种子脚本里这么干（数据量小、低频执行）；接口层做全量覆盖时要用 diff。
        await session.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
        for permission_code in permission_codes:
            perm = perms[permission_code]
            session.add(RolePermission(role_id=role.id, permission_id=perm.id))
        await session.flush()

    return existing


async def _ensure_admin_user(
    session: AsyncSession,
    super_admin_role: Role,
    *,
    username: str,
    password: str,
) -> tuple[User, bool]:
    """确保超级管理员账号存在，且一定绑定了 super_admin 角色。返回 (用户, 是否新建)。"""
    users = UserRepository(session)
    user = await users.get_by_username(username)
    created = False

    if user is None:
        # 新建时可以安全地直接赋值 relationship：对象还是 transient 的，
        # 不会触发"读取旧集合"这种懒加载（那在 async 下会抛 MissingGreenlet）。
        user = User(
            username=username,
            nickname="超级管理员",
            password_hash=hash_password(password),
            is_superuser=True,
            pwd_changed_at=utc_now(),
            roles=[super_admin_role],
        )
        session.add(user)
        await session.flush()
        created = True
    else:
        # 已存在则只修正关键标记，**不重置密码**（否则每次跑脚本都会把线上口令改回去）
        user.is_superuser = True
        if user.deleted_at is not None:
            user.deleted_at = None

        # 这里是本阶段最容易踩的坑：对**已持久化**的对象读 `user.roles`
        # （也就是写 `if role not in user.roles`）
        # 会触发一次同步懒加载。在 async 会话里，这会直接抛
        #    MissingGreenlet: greenlet_spawn has not been called
        # 正确做法是显式查关联表（下面这样），或者 await session.refresh(user, ["roles"])。
        exists = await session.execute(
            select(UserRole).where(
                UserRole.user_id == user.id, UserRole.role_id == super_admin_role.id
            )
        )
        if exists.scalar_one_or_none() is None:
            session.add(UserRole(user_id=user.id, role_id=super_admin_role.id))
        await session.flush()

    return user, created


async def seed_initial_data(
    session: AsyncSession,
    *,
    admin_username: str = DEFAULT_ADMIN_USERNAME,
    admin_password: str = DEFAULT_ADMIN_PASSWORD,
) -> dict[str, int]:
    """执行种子数据初始化，返回统计信息（给脚本打印用）。

    整个过程放在**一个事务**里：要么全部成功，要么全部回滚 ——
    绝不能出现"权限建好了、角色没建"的中间态。
    """
    async with transaction(session):
        perms = await _ensure_permissions(session)
        roles = await _ensure_roles(session, perms)
        super_admin = roles[RoleCode.SUPER_ADMIN]
        _, admin_created = await _ensure_admin_user(
            session, super_admin, username=admin_username, password=admin_password
        )

    return {
        "permissions": len(perms),
        "roles": len(roles),
        "admin_created": int(admin_created),
    }


async def list_role_codes(session: AsyncSession) -> list[str]:
    """辅助函数：返回库里的角色 code 列表（测试与排查用）。"""
    repo = RoleRepository(session)
    return [role.code for role in await repo.list_all()]
