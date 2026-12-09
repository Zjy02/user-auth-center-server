"""ASGI 中间件：请求 ID + 访问日志。

为什么写"纯 ASGI 中间件"而不是 `BaseHTTPMiddleware`？

    FastAPI 的 `@app.middleware("http")` / `BaseHTTPMiddleware` 上手简单，但它会把请求
    包装成 anyio 的 task/stream。副作用：背景任务、流式响应（StreamingResponse）、
    客户端断开检测都会变得微妙，而且在某些版本里有额外内存拷贝。生产级项目通常写
    **纯 ASGI 中间件**：一个签名为 `(scope, receive, send) -> None` 的可调用对象。

    （Node 类比：BaseHTTPMiddleware ≈ 在 Express 里用 res 包装；纯 ASGI ≈ 直接操作
      socket/pipeline，中间层更薄、更可控。）

执行顺序（理解这个顺序很重要）：

    ServerErrorMiddleware（框架内置，最外层）
      └─ TraceIdMiddleware      ← 最后 add_middleware 的，最外层：先有 request_id
           └─ AccessLogMiddleware ← 能读到 request_id，也能看到最终状态码
                └─ CORSMiddleware
                     └─ ExceptionMiddleware（BizError / 校验错误在这里被转成响应）
                          └─ 路由
"""

from __future__ import annotations

from time import perf_counter

from loguru import logger
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_settings
from app.core.context import (
    get_request_id,
    new_request_id,
    reset_request_id,
    sanitize_request_id,
    set_request_id,
)


class TraceIdMiddleware:
    """为每个请求确定 request_id：优先复用调用方传入的，否则生成新的。

    复用的意义：网关 → 认证中心 → 业务服务 三段日志能靠同一个 ID 串起来。
    生成的意义：直连场景下也要有 ID，否则日志里无法区分并发请求。
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        # 中间件实例在 create_app 时创建一次，这里读配置是安全的（测试切换配置需重建 app）
        self.header_name = get_settings().request_id_header.lower()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        incoming = Headers(scope=scope).get(self.header_name)
        # 外部传入的值不可信：可能超长、可能带换行（响应头注入/日志伪造）
        request_id = sanitize_request_id(incoming) or new_request_id()
        token = set_request_id(request_id)

        header_bytes = (self.header_name.encode("latin-1"), request_id.encode("latin-1"))

        async def send_with_header(message: Message) -> None:
            # ASGI 的响应头是 list[tuple[bytes, bytes]]，名字必须是小写
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), header_bytes]
            await send(message)

        try:
            await self.app(scope, receive, send_with_header)
        finally:
            # 必须 reset：asyncio 会复用线程/任务，残留的上下文会污染后续请求的日志
            reset_request_id(token)


class AccessLogMiddleware:
    """一条日志记录一个请求：方法、路径、状态码、耗时、客户端 IP、request_id。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.skip_paths = get_settings().skip_path_set

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        method = scope.get("method", "")
        client = scope.get("client")
        client_ip = client[0] if client else "-"
        start = perf_counter()
        status_code = 0

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration_ms = (perf_counter() - start) * 1000
            # status_code 为 0 说明响应还没开始就抛异常了（未捕获异常），对外会变成 500
            status = status_code or 500
            # bind：把这些字段结构化地挂到这条日志上，JSON 输出时就是独立字段，便于检索
            bound = logger.bind(
                request_id=get_request_id(),
                method=method,
                path=path,
                status=status,
                client_ip=client_ip,
                duration_ms=round(duration_ms, 2),
            )
            # 探针接口降级为 DEBUG：k8s/负载均衡每 5 秒探一次，INFO 会淹没真正的业务日志
            if path in self.skip_paths:
                bound.debug("{} {} -> {} ({:.1f}ms)", method, path, status, duration_ms)
            elif status >= 500:
                bound.error("{} {} -> {} ({:.1f}ms)", method, path, status, duration_ms)
            elif status >= 400:
                # 4xx 是客户端问题，用 WARNING 便于统计"谁在乱调接口"，但不该触发告警
                bound.warning("{} {} -> {} ({:.1f}ms)", method, path, status, duration_ms)
            else:
                bound.info("{} {} -> {} ({:.1f}ms)", method, path, status, duration_ms)
