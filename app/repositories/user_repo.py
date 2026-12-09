"""用户仓储：把"用户相关的 SQL"全部收在这里。

调用方（service）看到的是 `get_active_or_404` 这种**业务语义**的方法名，
而不是 `select(User).where(...)` 的细节 —— 这是仓储层最大的价值。
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import or_, select

from app.core.constants import ErrorCode
from app.core.exceptions import BizError
from app.models.user import User
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    model = User

    async def get_by_username(self, username: str) -> User | None:
        """按用户名查（含已软删除的）。

        注册查重、未来登录都要用它。故意**不加删除过滤**：
        软删除用户的用户名在物理清理前仍然占用（需求 FR-1.6 的决策），
        所以"能不能注册"必须能看到已删除的那条。
        """
        result = await self.session.execute(select(User).where(User.username == username))
        return result.scalar_one_or_none()

    async def get_active(self, user_id: int) -> User | None:
        """按 ID 查**未删除**用户。管理端所有操作都必须走这个，防止操作到已删除数据。"""
        result = await self.session.execute(
            select(User).where(User.id == user_id, User.deleted_at.is_(None))
        )
        return result.scalar_one_or_none()

    async def get_active_or_404(self, user_id: int) -> User:
        """取不到就抛 404。

        为什么不返回 None 让 service 判空？因为"判空 + 抛异常"这个模式在 20 个接口里
        会重复 20 次；收到仓储里，service 代码更短，且不会出现"忘了判空导致 NoneType 报错"。
        """
        user = await self.get_active(user_id)
        if user is None:
            raise BizError(ErrorCode.NOT_FOUND, "用户不存在")
        return user

    async def list_page(
        self,
        page: int,
        page_size: int,
        *,
        keyword: str | None = None,
        status: int | None = None,
    ) -> tuple[Sequence[User], int]:
        """管理端用户列表：软删除过滤 + 关键词 + 状态筛选 + 按 ID 倒序。

        关键词同时匹配 username / nickname / email，三者任一命中即算。
        用 LIKE 'kw%' 前缀匹配（而不是 '%kw%' 前后都通配）：
        前缀匹配能走索引，前后通配必然全表扫 —— 数据量上万就能感觉到差别。
        """
        stmt = select(User).where(User.deleted_at.is_(None))

        if status is not None:
            stmt = stmt.where(User.status == status)

        if keyword:
            kw = keyword.strip()
            if kw:
                pattern = f"{kw}%"
                stmt = stmt.where(
                    or_(
                        User.username.like(pattern),
                        User.nickname.like(pattern),
                        User.email.like(pattern),
                    )
                )

        # ID 倒序 ≈ 创建时间倒序（自增主键），比按 created_at 排序更快且结果稳定
        stmt = stmt.order_by(User.id.desc())
        return await self.paginate(stmt, page, page_size)
