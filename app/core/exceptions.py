"""业务异常体系 + 全局异常处理器。

为什么要自己定义 `BizError`，而不是到处 `raise HTTPException(status_code=409, ...)`？

1. **业务层不该知道 HTTP**。service 层如果 import 了 fastapi.HTTPException，
   这段逻辑就绑死在 Web 框架上了（换 gRPC、写命令行工具、写定时任务都不能复用）。
2. **错误码要统一出口**。散落各处的 HTTPException 迟早会出现"同一个错误两个状态码"。
3. **未捕获异常必须被兜住**。默认情况下 Starlette 会返回 500 + 一堆 HTML/纯文本，
   既不符合统一信封，也可能把堆栈泄露给外部。

异常处理链路（从内到外）：

    路由/service 抛 BizError
        → ExceptionMiddleware 命中 BizError 处理器 → 统一信封 + 正确的 HTTP 状态码
    路由/service 抛未预期异常（KeyError、数据库断连…）
        → ServerErrorMiddleware 命中 Exception 处理器 → 500 + INTERNAL_ERROR（只回 request_id）
        → 同时把完整堆栈写进日志，日志里带 request_id
    请求体校验失败（Pydantic）
        → RequestValidationError 处理器 → 400 + INVALID_PARAMS + 字段级原因
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from loguru import logger
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.constants import ERROR_HTTP_STATUS, ERROR_MESSAGES, ErrorCode
from app.core.context import get_request_id
from app.core.response import fail


class BizError(Exception):
    """可预期的业务异常。消息会原样返回给调用方，因此**不能**包含敏感信息。"""

    def __init__(
        self,
        code: ErrorCode,
        message: str | None = None,
        *,
        data: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.code = code
        # 没传 message 就用错误码的默认文案，保证同类错误对外措辞一致
        self.message = message or ERROR_MESSAGES.get(code, str(code))
        self.http_status = ERROR_HTTP_STATUS.get(code, 400)
        self.data = data
        # 例如 429 需要 Retry-After、423 需要提示锁定剩余秒数（放在 data 里）
        self.headers = headers or {}
        super().__init__(self.message)

    def __str__(self) -> str:  # 让日志里的显示更好读
        return f"[{self.code}] {self.message}"


# HTTP 状态码 → 业务码（用于第三方库/框架内部抛的 HTTPException，如 404 路由不存在）
_STATUS_TO_CODE: dict[int, ErrorCode] = {
    400: ErrorCode.INVALID_PARAMS,
    401: ErrorCode.UNAUTHORIZED,
    403: ErrorCode.PERMISSION_DENIED,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.METHOD_NOT_ALLOWED,
    409: ErrorCode.USER_ALREADY_EXISTS,
    429: ErrorCode.RATE_LIMITED,
}


def _error_json(
    payload: Any, status_code: int, headers: dict[str, str] | None = None
) -> JSONResponse:
    """把 Resp 模型转成 JSONResponse，统一处理序列化与响应头。"""
    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(mode="json"),
        headers=headers or None,
    )


async def biz_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """BizError → 统一信封。

    注意签名里的 `exc: Exception`：Starlette 的异常处理器类型是 `Callable[[Request,
    Exception], Response]`，所以这里必须声明宽类型再用 isinstance 收窄，否则类型检查不过。
    """
    if not isinstance(exc, BizError):  # 理论上不会走到，兜底防止把内部异常当业务错误外泄
        return await unhandled_exception_handler(request, exc)
    return _error_json(fail(exc.code, exc.message, exc.data), exc.http_status, exc.headers)


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """请求参数校验失败 → 400 INVALID_PARAMS。

    ⚠️ 安全细节：Pydantic 的原始错误对象里带 `input`（用户提交的原值）和 `ctx`
    （可能是异常对象）。登录接口的 input 就是**明文密码**，如果原样返回或写日志，
    等于把密码泄露到响应体/日志系统。所以这里只挑 3 个安全字段。
    """
    if not isinstance(exc, RequestValidationError):
        return await unhandled_exception_handler(request, exc)

    errors = [
        {
            "loc": list(err.get("loc", ())),  # 例如 ["body", "password"]
            "type": err.get("type", ""),  # 例如 "string_too_short"
            "msg": err.get("msg", ""),
        }
        for err in exc.errors()
    ]
    return _error_json(
        fail(ErrorCode.INVALID_PARAMS, "请求参数不合法", {"errors": errors}),
        400,
    )


async def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """框架/第三方抛的 HTTPException（404 路由不存在、405 方法不对等）也要套信封。"""
    if not isinstance(exc, StarletteHTTPException):
        return await unhandled_exception_handler(request, exc)

    code = _STATUS_TO_CODE.get(exc.status_code)
    if code is None:
        code = ErrorCode.INTERNAL_ERROR if exc.status_code >= 500 else ErrorCode.INVALID_PARAMS
    return _error_json(fail(code, ERROR_MESSAGES.get(code, str(exc.detail))), exc.status_code)


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """所有没被有意处理的异常 → 500。

    对外的信息只有"内部错误 + request_id"；完整堆栈只进日志。
    这是"能让用户报障，但不给攻击者情报"的标准做法。
    """
    logger.bind(request_id=get_request_id()).opt(exception=exc).error(
        "未捕获异常 | {} {} | {}: {}",
        request.method,
        request.url.path,
        type(exc).__name__,
        exc,
    )
    return _error_json(
        fail(ErrorCode.INTERNAL_ERROR, ERROR_MESSAGES[ErrorCode.INTERNAL_ERROR]),
        500,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """把处理器挂到应用上。在 create_app() 里调用一次。"""
    app.add_exception_handler(BizError, biz_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    # Exception 必须最后注册：它是兜底，Starlette 内部用 ServerErrorMiddleware 实现
    app.add_exception_handler(Exception, unhandled_exception_handler)
