"""角色仓储（P1 只用于种子数据与注册时分配默认角色，P3 大幅扩展）。"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select

from app.models.role import Role
from app.repositories.base import BaseRepository


class RoleRepository(BaseRepository[Role]):
    model = Role

    async def get_by_code(self, code: str) -> Role | None:
        result = await self.session.execute(select(Role).where(Role.code == code))
        return result.scalar_one_or_none()

    async def get_by_codes(self, codes: Sequence[str]) -> list[Role]:
        """一次查多个角色。

        为什么不用 for 循环逐个查？那是典型的 N+1 查询：10 个角色就 10 次往返。
        用 `in_` 一次拿回，是后端性能意识的基本功。
        """
        if not codes:
            return []
        result = await self.session.execute(select(Role).where(Role.code.in_(list(codes))))
        return list(result.scalars().all())

    async def list_all(self) -> list[Role]:
        result = await self.session.execute(select(Role).order_by(Role.sort, Role.id))
        return list(result.scalars().all())
