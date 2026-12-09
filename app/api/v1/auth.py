"""认证相关接口。

P1 只有注册；登录/刷新/登出在 P2。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import SessionDep
from app.core.response import Resp, ok
from app.schemas.user import UserOut, UserRegisterIn
from app.services.user_service import UserService

router = APIRouter(prefix="/auth", tags=["认证"])


@router.post(
    "/register",
    response_model=Resp[UserOut],
    status_code=201,
    summary="用户注册",
    description=(
        "公开接口。用户名 4-32 位（字母/数字/下划线/连字符），密码 8-64 位且不能包含用户名。\n\n"
        "并发安全：重复用户名由数据库唯一索引裁决，返回 409 `USER_ALREADY_EXISTS`。"
    ),
)
async def register(payload: UserRegisterIn, session: SessionDep) -> Resp[UserOut]:
    user = await UserService(session).register(payload)
    return ok(UserOut.from_user(user), message="注册成功")
