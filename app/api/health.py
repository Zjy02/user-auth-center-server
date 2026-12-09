"""运维探针接口：/health（存活）与 /health/ready（就绪）。

**为什么这两个接口不套统一信封？**
    探针的调用方是负载均衡 / Kubernetes / 监控系统，它们只看 HTTP 状态码和少量字段，
    不认业务 code。多包一层 `{"code":"OK","data":{"status":"ok"}}` 只会让探针配置更复杂。
    "对外契约统一"是有边界的：运维接口面向机器，业务接口面向调用方，两者规范不同。

**为什么必须区分存活和就绪？**
    - `/health`：进程还活着吗？**绝不查依赖**。如果它也查 MySQL，那么 MySQL 抖动会导致
      所有实例被判定"死亡"并被批量重启 —— 重启并不能修好 MySQL，只会让雪崩更快。
    - `/health/ready`：现在能接业务流量吗？查 MySQL/Redis，任一不可用返回 503，
      让负载均衡把这台机器摘掉（不重启），等依赖恢复后自动重新接入。
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.infra.db import check_db
from app.infra.redis import check_redis

router = APIRouter(tags=["运维"])


@router.get("/health", summary="存活检查（不查依赖）")
async def health() -> dict[str, Any]:
    """只要进程能响应就返回 200。给负载均衡/容器编排用。"""
    settings = get_settings()
    return {"status": "ok", "app": settings.app_name, "version": settings.app_version}


@router.get("/health/ready", summary="就绪检查（查 MySQL + Redis）")
async def ready() -> JSONResponse:
    """依赖全部可用 → 200；任一不可用 → 503。

    `asyncio.gather` 并发探两个依赖：串行的话 MySQL 超时 2s + Redis 超时 2s = 4s，
    并发最多 2s。探针本身不能成为慢请求。
    """
    db_ok, cache_ok = await asyncio.gather(check_db(), check_redis())
    healthy = db_ok and cache_ok
    body: dict[str, Any] = {
        "status": "ready" if healthy else "not_ready",
        "checks": {
            "mysql": "up" if db_ok else "down",
            "redis": "up" if cache_ok else "down",
        },
    }
    return JSONResponse(status_code=200 if healthy else 503, content=body)
