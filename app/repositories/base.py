"""仓储基类：所有数据访问的公共能力（分页、计数、唯一键冲突识别）。

**为什么要有 Repository 层？**
如果 service 直接写 `session.execute(select(...))`，业务逻辑和 SQL 会缠在一起：
换索引、加软删除过滤、改表名时得到处改。Repository 把这层收口，好处是
"业务代码读起来像业务，数据访问只有一处需要懂 SQL"。

**Repository 层不许做的事**：抛业务异常、判权限、加密密码。
它只回答"数据长什么样"，不回答"业务上能不能做"。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Generic, TypeVar

from sqlalchemy import Select, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import ErrorCode
from app.core.exceptions import BizError
from app.models.base import Base

ModelT = TypeVar("ModelT", bound=Base)

# 唯一索引名 → 业务字段名的映射。
# 依赖 base.py 里的命名约定（uq_<表名>_<字段名>），所以名字是**可预测**的。
# 这就是"命名约定"的真实价值：它让"识别是哪个字段冲突"从字符串硬编码变成查表。
_UNIQUE_FIELD_BY_CONSTRAINT: dict[str, str] = {
    "uq_sys_user_username": "username",
    "uq_sys_user_email": "email",
    "uq_sys_user_phone": "phone",
    "uq_sys_permission_code": "code",
    "uq_sys_role_code": "code",
    "uq_sys_client_client_id": "client_id",
}


def unique_conflict_field(exc: IntegrityError) -> str | None:
    """从 MySQL 唯一键冲突异常里解析出"是哪个字段重复了"。

    MySQL 的错误文本形如：
        (1062, "Duplicate entry 'alice' for key 'sys_user.uq_sys_user_username'")
    PostgreSQL 则是 `duplicate key value violates unique constraint "..."`。
    两者都包含约束名，所以按约束名匹配即可跨库工作。

    返回 None 表示不是唯一键冲突（比如外键约束失败），由调用方决定怎么处理。
    """
    message = str(getattr(exc, "orig", exc))
    for constraint, field in _UNIQUE_FIELD_BY_CONSTRAINT.items():
        if constraint in message:
            return field
    return None


class BaseRepository(Generic[ModelT]):
    """通用仓储。子类只需声明 `model`，通用 CRUD 直接复用。"""

    model: type[ModelT]

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, pk: int) -> ModelT | None:
        """按主键查询。

        `session.get()` 会先查 identity map（同一 Session 内已加载的对象），
        命中就不发 SQL —— 这是 ORM 的"一级缓存"，在同一个请求里重复取同一行时很有用。
        """
        return await self.session.get(self.model, pk)

    async def count(self, stmt: Select[Any]) -> int:
        """统计某个查询的总行数（用于分页）。

        `order_by(None)` 很重要：COUNT 不需要排序，去掉能省一次排序开销；
        某些数据库还不允许在子查询里带 ORDER BY 的列不在 GROUP BY 中。
        """
        subquery = stmt.order_by(None).subquery()
        result = await self.session.execute(select(func.count()).select_from(subquery))
        return int(result.scalar_one())

    async def paginate(
        self, stmt: Select[Any], page: int, page_size: int
    ) -> tuple[Sequence[ModelT], int]:
        """分页查询，返回 (当前页数据, 总数)。

        先算总数再取数据：顺序反过来的话，极端并发下会出现"total 与 items 不一致"。
        （更严格的做法是在同一个事务快照里查，P6 优化时会讨论。）
        """
        total = await self.count(stmt)
        if total == 0:
            return [], 0
        result = await self.session.execute(stmt.limit(page_size).offset((page - 1) * page_size))
        # `.scalars()` 把"行元组"摊平成实体对象；显式标注是为了让类型检查器知道
        # 返回的是 Sequence[ModelT] 而不是 Sequence[tuple[ModelT]]
        rows: Sequence[ModelT] = result.scalars().all()
        return rows, total

    async def add(self, obj: ModelT) -> ModelT:
        """加入 Session 并立即 flush（拿到自增 ID），但**不 commit**。

        commit 的时机由 service 层的事务边界决定 —— 仓储不该自作主张提交，
        否则一次业务操作拆成多个事务，失败时无法整体回滚。
        """
        self.session.add(obj)
        await self.session.flush()
        return obj

    @staticmethod
    def raise_for_unique_conflict(exc: IntegrityError, messages: dict[str, str]) -> None:
        """把唯一键冲突翻译成业务异常。

        `messages` 形如 {"username": "用户名已被占用"}。没匹配上就原样抛出，
        让上层知道"这不是可预期的业务冲突"。
        """
        field = unique_conflict_field(exc)
        if field is None:
            raise exc
        raise BizError(
            ErrorCode.USER_ALREADY_EXISTS,
            messages.get(field, "数据已存在"),
            data={"field": field},
        ) from exc
