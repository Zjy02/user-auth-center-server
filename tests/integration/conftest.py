"""集成测试专用的夹具：真实 MySQL + 表结构 + 数据清理。

**为什么要用真实 MySQL 而不是 SQLite？**
认证中心的很多语义依赖 MySQL 特性：唯一索引冲突的具体错误码、`DATETIME(3)` 精度、
`utf8mb4` 排序规则、外键约束行为。用 SQLite 测出来"绿"，上线照样炸。
代价是测试需要本地 MySQL —— 这个代价我们接受（CI 里用 service 容器解决）。

**隔离策略：每个用例前清表**（而不是每个用例建库/回滚）。
为什么不回滚？接口内部会 commit（事务边界在 service 层），外层事务包不住它，
所以用"清表 + 真实提交"最贴近生产行为。
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from alembic import command

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# 清表顺序：先关联表，后主表（外键约束要求）。
# 用 DELETE 而不是 TRUNCATE：TRUNCATE 会被外键直接拒绝。
_CLEAN_ORDER = (
    "sys_user_role",
    "sys_role_permission",
    "sys_login_log",
    "sys_audit_log",
    "sys_user",
    "sys_role",
    "sys_permission",
    "sys_client",
)


@pytest.fixture(scope="session")
def schema() -> None:
    """把测试库升到最新表结构。

    直接用 Alembic 而不是 `Base.metadata.create_all()` —— 这样每次跑测试都**顺带验证了
    迁移脚本本身可用**。如果哪天模型改了却忘了写迁移，测试会立刻报错，
    而不是等到上线才发现"线上表缺一列"。
    """
    alembic_cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    command.upgrade(alembic_cfg, "head")


@pytest.fixture()
async def db_ready(schema: None) -> AsyncIterator[None]:
    """请求它的用例会得到一个**干净**的数据库。

    不设为 autouse：P0 的用例不需要数据库，不该被拖慢/拖挂。
    """
    from app.infra.db import get_engine

    async with get_engine().begin() as conn:
        for table in _CLEAN_ORDER:
            await conn.execute(text(f"DELETE FROM {table}"))
    yield


@pytest.fixture()
async def session() -> AsyncIterator[AsyncSession]:
    """一个普通会话，用于直接调用 service/seed 做断言。"""
    from app.infra.db import get_sessionmaker

    async with get_sessionmaker()() as db_session:
        yield db_session


@pytest.fixture()
def admin_headers() -> dict[str, str]:
    """管理端接口的临时认证头（P3 换成 Bearer token）。"""
    return {"X-Admin-Token": os.environ["ADMIN_BOOTSTRAP_TOKEN"]}


@pytest.fixture()
async def seeded(db_ready: None, session: AsyncSession) -> dict[str, int]:
    """灌入种子数据（权限/角色/超管），返回统计信息。"""
    from app.services.seed_service import seed_initial_data

    return await seed_initial_data(session)
