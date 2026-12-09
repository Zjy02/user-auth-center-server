"""统一响应信封。

所有**业务接口**（/api/v1/**）都返回这个结构：

    {
      "code": "OK",              # 业务码，前端拦截器按它分流
      "message": "success",      # 人类可读提示，可直接 toast
      "data": {...},             # 业务数据，失败时为 null
      "request_id": "9f2c...",   # 排障用：用户报错时报这个 ID，能一把捞出全链路日志
      "timestamp": 1764567890123 # 服务器毫秒时间戳，便于客户端排查时钟问题
    }

例外：探针接口 /health、/health/ready 不套信封（详见 app/api/health.py 的注释）。

这个设计的代价：OpenAPI 里多一层 data，前端要 `res.data.data`。取舍是"错误码规范统一"
战胜了"少一层嵌套"，因为团队协作时后者带来的沟通成本更高。
"""

from __future__ import annotations

import time
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

from app.core.constants import ErrorCode
from app.core.context import get_request_id

# 泛型参数：Resp[UserOut] 表示 data 是 UserOut。FastAPI 会据此生成准确的 OpenAPI schema。
T = TypeVar("T")


class Resp(BaseModel, Generic[T]):
    """统一响应体。"""

    code: str = Field(default=ErrorCode.OK.value, description="业务错误码，OK 表示成功")
    message: str = Field(default="success", description="人类可读提示")
    data: T | None = Field(default=None, description="业务数据，失败时为 null")
    request_id: str = Field(default="", description="请求追踪 ID")
    timestamp: int = Field(
        default_factory=lambda: int(time.time() * 1000),
        description="服务器时间戳（毫秒）",
    )


def ok(data: T | None = None, message: str = "success") -> Resp[T]:
    """构造成功响应。request_id 自动从上下文取，业务代码不用管。"""
    return Resp[T](code=ErrorCode.OK.value, message=message, data=data, request_id=get_request_id())


def fail(code: ErrorCode | str, message: str, data: Any = None) -> Resp[Any]:
    """构造失败响应。一般不需要直接调用 —— 抛 BizError 由全局异常处理器统一转。"""
    return Resp[Any](
        code=str(code),
        message=message,
        data=data,
        request_id=get_request_id(),
    )
