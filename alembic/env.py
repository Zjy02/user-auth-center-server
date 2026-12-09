"""Alembic 环境配置（异步版）。

三个要点：

1. **URL 从应用配置读**，不写在 alembic.ini 里 —— 密码不能进 git，
   且同一套迁移要能在本地库 / 测试库 / CI 库上分别执行。
2. **必须 import app.models**（`from app.models import Base`）。Alembic 靠
   `Base.metadata` 比对差异；模型没被 import 就等于"这张表不存在"，
   autogenerate 会生成"删表"这种灾难性迁移。
3. **async 引擎要用 `run_sync` 执行同步的迁移上下文**：
   Alembic 内部仍是同步 API，异步驱动要靠 `connection.run_sync()` 桥接。
"""

from __future__ import annotations

import asyncio
import os
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from app.core.config import get_settings
from app.models import Base  # noqa: F401 —— 导入即注册全部表，别删

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_database_url() -> str:
    """解析数据库 URL：环境变量优先，其次应用配置。

    测试里会用 `ALEMBIC_DATABASE_URL` 指向 `auth_center_test`，
    避免把迁移"不小心"执行到开发库上。
    """
    return os.getenv("ALEMBIC_DATABASE_URL") or get_settings().database_url


def run_migrations_offline() -> None:
    """离线模式：只生成 SQL 不连库（`alembic upgrade head --sql`），用于 DBA 审核。"""
    context.configure(
        url=get_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        # compare_type：字段类型变更也能被 autogenerate 发现（默认不比较类型，容易漏）
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = get_database_url()

    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,  # 迁移是一次性操作，不需要连接池
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
