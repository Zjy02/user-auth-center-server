"""MySQL 连接：异步引擎、会话工厂、依赖注入入口、探活。

关键概念（初学最容易糊的地方）：

1. **Engine vs Session**
   Engine 是连接池（进程级、单例），Session 是一次"工作单元"（请求级）。
   Node 类比：Engine ≈ mysql2 的 Pool；Session ≈ 从池里借出连接后包一层事务/身份映射。

2. **为什么用 async 引擎 + aiomysql**
   认证中心几乎所有时间都花在等 IO（查库、查 Redis）。同步驱动会把 worker 的线程
   阻塞住，async 驱动在 await 期间可以让出事件循环处理别的请求。
   用 aiomysql（纯 Python，基于 PyMySQL）而不是 asyncmy（C 扩展），是为了避免在你机器上
   因缺少预编译 wheel 而编译失败。

3. **expire_on_commit=False**
   SQLAlchemy 默认 commit 后会把对象标记为过期，之后再访问属性会触发一次懒加载查询；
   在 async 下懒加载会直接抛 `MissingGreenlet` 异常。P0 先关掉它，P1 会配合 `selectinload`
   一起讲清楚这个坑。

4. **为什么用 lru_cache 而不是模块级变量**
   模块级变量在 import 时就会去连数据库/建连接池，测试无法替换、配置无法切换。
   lru_cache 让"第一次真正用到时才创建"，并且可以通过 `cache_clear()` 重建。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache

from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings
from app.core.context import get_request_id


@lru_cache(maxsize=1)
def get_engine() -> AsyncEngine:
    """创建（并缓存）异步引擎。注意：create_async_engine 只是建池子，**不会**立即连库。"""
    settings = get_settings()
    return create_async_engine(
        settings.database_url,
        echo=settings.db_echo,  # 打印 SQL，配合 LOG_LEVEL=DEBUG 看执行计划
        pool_pre_ping=settings.db_pool_pre_ping,  # 借出连接前 ping 一次，剔除被 MySQL 断掉的死连接
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        # MySQL 默认 wait_timeout=8h 会主动断空闲连接；recycle 比它小就能提前换新连接
        pool_recycle=settings.db_pool_recycle,
    )


@lru_cache(maxsize=1)
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """会话工厂：每来一个请求创建一个 Session。"""
    return async_sessionmaker(
        bind=get_engine(),
        expire_on_commit=False,  # 见文件头第 3 点
        autoflush=False,  # 不让 ORM 在查询前偷偷 flush，事务边界由 service 层显式控制
    )


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI 依赖：`session: AsyncSession = Depends(get_db)`。

    `async with` 保证请求结束（包括抛异常）时连接一定归还到池里。
    """
    session_factory = get_sessionmaker()
    async with session_factory() as session:
        yield session


async def check_db() -> bool:
    """MySQL 探活用：执行一次 SELECT 1。

    加了 `asyncio.timeout`：MySQL 网络不通时 TCP 握手可能挂十几秒，健康检查不能被它拖死，
    否则负载均衡会以为所有实例都挂了。超时即判定 down。
    """
    settings = get_settings()
    try:
        async with asyncio.timeout(settings.probe_timeout_seconds):
            async with get_engine().connect() as conn:
                await conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:  # noqa: BLE001 - 探活要吞掉所有异常，只回报 up/down
        logger.bind(request_id=get_request_id()).warning("MySQL 探活失败: {}", exc)
        return False


async def dispose_engine() -> None:
    """关闭连接池。必须在应用退出时调用，否则 MySQL 侧会堆积僵尸连接。"""
    if get_engine.cache_info().currsize:
        await get_engine().dispose()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()


@asynccontextmanager
async def transaction(session: AsyncSession) -> AsyncIterator[None]:
    """业务事务边界：正常结束 commit，出异常 rollback 后原样抛出。

    为什么不用 `async with session.begin()`？
        SQLAlchemy 2.0 的 Session 是"autobegin"的：执行第一条 SQL 时事务就已经开了。
        如果你在查询之后又 `session.begin()`，会报 "a transaction is already begun"。
        用显式 commit/rollback 包一层，既避免这个坑，又把事务边界表达得更直白。

    用法（**只在 service 层使用**，api/repository 层都不许开事务）::

        async with transaction(self.session):
            user = await self.users.add(User(...))
            await self.session.flush()
    """
    try:
        yield
        await session.commit()
    except Exception:
        await session.rollback()
        raise
