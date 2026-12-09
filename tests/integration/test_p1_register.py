"""P1 集成测试：注册接口（T-P1-05 ~ T-P1-09）。

全部走真实 HTTP（ASGI 直连）+ 真实 MySQL，验证的是"接口 + service + ORM + 唯一索引"整条链路。
"""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User

PASSWORD = "Str0ng_Pass_9x"


async def test_p1_05_register_success(
    client: AsyncClient, seeded: dict[str, int], session: AsyncSession
) -> None:
    """T-P1-05 注册成功：201、默认分配 user 角色、密码只存 Argon2id 哈希、响应不含 password_hash。

    这里要同时验证"结构安全"（响应模型里根本没有 password_hash 字段）。
    """
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "username": "alice",
            "password": PASSWORD,
            "email": "alice@example.com",
            "nickname": "爱丽丝",
        },
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["code"] == "OK"
    data = body["data"]
    assert data["username"] == "alice"
    assert data["roles"] == ["user"], "新用户应自动获得 user 角色"
    assert data["status"] == 1
    # 结构上就不该有这个字段（不是"记得别返回"）
    assert "password_hash" not in data

    # 数据库落库校验
    user = (await session.execute(select(User).where(User.username == "alice"))).scalar_one()
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash
    assert user.email == "alice@example.com"


async def test_p1_06_register_duplicate_username(
    client: AsyncClient, seeded: dict[str, int]
) -> None:
    """T-P1-06 用户名重复 → 409，且指明冲突字段（靠唯一索引 + 约束名映射，不是先查再插）。"""
    payload = {"username": "bobby", "password": PASSWORD}
    assert (await client.post("/api/v1/auth/register", json=payload)).status_code == 201

    resp = await client.post("/api/v1/auth/register", json=payload)

    assert resp.status_code == 409
    body = resp.json()
    assert body["code"] == "USER_ALREADY_EXISTS"
    assert body["data"]["field"] == "username"


async def test_p1_07_register_duplicate_email(client: AsyncClient, seeded: dict[str, int]) -> None:
    """T-P1-07 邮箱重复 → 409；空邮箱不参与唯一约束（多个 NULL 允许）。"""
    first = await client.post(
        "/api/v1/auth/register",
        json={"username": "carol", "password": PASSWORD, "email": "carol@example.com"},
    )
    assert first.status_code == 201

    resp = await client.post(
        "/api/v1/auth/register",
        json={"username": "dave", "password": PASSWORD, "email": "carol@example.com"},
    )
    assert resp.status_code == 409
    assert resp.json()["data"]["field"] == "email"

    # 两个用户都不填邮箱：不能因为"空串重复"而失败
    r1 = await client.post(
        "/api/v1/auth/register", json={"username": "erin", "password": PASSWORD, "email": ""}
    )
    r2 = await client.post(
        "/api/v1/auth/register", json={"username": "frank", "password": PASSWORD}
    )
    assert (r1.status_code, r2.status_code) == (201, 201)


async def test_p1_08_register_weak_password(client: AsyncClient, seeded: dict[str, int]) -> None:
    """T-P1-08 弱口令 → 400，返回具体不满足哪些规则。"""
    resp = await client.post(
        "/api/v1/auth/register", json={"username": "grace", "password": "password"}
    )

    assert resp.status_code == 400
    body = resp.json()
    assert body["code"] == "INVALID_PARAMS"
    assert body["data"]["field"] == "password"
    assert body["data"]["reasons"], "必须告诉用户具体哪里不合格"


async def test_p1_09_register_invalid_username(client: AsyncClient, seeded: dict[str, int]) -> None:
    """T-P1-09 用户名不合规 → 400（Pydantic 校验），且不泄露用户输入。"""
    resp = await client.post(
        "/api/v1/auth/register", json={"username": "a b", "password": PASSWORD}
    )

    assert resp.status_code == 400
    body = resp.json()
    assert body["code"] == "INVALID_PARAMS"
    locs = [err["loc"] for err in body["data"]["errors"]]
    assert any(loc[-1] == "username" for loc in locs)
    # 校验错误里不能带 input（可能是密码原文）
    assert all(set(err) == {"loc", "type", "msg"} for err in body["data"]["errors"])
