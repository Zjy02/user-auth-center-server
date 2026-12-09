"""pytest 全局夹具（fixture）。

设计要点：

1. **环境变量必须在 import app.* 之前设置**。`Settings` 在第一次 `get_settings()` 时读环境，
   而 `create_app()` 依赖这份配置装配中间件与日志。写在文件顶部最省事、最不容易踩坑。
2. **测试不依赖真实 MySQL**。P0 的探活逻辑通过打桩（monkeypatch）验证，
   所以 CI 不需要起数据库容器，跑得快、失败原因清晰。
3. **每个用例一个全新的 app**。避免用例之间通过全局状态互相影响。
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel, Field

# --- ① 在导入 app 之前锁定测试环境 -------------------------------------------------
os.environ["APP_ENV"] = "test"
os.environ["LOG_LEVEL"] = "WARNING"  # 测试时不刷屏
os.environ["DOCS_ENABLED"] = "true"
os.environ["REDIS_URL"] = "redis://127.0.0.1:6379/15"  # 与开发数据隔离
os.environ["CORS_ORIGINS"] = "http://localhost:5173"

# P1 起测试会连真实 MySQL（集成测试），默认指向独立的 auth_center_test 库：
#   * 与开发库隔离：测试会清表，混用会把开发数据洗掉；
#   * 可用 TEST_DATABASE_URL 覆盖（CI 里指向 service 容器）。
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "mysql+aiomysql://auth_app:Auth_12345678@127.0.0.1:3306/auth_center_test?charset=utf8mb4",
)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["ALEMBIC_DATABASE_URL"] = TEST_DATABASE_URL
os.environ["ADMIN_BOOTSTRAP_TOKEN"] = "test-admin-token"


class LoginLikeIn(BaseModel):
    """测试用请求模型。

    ⚠️ 必须定义在**模块级**：本文件开了 `from __future__ import annotations`，
    函数体内的局部类在 `payload: _LoginIn` 里只是一段字符串注解，FastAPI 用
    `get_type_hints()` 无法从模块命名空间解析它，就会把 body 参数误判成 query 参数，
    报出 `loc: ["query", "payload"]` 这种莫名其妙的错误。这是真实踩过的坑。
    """

    password: str = Field(min_length=8)


@pytest.fixture()
def app() -> FastAPI:
    """构造一个干净的 FastAPI 应用（不触发 lifespan，因此不会真的连 MySQL/Redis）。"""
    from app.core.config import reset_settings
    from app.main import create_app

    reset_settings()  # 保证读到上面设置的环境变量
    return create_app()


def make_client(app: FastAPI, *, raise_app_exceptions: bool = True) -> AsyncClient:
    """用 ASGI 直连方式建客户端：不监听端口、不走网络，快且无端口冲突。

    raise_app_exceptions：
        True（默认）—— 应用里抛出的异常会直接冒到测试里，测试立刻失败，便于定位；
        False      —— 异常被吞掉、只返回 500 响应。**只有**专门验证 500 响应的用例才该
                      用它（Starlette 的 ServerErrorMiddleware 生成响应后会重新抛出异常，
                      而真实服务器(u vicorn)会在外层接住并返回 500，所以需要模拟这一层）。
    """
    return AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=raise_app_exceptions),
        base_url="http://testserver",
    )


@pytest.fixture()
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with make_client(app) as ac:
        yield ac


@pytest.fixture()
async def client_tolerant(app_with_test_routes: FastAPI) -> AsyncIterator[AsyncClient]:
    """容错客户端：用于验证"未捕获异常 → 500 统一信封"（见上面 raise_app_exceptions 说明）。"""
    async with make_client(app_with_test_routes, raise_app_exceptions=False) as ac:
        yield ac


@pytest.fixture()
def app_with_test_routes(app: FastAPI) -> FastAPI:
    """挂几个只在测试里存在的路由，用来验证异常处理链路。

    为什么不直接拿真实接口测？
        P0 阶段只有元信息接口，没有会主动抛错的接口。为了测"未捕获异常 → 500"，
        需要构造现场；在测试里加临时路由，比在生产代码里埋调试接口干净得多。
    """
    from app.core.constants import ErrorCode
    from app.core.exceptions import BizError

    @app.get("/_test/boom", include_in_schema=False)
    async def _boom() -> None:
        raise RuntimeError("内部错误：数据库口令 root/123456")

    @app.get("/_test/biz", include_in_schema=False)
    async def _biz() -> None:
        raise BizError(ErrorCode.NOT_FOUND, "用户不存在")

    @app.post("/_test/validate", include_in_schema=False)
    async def _validate(payload: LoginLikeIn) -> dict[str, str]:
        return {"ok": str(len(payload.password))}

    return app


@pytest.fixture()
async def client_with_routes(app_with_test_routes: FastAPI) -> AsyncIterator[AsyncClient]:
    async with make_client(app_with_test_routes) as ac:
        yield ac


@pytest.fixture()
def stub_ready_checks(monkeypatch: pytest.MonkeyPatch) -> Callable[[bool, bool], None]:
    """替换健康检查里的两个探活函数，模拟依赖 up/down 的各种组合。"""

    def _apply(mysql_ok: bool, redis_ok: bool) -> None:
        async def _db() -> bool:
            return mysql_ok

        async def _redis() -> bool:
            return redis_ok

        monkeypatch.setattr("app.api.health.check_db", _db)
        monkeypatch.setattr("app.api.health.check_redis", _redis)

    return _apply
