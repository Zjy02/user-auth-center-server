"""应用装配入口（application factory 模式）。

为什么用 `create_app()` 而不是在模块顶层直接 `app = FastAPI(); @app.get(...)`？

1. **可测试**：测试里可以按需构造多个 app（不同配置、带额外测试路由），互不干扰。
2. **顺序可控**：中间件、异常处理器、路由的注册顺序是有语义的，集中在一处才不会乱。
3. **避免 import 副作用**：模块顶层创建 app 会在 import 时就建连接池/配日志，
   `pytest` 收集用例时就会触发，非常难排查。

注意最后一行仍然保留了 `app = create_app()`：
    `uvicorn app.main:app` 需要模块级变量。这是"工厂 + 单例"的折中写法。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from app.api.health import router as health_router
from app.api.v1 import api_v1_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import setup_logging
from app.core.middlewares import AccessLogMiddleware, TraceIdMiddleware
from app.infra.db import check_db, dispose_engine
from app.infra.redis import check_redis, close_redis

_DESCRIPTION = """
用户认证与授权中心：统一提供注册/登录、令牌签发与刷新、RBAC 权限判定、令牌校验能力。

**给接入方（其他服务）的约定**

* 认证：`Authorization: Bearer <access_token>`
* 统一响应：`{"code","message","data","request_id","timestamp"}`，`code == "OK"` 为成功
* 排障：响应头 `X-Request-Id` 即链路 ID，报障时请附上
"""


def _build_lifespan(
    settings: Settings,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    """构造 lifespan：启动探活 + 退出释放资源。

    async contextmanager 包住的 `yield` 前后，正好对应"服务可用前后"这两个时机。
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "服务启动 | name={} env={} version={} commit={}",
            settings.app_name,
            settings.app_env,
            settings.app_version,
            settings.git_commit or "-",
        )
        db_ok = await check_db()
        cache_ok = await check_redis()
        if db_ok and cache_ok:
            logger.info("依赖就绪 | mysql=up redis=up")
        else:
            message = (
                f"依赖不可用 | mysql={'up' if db_ok else 'down'}"
                f" redis={'up' if cache_ok else 'down'}"
            )
            if settings.startup_check_strict:
                # 生产：宁可起不来让编排层拉起/告警，也不要带着坏依赖接流量
                raise RuntimeError(message)
            # 开发：允许先起服务再补依赖，但 /health/ready 会持续返回 503
            logger.warning(
                "{}（当前为 {} 模式，服务继续启动，/health/ready 将返回 503）",
                message,
                settings.app_env,
            )

        yield  # ------------- 以上是启动逻辑，以下是关闭逻辑 -------------

        logger.info("服务关闭中：释放 MySQL / Redis 连接池")
        await dispose_engine()
        await close_redis()
        logger.info("服务已退出")

    return lifespan


def create_app(settings: Settings | None = None) -> FastAPI:
    """创建并装配 FastAPI 应用。"""
    settings = settings or get_settings()
    setup_logging(settings)  # 必须在最前面：后面任何一行出错都要能打日志

    app = FastAPI(
        title="用户权限中心 API",
        description=_DESCRIPTION,
        version=settings.app_version,
        # 生产通过 DOCS_ENABLED=false 关掉（配置校验会强制），避免暴露接口细节
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url="/redoc" if settings.docs_enabled else None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
        lifespan=_build_lifespan(settings),
    )

    # CORS：必须显式 expose_headers，否则浏览器里的 JS 读不到 X-Request-Id
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=settings.cors_allow_credentials,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[settings.request_id_header],
    )

    # ⚠️ 顺序：Starlette 里"后 add 的在外层"。我们需要 TraceId 最外层（先有 request_id），
    # 所以先 add AccessLog，再 add TraceId。
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(TraceIdMiddleware)

    register_exception_handlers(app)

    # 运维接口挂在根路径（/health），不套信封；业务接口统一挂在 /api/v1 下
    app.include_router(health_router)
    app.include_router(api_v1_router, prefix=settings.api_prefix)
    return app


app = create_app()
