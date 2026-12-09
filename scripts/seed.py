#!/usr/bin/env python
"""初始化种子数据：权限点、内置角色、超级管理员账号。

用法::

    uv run python scripts/seed.py

可重复执行（幂等）：已有的权限/角色只更新展示信息，超管账号存在时**不会**重置密码。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# 直接 `python scripts/seed.py` 运行时，Python 会把脚本所在目录（scripts/）放进 sys.path[0]，
# 于是 import app 会失败。这里手动把项目根目录插到最前面，让脚本"从任何目录执行"都成立
# （配合 uv run 使用，依赖仍然来自项目虚拟环境）。
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import get_settings  # noqa: E402  —— 必须在 sys.path 调整之后导入
from app.core.logging import setup_logging  # noqa: E402
from app.infra.db import dispose_engine, get_sessionmaker  # noqa: E402
from app.services.seed_service import (  # noqa: E402
    DEFAULT_ADMIN_PASSWORD,
    DEFAULT_ADMIN_USERNAME,
    seed_initial_data,
)


async def main() -> int:
    settings = get_settings()
    setup_logging(settings)

    async with get_sessionmaker()() as session:
        stats = await seed_initial_data(session)

    print("✅ 种子数据初始化完成")
    print(f"   权限点：{stats['permissions']} 个")
    print(f"   角色  ：{stats['roles']} 个（super_admin / admin / user）")
    print(
        f"   超管  ：{DEFAULT_ADMIN_USERNAME} "
        f"（{'本次新建' if stats['admin_created'] else '已存在，未改密码'}）"
    )
    if stats["admin_created"]:
        print(f"   初始口令：{DEFAULT_ADMIN_PASSWORD}  ← 请尽快修改")
    print("\n下一步：在 .env 里配置 ADMIN_BOOTSTRAP_TOKEN 后启动服务，")
    print("       用请求头 X-Admin-Token 调用 /api/v1/admin/users")

    await dispose_engine()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
