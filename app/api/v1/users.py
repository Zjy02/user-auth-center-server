"""管理端用户接口。

**P1 的身份校验是临时的**：请求头 `X-Admin-Token` 必须等于 `ADMIN_BOOTSTRAP_TOKEN`。
P3 接入 RBAC 后，这些接口会改成 `require_permissions("user:read")` 这种形式，
令牌校验代码删除 —— 接口签名和响应格式保持不变，接入方无感知。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from app.api.deps import SessionDep, require_admin
from app.core.response import Resp, ok
from app.schemas.common import PageData, build_page_meta
from app.schemas.user import UserAdminCreateIn, UserOut, UserUpdateIn
from app.services.user_service import UserService

# 把依赖挂在 router 上：本文件里**所有**接口自动受保护，不会漏。
# 比在每个函数上加 `dependencies=` 更可靠 —— "默认安全"优于"记得加"。
router = APIRouter(
    prefix="/admin/users",
    tags=["用户管理（管理端）"],
    dependencies=[Depends(require_admin)],
)

UserIdPath = Annotated[int, Path(ge=1, description="用户 ID")]


@router.get("", response_model=Resp[PageData[UserOut]], summary="用户列表")
async def list_users(
    session: SessionDep,
    page: Annotated[int, Query(ge=1, description="页码，从 1 开始")] = 1,
    page_size: Annotated[int, Query(ge=1, le=100, description="每页条数，最大 100")] = 20,
    keyword: Annotated[
        str | None, Query(max_length=64, description="按用户名/昵称/邮箱前缀搜索")
    ] = None,
    # 参数名叫 status_filter 是为了不遮蔽 `from fastapi import status`，
    # 用 alias 保证对外仍然是 `?status=1`
    status: Annotated[int | None, Query(ge=0, le=1, description="1=启用 0=禁用")] = None,
) -> Resp[PageData[UserOut]]:
    users, total = await UserService(session).list_users(
        page=page, page_size=page_size, keyword=keyword, status=status
    )
    data = PageData[UserOut](
        items=[UserOut.from_user(user) for user in users],
        meta=build_page_meta(page, page_size, total),
    )
    return ok(data)


@router.post("", response_model=Resp[UserOut], status_code=201, summary="创建用户")
async def create_user(payload: UserAdminCreateIn, session: SessionDep) -> Resp[UserOut]:
    user = await UserService(session).create_by_admin(payload)
    return ok(UserOut.from_user(user), message="创建成功")


@router.get("/{user_id}", response_model=Resp[UserOut], summary="用户详情")
async def get_user(user_id: UserIdPath, session: SessionDep) -> Resp[UserOut]:
    user = await UserService(session).get_user(user_id)
    return ok(UserOut.from_user(user))


@router.patch("/{user_id}", response_model=Resp[UserOut], summary="修改用户")
async def update_user(
    user_id: UserIdPath, payload: UserUpdateIn, session: SessionDep
) -> Resp[UserOut]:
    """部分更新：只传要改的字段。

    ⚠️ 该接口**不能改密码**（改密码是用户自己的接口，且需要校验旧密码）。
    """
    user = await UserService(session).update_user(user_id, payload)
    return ok(UserOut.from_user(user), message="修改成功")


@router.delete("/{user_id}", response_model=Resp[None], summary="删除用户（软删除）")
async def delete_user(user_id: UserIdPath, session: SessionDep) -> Resp[None]:
    await UserService(session).soft_delete_user(user_id)
    return ok(None, "已删除")


@router.post("/{user_id}/unlock", response_model=Resp[UserOut], summary="解锁账号")
async def unlock_user(user_id: UserIdPath, session: SessionDep) -> Resp[UserOut]:
    user = await UserService(session).unlock_user(user_id)
    return ok(UserOut.from_user(user), message="已解锁")
