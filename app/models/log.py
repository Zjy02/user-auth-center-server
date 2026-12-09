"""日志表：登录日志（sys_login_log）与审计日志（sys_audit_log）。

**为什么现在建表、P5 才写入？**
表结构变更的成本（迁移脚本 + 线上 DDL + 索引重建）远高于"留个空表"。
这两张表的结构在设计阶段已经定稿，所以一次性建好，P5 只加写入逻辑。
注意：这里只是**预留结构**，不写任何业务逻辑 —— 和"提前写没用的代码"是两回事。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Index, Integer, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UtcDateTime, utc_now


class LoginLog(Base):
    """登录日志。每一次登录尝试（成功或失败）都记一条。

    安全价值：识别撞库/爆破（同一 IP 大量失败）、排查用户"我登不上"的投诉、
    以及事后审计"某账号在什么时候从哪登录过"。
    """

    __tablename__ = "sys_login_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # 用户不存在时也要记（user_id 为 NULL）—— "账号不存在"的尝试恰恰是撞库的信号
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, default=None, comment="用户 ID，账号不存在时为 NULL"
    )
    username: Mapped[str] = mapped_column(
        String(64), nullable=False, comment="尝试登录的账号（可能并不存在）"
    )
    ip: Mapped[str] = mapped_column(String(45), nullable=False, comment="来源 IP（45 位容纳 IPv6）")
    user_agent: Mapped[str] = mapped_column(
        String(512), nullable=False, default="", server_default="", comment="User-Agent"
    )
    success: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        comment="1=成功 0=失败（用 int 而非 bool，与 MySQL tinyint 对齐）",
    )
    reason: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        default="",
        server_default="",
        comment="失败原因，如 BAD_PASSWORD/LOCKED/DISABLED；仅内部可见",
    )
    duration_ms: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0", comment="处理耗时（毫秒）"
    )
    request_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="",
        server_default="",
        comment="链路 ID，便于与业务日志关联",
    )
    created_at: Mapped[datetime] = mapped_column(
        UtcDateTime, default=utc_now, nullable=False, comment="创建时间（UTC）"
    )

    # (user_id, created_at)：按用户查"最近登录"，且天然避免额外排序
    # created_at 单列索引：按时间范围清理/归档历史数据
    __table_args__ = (
        Index("ix_sys_login_log_user_created", "user_id", "created_at"),
        Index("ix_sys_login_log_created", "created_at"),
    )


class AuditLog(Base):
    """审计日志：记录管理端写操作，回答"谁在什么时候把什么改成了什么"。

    这是权限系统里最容易被忽略、出事时最救命的东西：没有它，
    你无法回答"这个超管权限是谁在什么时候加上去的"。
    """

    __tablename__ = "sys_audit_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    actor_type: Mapped[str] = mapped_column(
        String(16), nullable=False, comment="操作主体类型：user / client"
    )
    actor_id: Mapped[str] = mapped_column(
        String(64), nullable=False, comment="主体标识（用户 ID 或 client_id）"
    )
    action: Mapped[str] = mapped_column(
        String(64), nullable=False, comment="动作，如 user.update / role.assign"
    )
    resource: Mapped[str] = mapped_column(String(64), nullable=False, comment="资源类型")
    resource_id: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", server_default="", comment="资源 ID"
    )
    # MySQL 8 原生 JSON 列：存变更前后 diff。用 JSON 而非 TEXT 是为了将来能按键查询
    detail: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True, default=None, comment="变更详情（diff）"
    )
    ip: Mapped[str] = mapped_column(
        String(45), nullable=False, default="", server_default="", comment="来源 IP"
    )
    request_id: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", server_default="", comment="链路 ID"
    )
    created_at: Mapped[datetime] = mapped_column(
        UtcDateTime, default=utc_now, nullable=False, comment="创建时间（UTC）"
    )

    __table_args__ = (
        Index("ix_sys_audit_log_created", "created_at"),
        Index("ix_sys_audit_log_actor", "actor_type", "actor_id"),
        Index("ix_sys_audit_log_resource", "resource", "resource_id"),
    )
