"""角色表（sys_role）、权限表（sys_permission）与角色-权限关联表。

RBAC 的核心结构：用户 → 角色 → 权限，用户与角色、角色与权限都是多对多。
P1 只建表 + 灌种子数据，真正的鉴权逻辑在 P3。
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Boolean, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UtcDateTime, utc_now

if TYPE_CHECKING:
    from app.models.permission import Permission


class Role(Base, TimestampMixin):
    __tablename__ = "sys_role"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, comment="角色标识，如 super_admin"
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="角色显示名")
    description: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", server_default="", comment="说明"
    )
    # 内置角色不允许删除、不允许改 code，防止把系统锁死（P3 的接口层会校验）
    is_builtin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="1=内置角色"
    )
    sort: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0", comment="排序值，越小越靠前"
    )

    permissions: Mapped[list[Permission]] = relationship(
        "Permission", secondary="sys_role_permission", lazy="selectin"
    )

    def __repr__(self) -> str:
        return f"<Role id={self.id} code={self.code!r}>"


class RolePermission(Base):
    """角色-权限关联。"""

    __tablename__ = "sys_role_permission"

    role_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("sys_role.id", ondelete="CASCADE"), primary_key=True
    )
    permission_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("sys_permission.id", ondelete="CASCADE"),
        primary_key=True,
        # 同 UserRole.role_id：外键索引由 InnoDB 自动创建，不要重复声明
    )
    created_at: Mapped[datetime] = mapped_column(
        UtcDateTime, default=utc_now, nullable=False, comment="授权时间（UTC）"
    )
