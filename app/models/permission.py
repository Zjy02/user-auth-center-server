"""权限表（sys_permission）。

单独一个模块（而不是塞进 role.py）是为了让"角色"和"权限"这两件事在代码里也是分开的：
P3 会给权限维护单独开放接口，届时改动只影响本文件。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Integer, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UtcDateTime, utc_now


class Permission(Base):
    """一个可被授权的原子能力，权限码格式 `资源:动作`（如 user:read）。

    `type`：1=API 权限，2=菜单权限。P1 只用到 API 权限；菜单权限留给将来做前端动态菜单。
    `parent_id` 不建外键：权限树允许先建子再补父，且删除父节点时不该被数据库约束卡住，
    这层关系由业务代码（P3 的权限管理接口）维护。
    """

    __tablename__ = "sys_permission"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(
        String(64), nullable=False, comment="权限码 resource:action，全局唯一"
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="权限显示名")
    type: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=1, server_default="1", comment="1=API 2=菜单"
    )
    resource: Mapped[str] = mapped_column(String(64), nullable=False, comment="资源，如 user")
    action: Mapped[str] = mapped_column(String(64), nullable=False, comment="动作，如 read")
    parent_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, default=None, comment="父权限 ID（菜单树用）"
    )
    sort: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0", comment="排序值"
    )
    created_at: Mapped[datetime] = mapped_column(
        UtcDateTime, default=utc_now, nullable=False, comment="创建时间（UTC）"
    )

    # 显式写出约束名，便于在 IntegrityError 里精确判断冲突字段
    __table_args__ = (UniqueConstraint("code", name="uq_sys_permission_code"),)

    def __repr__(self) -> str:
        return f"<Permission code={self.code!r}>"
