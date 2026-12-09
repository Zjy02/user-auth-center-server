"""元信息接口：确认线上跑的到底是哪个版本。

线上排障第一句话往往是"现在部署的是哪一版"。如果只能靠人记，就一定记错。
把版本、环境、Python 版本、构建 commit 暴露出来，是最便宜的"可观测性"。
"""

from __future__ import annotations

import platform

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.response import Resp, ok

router = APIRouter(prefix="/meta", tags=["元信息"])


class VersionOut(BaseModel):
    """版本信息。字段都要显式声明 —— 不要图省事直接返回 dict，
    schema 明确后 Swagger 才能显示、前端才能生成类型。"""

    name: str = Field(description="服务名")
    version: str = Field(description="语义化版本号")
    env: str = Field(description="运行环境：dev/test/prod")
    python: str = Field(description="Python 版本")
    git_commit: str = Field(description="构建时注入的 commit（未注入则为空）")


@router.get(
    "/version",
    response_model=Resp[VersionOut],
    summary="版本与运行环境",
)
async def version() -> Resp[VersionOut]:
    settings = get_settings()
    data = VersionOut(
        name=settings.app_name,
        version=settings.app_version,
        env=settings.app_env,
        python=platform.python_version(),
        git_commit=settings.git_commit,
    )
    return ok(data)
