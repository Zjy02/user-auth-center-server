"""全局常量：对外错误码契约 + 默认提示语。

为什么单独一个文件集中管理？
1. 错误码是**对外契约**：调用方（尤其是其他服务）会按 code 做判断（比如前端拦截器看到
   TOKEN_EXPIRED 就跳登录页）。所以必须集中定义、只增不改，否则同一语义在不同接口返回
   不同 code，调用方永远对不齐。
2. 默认提示语集中存放，业务代码只写 `raise BizError(ErrorCode.NOT_FOUND)`，
   不必在每个接口重复写"用户不存在"这类文案。
"""

from __future__ import annotations

from enum import IntEnum, StrEnum


class ErrorCode(StrEnum):
    """业务错误码。

    继承 StrEnum 而不是普通 Enum：直接当字符串用（可 JSON 序列化、可比较、可拼日志），
    省掉 `.value` 到处转换的噪音。
    """

    OK = "OK"

    # --- 400 参数/请求错误 ---
    INVALID_PARAMS = "INVALID_PARAMS"

    # --- 401 认证失败 ---
    UNAUTHORIZED = "UNAUTHORIZED"  # 没带令牌 / 认证头格式不对
    TOKEN_INVALID = "TOKEN_INVALID"  # 签名错、格式错、iss/aud 不匹配
    TOKEN_EXPIRED = "TOKEN_EXPIRED"  # 令牌过期
    TOKEN_REVOKED = "TOKEN_REVOKED"  # 已登出 / 已被吊销（jti 在黑名单里）
    TOKEN_REUSED = "TOKEN_REUSED"  # 刷新令牌被重放，整族已失效
    BAD_CREDENTIALS = "BAD_CREDENTIALS"  # 账号或密码错误（故意不区分两者）

    # --- 403 / 423 ---
    ACCOUNT_LOCKED = "ACCOUNT_LOCKED"  # 423 Locked：连续失败被锁
    ACCOUNT_DISABLED = "ACCOUNT_DISABLED"
    PERMISSION_DENIED = "PERMISSION_DENIED"

    # --- 404 / 405 / 409 / 429 ---
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    USER_ALREADY_EXISTS = "USER_ALREADY_EXISTS"
    RATE_LIMITED = "RATE_LIMITED"

    # --- 5xx ---
    INTERNAL_ERROR = "INTERNAL_ERROR"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"


# 错误码 → 默认 HTTP 状态码。
# 为什么错误码和 HTTP 状态码并存？网关/负载均衡/Nginx 只看 HTTP 状态码做摘流和告警；
# 业务方只看 code 做精细处理。两者都要有，且语义要一致（不能 409 的业务码配 200）。
ERROR_HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.OK: 200,
    ErrorCode.INVALID_PARAMS: 400,
    ErrorCode.UNAUTHORIZED: 401,
    ErrorCode.TOKEN_INVALID: 401,
    ErrorCode.TOKEN_EXPIRED: 401,
    ErrorCode.TOKEN_REVOKED: 401,
    ErrorCode.TOKEN_REUSED: 401,
    ErrorCode.BAD_CREDENTIALS: 401,
    ErrorCode.ACCOUNT_LOCKED: 423,
    ErrorCode.ACCOUNT_DISABLED: 403,
    ErrorCode.PERMISSION_DENIED: 403,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.METHOD_NOT_ALLOWED: 405,
    ErrorCode.USER_ALREADY_EXISTS: 409,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.INTERNAL_ERROR: 500,
    ErrorCode.SERVICE_UNAVAILABLE: 503,
}

# 默认中文提示语。注意：所有对外文案都不能泄露"账号是否存在"这类信息。
ERROR_MESSAGES: dict[ErrorCode, str] = {
    ErrorCode.OK: "success",
    ErrorCode.INVALID_PARAMS: "请求参数不合法",
    ErrorCode.UNAUTHORIZED: "未提供有效身份凭证",
    ErrorCode.TOKEN_INVALID: "令牌无效",
    ErrorCode.TOKEN_EXPIRED: "登录已过期，请重新登录",
    ErrorCode.TOKEN_REVOKED: "登录状态已失效，请重新登录",
    ErrorCode.TOKEN_REUSED: "检测到令牌异常使用，出于安全考虑已退出全部登录，请重新登录",
    ErrorCode.BAD_CREDENTIALS: "账号或密码错误",
    ErrorCode.ACCOUNT_LOCKED: "账号已被临时锁定，请稍后再试",
    ErrorCode.ACCOUNT_DISABLED: "账号已被禁用",
    ErrorCode.PERMISSION_DENIED: "没有权限执行该操作",
    ErrorCode.NOT_FOUND: "资源不存在",
    ErrorCode.METHOD_NOT_ALLOWED: "请求方法不被允许",
    ErrorCode.USER_ALREADY_EXISTS: "用户已存在",
    ErrorCode.RATE_LIMITED: "请求过于频繁，请稍后再试",
    ErrorCode.INTERNAL_ERROR: "服务器内部错误",
    ErrorCode.SERVICE_UNAVAILABLE: "服务暂不可用",
}


class UserStatus(IntEnum):
    """用户状态。int 而非 str：与 MySQL 的 TINYINT 对齐，索引也更省空间。

    用 IntEnum 而不是裸魔法数字：`status=0` 没人看得懂，`status=UserStatus.DISABLED` 一看就明白。
    """

    DISABLED = 0
    ACTIVE = 1


class RoleCode(StrEnum):
    """内置角色标识。种子数据与授权逻辑都引用这里，避免字符串写错。"""

    SUPER_ADMIN = "super_admin"
    ADMIN = "admin"
    USER = "user"
