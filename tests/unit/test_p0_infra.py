"""单元测试：依赖探活逻辑（T-P0-06 ~ T-P0-09）。

这里全部用打桩，不连真实 MySQL/Redis：
    * 探活代码要处理的正是"连接失败/超时"这种分支，用真实服务很难稳定复现；
    * CI 不必起中间件容器，测试跑得快、失败原因单一。
真实连通性由 P0 测试文档里的手工验收项覆盖。
"""

from __future__ import annotations

from typing import Any

import pytest
from fakeredis.aioredis import FakeRedis

from app.infra.db import check_db
from app.infra.redis import check_redis


class _RaisingRedis:
    """模拟 Redis 宕机：任何命令都抛连接异常。"""

    async def ping(self) -> bool:
        raise ConnectionError("Redis connection refused")


class _FakeConnection:
    """模拟一条可用连接（异步上下文管理器 + execute）。"""

    async def __aenter__(self) -> _FakeConnection:
        return self

    async def __aexit__(self, *exc_info: Any) -> bool:
        return False

    async def execute(self, statement: Any) -> None:
        return None


class _HealthyEngine:
    def connect(self) -> _FakeConnection:
        return _FakeConnection()


class _BrokenEngine:
    def connect(self) -> _FakeConnection:
        raise OSError("Can't connect to MySQL server on '127.0.0.1'")


@pytest.fixture()
def fake_redis(monkeypatch: pytest.MonkeyPatch) -> FakeRedis:
    """用 fakeredis 顶替真实客户端：进程内的假 Redis，支持绝大多数命令。"""
    client = FakeRedis(decode_responses=True)
    monkeypatch.setattr("app.infra.redis.get_redis", lambda: client)
    return client


async def test_p0_06_check_redis_up(fake_redis: FakeRedis) -> None:
    """T-P0-06 Redis 可用 → True。"""
    assert await check_redis() is True


async def test_p0_07_check_redis_down(monkeypatch: pytest.MonkeyPatch) -> None:
    """T-P0-07 Redis 不可用 → 返回 False（而不是抛异常把健康检查打挂）。"""
    monkeypatch.setattr("app.infra.redis.get_redis", lambda: _RaisingRedis())
    assert await check_redis() is False


async def test_p0_08_check_db_up(monkeypatch: pytest.MonkeyPatch) -> None:
    """T-P0-08 MySQL 可用 → True。"""
    monkeypatch.setattr("app.infra.db.get_engine", lambda: _HealthyEngine())
    assert await check_db() is True


async def test_p0_09_check_db_down(monkeypatch: pytest.MonkeyPatch) -> None:
    """T-P0-09 MySQL 连不上 → False。"""
    monkeypatch.setattr("app.infra.db.get_engine", lambda: _BrokenEngine())
    assert await check_db() is False
