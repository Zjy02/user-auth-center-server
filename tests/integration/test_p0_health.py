"""集成测试：探针、元信息、请求链路 ID（T-P0-10 ~ T-P0-15、T-P0-20）。"""

from __future__ import annotations

import platform
import re
from collections.abc import Callable

from httpx import AsyncClient

from app.core.context import MAX_REQUEST_ID_LEN


async def test_p0_10_health_ok(client: AsyncClient) -> None:
    """T-P0-10 存活检查：不查依赖，永远 200，且不套统一信封。"""
    resp = await client.get("/health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["app"] == "user-auth-center"
    # 关键：存活检查绝不能被数据库拖慢/拖挂
    assert "checks" not in body


async def test_p0_11_ready_ok(
    client: AsyncClient, stub_ready_checks: Callable[[bool, bool], None]
) -> None:
    """T-P0-11 就绪检查：两个依赖都可用 → 200。"""
    stub_ready_checks(mysql_ok=True, redis_ok=True)

    resp = await client.get("/health/ready")

    assert resp.status_code == 200
    assert resp.json() == {"status": "ready", "checks": {"mysql": "up", "redis": "up"}}


async def test_p0_12_ready_503_when_redis_down(
    client: AsyncClient, stub_ready_checks: Callable[[bool, bool], None]
) -> None:
    """T-P0-12 Redis 挂了 → 503，让负载均衡摘流（而不是重启进程）。"""
    stub_ready_checks(mysql_ok=True, redis_ok=False)

    resp = await client.get("/health/ready")

    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "not_ready"
    assert body["checks"] == {"mysql": "up", "redis": "down"}


async def test_p0_13_ready_503_when_mysql_down(
    client: AsyncClient, stub_ready_checks: Callable[[bool, bool], None]
) -> None:
    """T-P0-13 MySQL 挂了 → 503。"""
    stub_ready_checks(mysql_ok=False, redis_ok=True)

    resp = await client.get("/health/ready")

    assert resp.status_code == 503
    assert resp.json()["checks"] == {"mysql": "down", "redis": "up"}


async def test_p0_14_request_id_is_echoed(client: AsyncClient) -> None:
    """T-P0-14 调用方传入的 X-Request-Id 被复用并回写响应头（跨服务链路追踪的基础）。"""
    resp = await client.get("/health", headers={"X-Request-Id": "gateway-abc-123"})

    assert resp.status_code == 200
    assert resp.headers["x-request-id"] == "gateway-abc-123"


async def test_p0_15_request_id_is_generated_and_sanitized(client: AsyncClient) -> None:
    """T-P0-15 没传就生成；传了脏值就清洗（防响应头注入/日志伪造）。"""
    # 没传 → 生成 32 位 hex
    resp = await client.get("/health")
    generated = resp.headers["x-request-id"]
    assert re.fullmatch(r"[0-9a-f]{32}", generated)

    # 超长 + 含换行 → 截断并剔除控制字符
    dirty = "a" * 100 + "\r\nX-Injected: 1"
    resp = await client.get("/health", headers={"X-Request-Id": dirty})
    echoed = resp.headers["x-request-id"]
    assert len(echoed) == MAX_REQUEST_ID_LEN
    assert "\r" not in echoed
    assert "\n" not in echoed


async def test_p0_20_meta_version(client: AsyncClient) -> None:
    """T-P0-20 版本接口返回统一信封，字段完整（排查"线上跑的是哪一版"）。"""
    resp = await client.get("/api/v1/meta/version")

    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == "OK"
    assert body["request_id"]  # 信封里带链路 ID
    data = body["data"]
    assert data["name"] == "user-auth-center"
    assert data["env"] == "test"
    assert data["python"] == platform.python_version()
