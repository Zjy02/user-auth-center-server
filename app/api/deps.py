"""FastAPI 公共依赖（依赖注入）。

`Depends` 是 FastAPI 最有价值的特性之一：把"取数据库会话""校验身份"这类横切逻辑
声明在函数签名里，框架负责调用与缓存。Node 类比：Express 中间件，但粒度更细、
类型安全，且同一个依赖在同一次请求内只会执行一次（自带缓存）。

**P1 的临时设计**：管理端接口用 `X-Admin-Token` 共享令牌做保护。
P3 会把它换成基于 RBAC 的 `require_permissions("user:read")`，届时删除本文件的
`require_admin`。为什么要先做一个"真能拦住人"的临时方案，而不是直接放行？
因为放行的接口会被写进测试和文档，等到 P3 才收紧，很容易漏 —— 安全不能"先欠着"。
"""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.constants import ErrorCode
from app.core.exceptions import BizError
from app.infra.db import get_db

# 数据库会话依赖的简写：接口签名里写 `session: SessionDep` 即可
SessionDep = Annotated[AsyncSession, Depends(get_db)]

_PLACEHOLDER_TOKENS = ("", "change_me")


async def require_admin(
    x_admin_token: Annotated[str | None, Header(alias="X-Admin-Token")] = None,
) -> None:
    """管理端认证（P1 临时方案，P3 替换）。

    三个细节：
    1. **恒定时间比较**（`secrets.compare_digest`）：普通 `==` 会在第一个不同字符处
       提前返回，攻击者能靠响应时间逐字符猜出令牌。
    2. **未配置令牌时返回 503**，而不是"空令牌也放行"。默认拒绝（fail closed）。
    3. 错误信息不区分"没带令牌"与"令牌错误"，避免给攻击者提供区分信号。
    """
    expected = get_settings().admin_bootstrap_token
    if not expected or expected.strip().lower() in _PLACEHOLDER_TOKENS or "change_me" in expected:
        raise BizError(
            ErrorCode.SERVICE_UNAVAILABLE,
            "服务未正确配置管理令牌（ADMIN_BOOTSTRAP_TOKEN）",
        )

    provided = x_admin_token or ""
    if not secrets.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
        raise BizError(ErrorCode.UNAUTHORIZED, "管理令牌无效或缺失")


AdminGuard = Depends(require_admin)
