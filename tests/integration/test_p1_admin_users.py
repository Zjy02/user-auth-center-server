"""P1 集成测试：管理端用户接口（T-P1-10 ~ T-P1-17）。

管理端用 `X-Admin-Token` 临时认证（P3 换成 RBAC）。这里既要验证功能，
也要验证"没有令牌就什么都干不了"。
"""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import utc_now
from app.models.user import User

PASSWORD = "Str0ng_Pass_9x"


async def _create(
    client: AsyncClient, headers: dict[str, str], username: str, **extra: object
) -> dict:
    resp = await client.post(
        "/api/v1/admin/users",
        json={"username": username, "password": PASSWORD, **extra},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


async def test_p1_10_admin_requires_token(client: AsyncClient, seeded: dict[str, int]) -> None:
    """T-P1-10 不带令牌 → 401（默认拒绝，绝不能"没配置就放行"）。"""
    resp = await client.get("/api/v1/admin/users")

    assert resp.status_code == 401
    assert resp.json()["code"] == "UNAUTHORIZED"


async def test_p1_11_admin_rejects_wrong_token(client: AsyncClient, seeded: dict[str, int]) -> None:
    """T-P1-11 错误令牌 → 401，且错误信息不区分"没带"与"带错"（不给攻击者信号）。"""
    resp = await client.get("/api/v1/admin/users", headers={"X-Admin-Token": "wrong-token"})

    assert resp.status_code == 401
    assert resp.json()["message"] == "管理令牌无效或缺失"


async def test_p1_12_admin_list_pagination(
    client: AsyncClient, seeded: dict[str, int], admin_headers: dict[str, str]
) -> None:
    """T-P1-12 列表分页：page/page_size 生效，meta 正确，条目按 ID 倒序。"""
    for index in range(5):
        await _create(client, admin_headers, f"user{index:02d}")

    resp = await client.get("/api/v1/admin/users?page=2&page_size=2", headers=admin_headers)

    assert resp.status_code == 200
    data = resp.json()["data"]
    # 库里共 6 个用户（5 个新建 + 种子超管 admin）
    assert data["meta"] == {"page": 2, "page_size": 2, "total": 6, "total_pages": 3}
    assert len(data["items"]) == 2
    ids = [item["id"] for item in data["items"]]
    assert ids == sorted(ids, reverse=True), "应按 ID 倒序（最新的在前）"


async def test_p1_13_admin_list_filter(
    client: AsyncClient, seeded: dict[str, int], admin_headers: dict[str, str]
) -> None:
    """T-P1-13 关键词与状态过滤。"""
    await _create(client, admin_headers, "zoey")
    await _create(client, admin_headers, "zack", status=0)

    # 关键词：前缀匹配 z
    resp = await client.get("/api/v1/admin/users?keyword=z", headers=admin_headers)
    names = {item["username"] for item in resp.json()["data"]["items"]}
    assert names == {"zoey", "zack"}

    # 状态过滤：只返回禁用用户
    resp = await client.get("/api/v1/admin/users?status=0", headers=admin_headers)
    names = {item["username"] for item in resp.json()["data"]["items"]}
    assert names == {"zack"}


async def test_p1_14_admin_get_detail_and_404(
    client: AsyncClient, seeded: dict[str, int], admin_headers: dict[str, str]
) -> None:
    """T-P1-14 详情正确；不存在 → 404 统一信封。"""
    created = await _create(client, admin_headers, "henry")

    ok = await client.get(f"/api/v1/admin/users/{created['id']}", headers=admin_headers)
    assert ok.status_code == 200
    assert ok.json()["data"]["username"] == "henry"

    missing = await client.get("/api/v1/admin/users/999999", headers=admin_headers)
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"


async def test_p1_15_admin_patch_is_partial(
    client: AsyncClient, seeded: dict[str, int], admin_headers: dict[str, str]
) -> None:
    """T-P1-15 PATCH 只改传了的字段（exclude_unset 语义），不能把未传字段清空。"""
    created = await _create(
        client, admin_headers, "ivan", email="ivan@example.com", nickname="老伊"
    )

    resp = await client.patch(
        f"/api/v1/admin/users/{created['id']}",
        json={"nickname": "小伊"},
        headers=admin_headers,
    )

    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["nickname"] == "小伊"
    assert data["email"] == "ivan@example.com", "没传 email 就绝不能被清空"

    # 空 body → 400（明说"没有需要修改的字段"，而不是静默成功）
    empty = await client.patch(
        f"/api/v1/admin/users/{created['id']}", json={}, headers=admin_headers
    )
    assert empty.status_code == 400


async def test_p1_16_soft_delete_keeps_username_occupied(
    client: AsyncClient,
    seeded: dict[str, int],
    admin_headers: dict[str, str],
    session: AsyncSession,
) -> None:
    """T-P1-16 软删除：接口 404、DB 里 deleted_at 有值且禁用、用户名仍被占用（防抢注）。"""
    created = await _create(client, admin_headers, "judy")

    resp = await client.delete(f"/api/v1/admin/users/{created['id']}", headers=admin_headers)
    assert resp.status_code == 200

    # 再查 → 404
    detail = await client.get(f"/api/v1/admin/users/{created['id']}", headers=admin_headers)
    assert detail.status_code == 404

    # 数据库状态
    user = (await session.execute(select(User).where(User.username == "judy"))).scalar_one()
    assert user.deleted_at is not None
    assert user.status == 0, "删除时必须同时禁用，避免漏过滤的查询把它当正常用户"

    # 用户名仍被占用（唯一索引还在）→ 409
    again = await client.post(
        "/api/v1/auth/register", json={"username": "judy", "password": PASSWORD}
    )
    assert again.status_code == 409


async def test_p1_17_admin_create_user_duplicate(
    client: AsyncClient, seeded: dict[str, int], admin_headers: dict[str, str]
) -> None:
    """T-P1-17 管理端创建用户：可指定禁用态；重复用户名 → 409。"""
    data = await _create(client, admin_headers, "kate", status=0)
    assert data["status"] == 0

    resp = await client.post(
        "/api/v1/admin/users",
        json={"username": "kate", "password": PASSWORD},
        headers=admin_headers,
    )
    assert resp.status_code == 409
    assert resp.json()["data"]["field"] == "username"

    # 时间字段是 UTC 且能被序列化（校验时间类型没写错）
    assert data["created_at"] <= utc_now().isoformat()
