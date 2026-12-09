"""集成测试：异常处理链路与生命周期（T-P0-16 ~ T-P0-19、T-P0-21 ~ T-P0-22）。

P0 阶段最重要的不是"接口能返回数据"，而是**出错时的行为是否可控**：
    外部只看到统一信封和 request_id，堆栈只进日志，敏感原文绝不回显。
"""

from __future__ import annotations

import json

import pytest
from httpx import AsyncClient


async def test_p0_16_route_not_found_envelope(client: AsyncClient) -> None:
    """T-P0-16 路由不存在：框架抛的 404 也要套统一信封。"""
    resp = await client.get("/api/v1/definitely-not-exist")

    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == "NOT_FOUND"
    assert body["message"] == "资源不存在"
    assert body["request_id"]  # 报障时能凭它对日志
    assert resp.headers["x-request-id"] == body["request_id"]


async def test_p0_17_validation_error_hides_input(client_with_routes: AsyncClient) -> None:
    """T-P0-17 参数校验失败 → 400，且**不回显用户输入**（登录场景就是密码）。

    这是安全回归用例：Pydantic 原始错误里带 `input` 字段，一旦被透出，
    登录失败的响应体就会包含明文密码，日志里也会留下密码。
    """
    resp = await client_with_routes.post("/_test/validate", json={"password": "123"})

    assert resp.status_code == 400
    body = resp.json()
    assert body["code"] == "INVALID_PARAMS"

    errors = body["data"]["errors"]
    assert errors, "至少返回一条字段级错误"
    # 只允许这三个安全字段，input/ctx/url 必须被过滤掉
    for item in errors:
        assert set(item) == {"loc", "type", "msg"}
    # loc 的定位前缀随 FastAPI 版本可能变化（["body", "password"]），这里只断言字段名，
    # 避免把测试写死在某一个小版本的行为上。
    assert errors[0]["loc"][-1] == "password"
    # 更强的断言：响应体里根本不该出现用户提交的原文
    assert "123" not in json.dumps(errors, ensure_ascii=False)


async def test_p0_18_unhandled_exception_no_leak(client_tolerant: AsyncClient) -> None:
    """T-P0-18 未捕获异常 → 500，对外只有 INTERNAL_ERROR + request_id。

    路由里抛出的异常消息故意带上"数据库口令 root/123456"，用来验证它不会被泄露给调用方。
    真实堆栈只在日志里（凭 request_id 关联），这是"可排障但不给攻击者情报"的标准做法。
    """
    resp = await client_tolerant.get("/_test/boom")

    assert resp.status_code == 500
    body = resp.json()
    assert body["code"] == "INTERNAL_ERROR"
    assert body["message"] == "服务器内部错误"
    assert body["request_id"]
    # 三种泄露形态都要断言
    assert "123456" not in resp.text  # 敏感内容
    assert "RuntimeError" not in resp.text  # 异常类型
    assert "Traceback" not in resp.text  # 堆栈


async def test_p0_19_biz_error_envelope(client_with_routes: AsyncClient) -> None:
    """T-P0-19 业务异常 BizError → 对应 HTTP 状态码 + 自定义消息。"""
    resp = await client_with_routes.get("/_test/biz")

    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == "NOT_FOUND"
    assert body["message"] == "用户不存在"


async def test_p0_21_lifespan_strict_mode_refuses_to_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """T-P0-21 生产模式（STARTUP_CHECK_STRICT=true）依赖不可用 → 启动直接失败。

    为什么这是对的：带着坏依赖接流量，会让用户在"看似正常"的服务上拿到 500，
    比直接起不来更糟。起不来会触发编排层重启与告警，问题暴露得更快。
    """
    from app.core.config import Settings
    from app.main import _build_lifespan

    async def _down() -> bool:
        return False

    monkeypatch.setattr("app.main.check_db", _down)
    monkeypatch.setattr("app.main.check_redis", _down)

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="prod",
        docs_enabled=False,
        startup_check_strict=True,
        database_url="mysql+aiomysql://auth_app:Str0ng-Passw0rd@db:3306/auth_center",
    )
    lifespan = _build_lifespan(settings)

    with pytest.raises(RuntimeError, match="依赖不可用"):
        async with lifespan(object()):  # type: ignore[arg-type]
            pass


async def test_p0_22_lifespan_dev_mode_allows_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """T-P0-22 开发模式依赖不可用 → 仍然启动（方便先起服务再补 MySQL/Redis）。"""
    from app.core.config import Settings
    from app.main import _build_lifespan

    async def _down() -> bool:
        return False

    monkeypatch.setattr("app.main.check_db", _down)
    monkeypatch.setattr("app.main.check_redis", _down)

    settings = Settings(_env_file=None, app_env="dev")  # type: ignore[call-arg]
    lifespan = _build_lifespan(settings)

    entered = False
    async with lifespan(object()):  # type: ignore[arg-type]
        entered = True
    assert entered is True
