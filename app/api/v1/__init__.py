"""v1 路由聚合。

好处：`create_app()` 只需要 include 一个 router；新增模块时只改这里一行，
不会把 main.py 变成一个巨大的 import 清单。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import auth, meta, users

api_v1_router = APIRouter()
api_v1_router.include_router(meta.router)
api_v1_router.include_router(auth.router)  # /api/v1/auth/register（公开）
api_v1_router.include_router(users.router)  # /api/v1/admin/users（需 X-Admin-Token）
