"""用户表（sys_user）与用户-角色关联表（sys_user_role）。

设计要点见注释；与需求 FR-1.*、设计文档 §9.2 对应。
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Boolean, ForeignKey, Index, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import UserStatus
from app.models.base import Base, SoftDeleteMixin, TimestampMixin, UtcDateTime, utc_now

if TYPE_CHECKING:  # 只为类型检查导入，运行时不导入，避免循环依赖
    from app.models.role import Role


class User(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "sys_user"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)

    # unique=True 会让 SQLAlchemy 创建唯一索引，并**按命名约定**命名为 uq_sys_user_username。
    # 注册时我们不做"先查再插"（并发下必翻车），而是直接插、捕获 IntegrityError 再判字段：
    # 名字可预测是这套做法的前提。
    username: Mapped[str] = mapped_column(
        String(32), unique=True, nullable=False, comment="登录名，4-32 位字母/数字/下划线/连字符"
    )
    # 可空且唯一：MySQL 的唯一索引允许多个 NULL，所以"邮箱可不填，填了就不能重复"天然成立。
    email: Mapped[str | None] = mapped_column(
        String(128), unique=True, nullable=True, default=None, comment="邮箱，可空"
    )
    phone: Mapped[str | None] = mapped_column(
        String(20), unique=True, nullable=True, default=None, comment="手机号，可空"
    )

    password_hash: Mapped[str] = mapped_column(
        String(255), nullable=False, comment="Argon2id 哈希；任何情况下都不存明文"
    )
    nickname: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", server_default="", comment="昵称"
    )
    status: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        default=UserStatus.ACTIVE,
        server_default=str(UserStatus.ACTIVE.value),
        comment="1=启用 0=禁用；禁用后应当立刻使会话失效（P2 实现）",
    )
    is_superuser: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
        comment="超级管理员，跳过权限校验",
    )
    # 令牌版本：+1 即可让该用户所有未过期的 access token 失效（P2 使用）
    token_version: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0", comment="令牌版本，用于全端登出"
    )

    # 以下三个字段 P5（安全加固）才真正使用，现在建表是为了避免后续频繁改表
    failed_login_count: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0", comment="连续登录失败次数"
    )
    locked_until: Mapped[datetime | None] = mapped_column(
        UtcDateTime, nullable=True, default=None, comment="锁定到期时间（UTC）"
    )
    pwd_changed_at: Mapped[datetime | None] = mapped_column(
        UtcDateTime, nullable=True, default=None, comment="最近一次改密时间（UTC）"
    )
    last_login_at: Mapped[datetime | None] = mapped_column(
        UtcDateTime, nullable=True, default=None, comment="最近登录时间（UTC）"
    )
    last_login_ip: Mapped[str | None] = mapped_column(
        String(45), nullable=True, default=None, comment="最近登录 IP（45 位可容纳 IPv6）"
    )

    # ⚠️ async 下必须显式指定加载策略！
    # 默认 lazy="select" 会在访问 user.roles 时触发同步查询 → 抛 MissingGreenlet。
    # lazy="selectin" 表示"查用户时顺手用一条 IN 查询把角色都捞出来"，可安全用于 async。
    # 代价：即使这次不用角色也会多一次查询 —— 相比线上 500 崩溃，这个代价可以接受。
    roles: Mapped[list[Role]] = relationship("Role", secondary="sys_user_role", lazy="selectin")

    # 常用查询组合：管理端按状态筛选 + 按创建时间排序
    __table_args__ = (Index("ix_sys_user_status_created", "status", "created_at"),)

    def __repr__(self) -> str:
        return f"<User id={self.id} username={self.username!r} status={self.status}>"


class UserRole(Base):
    """用户-角色关联（多对多）。

    用**映射类**而不是裸 Table，是为了将来能给关联本身加字段（如"授权人""过期时间"）。
    联合主键 (user_id, role_id) 天然去重，也天然形成"按用户查角色"的最左前缀索引。
    """

    __tablename__ = "sys_user_role"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("sys_user.id", ondelete="CASCADE"), primary_key=True
    )
    role_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("sys_role.id", ondelete="CASCADE"),
        primary_key=True,
        # 这里**不要**再写 index=True：
        # InnoDB 会为外键列自动创建索引（否则约束无法维护），再显式建一个就是重复索引 ——
        # 白占空间、拖慢写入，而且 downgrade 时 DROP INDEX 会报 1553
        # （"Cannot drop index ... needed in a foreign key constraint"）。
    )
    created_at: Mapped[datetime] = mapped_column(
        UtcDateTime, default=utc_now, nullable=False, comment="授权时间（UTC）"
    )
