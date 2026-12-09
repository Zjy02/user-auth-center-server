"""ORM 基类与公共 Mixin。

这个文件决定了整个数据层"长什么样"，后面 7 个阶段的所有表都从这里继承。

三个关键决定（都是踩过坑才明白的）：

1. **命名约定（naming_convention）**
   MySQL 自动生成的索引/约束名（如 `username`、`sys_user_ibfk_1`）不可预测，
   而 Alembic 生成迁移、`downgrade()` 删除约束、以及我们识别"唯一键冲突"都要靠名字。
   统一约定后，`sys_user.username` 的唯一索引**一定**叫 `uq_sys_user_username`，
   于是 `IntegrityError` 里就能精确判断是哪个字段冲突（见 repositories/base.py）。

2. **时间统一用 naive UTC**
   MySQL 的 `DATETIME` 不带时区。如果一会儿存本地时间、一会儿存 UTC，跨时区/夏令时
   必然出错。这里规定：**应用层只写 UTC（`utc_now()`），只在展示时才转本地时区**。
   返回 naive 而不是 aware，是因为 MySQL 读回来也是 naive —— 保持一致，少一类
   `offset-naive and offset-aware datetimes can't be compared` 的运行时错误。

3. **软删除用 `deleted_at` 而不是 `is_deleted` 布尔**
   时间戳同时表达"删没删"和"什么时候删的"，便于追溯与定期物理清理；
   布尔值做不到，之后还得再加一列。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import DateTime, MetaData
from sqlalchemy.dialects.mysql import DATETIME as MYSQL_DATETIME
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# 约束/索引命名模板。column_0_N_name 表示"用前 N 个列名拼起来"。
# 例：uq_sys_user_username、ix_sys_user_status_created、fk_sys_user_role_user_id_sys_user
NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


# 毫秒精度的 DATETIME。
#
# ⚠️ 坑：`DateTime(3)` 里的 3 在 SQLAlchemy 中是 **timezone 参数**，不是小数秒精度！
#   写成 DateTime(3) 会得到 TIMEZONE=3（真值），迁移里生成 `DateTime(timezone=3)`，
#   而 MySQL 根本没有时区支持 —— 你想要的 DATETIME(3) 一秒精度都没得到。
#   正确写法是 MySQL 方言的 `DATETIME(fsp=3)`。
#
# `with_variant()` 让同一份模型在不同数据库上使用各自的实现：
#   MySQL → DATETIME(3)（毫秒）；其他库 → 默认 DateTime。这样将来接 SQLite 测试也不用改模型。
UtcDateTime: DateTime = DateTime().with_variant(MYSQL_DATETIME(fsp=3), "mysql")


def utc_now() -> datetime:
    """当前 UTC 时间（naive）。

    全项目**唯一**的取时间入口。不要写 `datetime.now()`（那是本地时间），
    也不要直接用 `datetime.utcnow()`（Python 3.12 起已标记废弃）。
    """
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。`metadata` 上的命名约定会被 Alembic 复用。"""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class TimestampMixin:
    """创建/更新时间。由 Python 侧赋值（而不是数据库默认值）。

    为什么不用 `server_default=CURRENT_TIMESTAMP`？
    * 数据库默认值依赖 MySQL 服务器的时区设置，换台机器就可能变成"本地时间"；
    * Python 侧默认值可以被测试固定（需要时可 monkeypatch `utc_now`），行为可预测。
    """

    created_at: Mapped[datetime] = mapped_column(
        UtcDateTime, default=utc_now, nullable=False, comment="创建时间（UTC）"
    )
    updated_at: Mapped[datetime] = mapped_column(
        UtcDateTime, default=utc_now, onupdate=utc_now, nullable=False, comment="更新时间（UTC）"
    )


class SoftDeleteMixin:
    """软删除：`deleted_at IS NULL` 表示未删除。

    好处：数据可追溯、可恢复；代价：**所有查询都必须记得加过滤条件**。
    为了不靠"记得"，仓储层统一提供 `not_deleted()` 条件函数（见 repositories/base.py）。
    """

    deleted_at: Mapped[datetime | None] = mapped_column(
        UtcDateTime, nullable=True, default=None, comment="软删除时间（UTC），非 NULL 表示已删除"
    )

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None
