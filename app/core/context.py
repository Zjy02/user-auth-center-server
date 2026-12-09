"""请求上下文：用 contextvars 在协程间安全地传递「当前请求」的信息。

为什么不用全局变量？
    ASGI 服务是单进程多协程并发处理请求的。如果用 `current_request_id = ""` 这样的模块级
    全局变量，两个请求交错执行时（await 处会切换协程）会互相覆盖，日志里的 request_id
    就串了。contextvars.ContextVar 由 asyncio 在任务创建/切换时自动复制，天然隔离。

    Node.js 里的 AsyncLocalStorage 就是这个东西的同款。
"""

from __future__ import annotations

from contextvars import ContextVar, Token

# 兜底值用 "-" 而不是空串：日志格式里 `request_id=-` 一眼能看出"这条日志不在请求上下文里"。
_request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")

# 请求头里的 request_id 是我们信任之外的数据，必须限制长度与字符集，
# 否则可以做「响应头注入」（塞 \r\n）或「日志伪造」（塞换行伪造一条假日志）。
MAX_REQUEST_ID_LEN = 64


def new_request_id() -> str:
    """生成一个新的请求 ID。

    这里用 uuid4 的 hex（32 字符）。设计文档原本写 ULID（自带时间序，便于按时间排序），
    引入第三方库只为生成一个 ID 不划算；后续要换只需改这一个函数。
    """
    import uuid

    return uuid.uuid4().hex


def sanitize_request_id(raw: str | None) -> str | None:
    """清洗调用方传入的 X-Request-Id：只保留可见 ASCII，超长截断。"""
    if not raw:
        return None
    cleaned = "".join(ch for ch in raw if 32 <= ord(ch) < 127).strip()
    if not cleaned:
        return None
    return cleaned[:MAX_REQUEST_ID_LEN]


def get_request_id() -> str:
    """取当前请求的 ID（不在请求上下文时返回 "-"）。"""
    return _request_id_ctx.get()


def set_request_id(value: str) -> Token[str]:
    """设置当前请求 ID，返回 token 用于恢复（必须成对使用，否则会污染后续请求）。"""
    return _request_id_ctx.set(value)


def reset_request_id(token: Token[str]) -> None:
    """恢复上下文到设置之前的状态。"""
    _request_id_ctx.reset(token)
