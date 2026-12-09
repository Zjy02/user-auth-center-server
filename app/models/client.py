"""服务客户端表（sys_client）。

P1 只建表，P4 才开放管理接口与 client_credentials 流程。
为什么现在就建？表结构变更成本（迁移脚本 + 线上 DDL + 索引重建）远高于留个空表，
且该结构在设计阶段已定稿 —— 这是**预留结构**，不是提前写逻辑。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UtcDateTime


class Client(Base, TimestampMixin):
    """服务客户端（M2M 调用方），P4 开放管理接口与 client_credentials 流程。"""

    __tablename__ = "sys_client"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    client_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, comment="客户端标识（公开，可出现在日志里）"
    )
    # 只存哈希：数据库泄露时攻击者拿不到可用的 secret（与密码同级别对待）
    client_secret_hash: Mapped[str] = mapped_column(
        String(255), nullable=False, comment="sha256(secret)，不存明文"
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="客户端名称")
    description: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", server_default="", comment="说明"
    )
    # 空格分隔的权限码白名单，与 OAuth2 的 scope 语义一致
    scopes: Mapped[str] = mapped_column(
        String(512), nullable=False, default="", server_default="", comment="授权的 scope，空格分隔"
    )
    status: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=1, server_default="1", comment="1=启用 0=禁用"
    )
    secret_rotated_at: Mapped[datetime | None] = mapped_column(
        UtcDateTime, nullable=True, default=None, comment="最近一次重置 secret 的时间（UTC）"
    )
