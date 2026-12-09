"""Redis 连接：异步客户端、探活、关闭。

Redis 在本项目里承担 5 件事（都是"必须有 TTL 或必须原子"的场景，数据库做不好）：

1. 刷新令牌存储（`auth:rt:*`）—— 依赖原生 TTL，链式轮换用 Lua 保证原子
2. access token 黑名单（`auth:bl:jti:*`）—— TTL 天然等于"令牌剩余寿命"
3. 权限缓存（`auth:perm:*`）—— 高频读、可容忍秒级不一致
4. 限流计数（`rate:*`）—— 必须原子自增/zset 滑动窗口
5. 登录锁定快速拦截（`lock:user:*`）

连接不上 Redis 时服务**不应完全不可用**：登录/鉴权会降级或报错，但 /health 仍应可用。
所以 Redis 客户端用"懒连接 + 探活"模式，而不是启动时强依赖（除非 STARTUP_CHECK_STRICT=true）。
"""

from __future__ import annotations

import asyncio
from functools import lru_cache

from loguru import logger
from redis.asyncio import Redis

from app.core.config import get_settings
from app.core.context import get_request_id


@lru_cache(maxsize=1)
def get_redis() -> Redis:
    """创建（并缓存）Redis 异步客户端。`from_url` 不建连接，第一次执行命令时才连。"""
    settings = get_settings()
    return Redis.from_url(
        settings.redis_url,
        # decode_responses=True：返回 str 而不是 bytes，省掉到处 .decode()（代价是丢失二进制语义，
        # 本项目只存 JSON/字符串，没有二进制数据，所以这个取舍是划算的）
        decode_responses=True,
        socket_connect_timeout=settings.probe_timeout_seconds,
        socket_timeout=settings.probe_timeout_seconds,
        # 长连接空闲被服务端断掉时，redis-py 会在下次命令时自动重连；
        # health_check_interval 让它在空闲期也定期 PING，尽早发现断连
        health_check_interval=30,
    )


async def check_redis() -> bool:
    """Redis 探活：PING。带超时，理由同 check_db()。"""
    settings = get_settings()
    try:
        async with asyncio.timeout(settings.probe_timeout_seconds):
            await get_redis().ping()
        return True
    except Exception as exc:  # noqa: BLE001 - 探活只回报 up/down
        logger.bind(request_id=get_request_id()).warning("Redis 探活失败: {}", exc)
        return False


async def close_redis() -> None:
    """关闭连接池（redis-py 5.x 用 aclose，旧版本是 close）。"""
    if get_redis.cache_info().currsize:
        await get_redis().aclose()
    get_redis.cache_clear()
