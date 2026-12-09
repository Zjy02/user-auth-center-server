"""P1 集成测试：并发注册（T-P1-21）。

这是 P1 最有价值的一个用例：它证明"重复用户名由数据库唯一索引裁决"这条设计真的成立。
如果实现写成"先查再插"，20 个并发请求会全部通过检查、然后插入多条同名记录（或 500）。
"""

from __future__ import annotations

import asyncio

from httpx import AsyncClient

PASSWORD = "Str0ng_Pass_9x"


async def test_p1_21_concurrent_register_same_username(client: AsyncClient, db_ready: None) -> None:
    """T-P1-21 20 个并发同名注册：恰好 1 个 201，其余 409，且没有任何 500。"""
    payload = {"username": "racer", "password": PASSWORD}

    responses = await asyncio.gather(
        *(client.post("/api/v1/auth/register", json=payload) for _ in range(20))
    )

    statuses = [resp.status_code for resp in responses]
    assert statuses.count(201) == 1, f"应恰好成功一次，实际 {statuses.count(201)} 次"
    assert statuses.count(409) == 19, f"其余都应是冲突，实际状态码分布 {sorted(set(statuses))}"
    assert 500 not in statuses, "并发冲突必须被翻译成 409，不能变成 500"

    # 冲突响应要指明字段，便于前端提示"用户名已被占用"
    conflict = next(resp for resp in responses if resp.status_code == 409)
    assert conflict.json()["code"] == "USER_ALREADY_EXISTS"
    assert conflict.json()["data"]["field"] == "username"


async def test_p1_22_concurrent_register_distinct_users(
    client: AsyncClient, db_ready: None
) -> None:
    """T-P1-22 20 个并发不同用户注册：全部成功（连接池与事务边界在并发下不互相干扰）。"""
    responses = await asyncio.gather(
        *(
            client.post(
                "/api/v1/auth/register",
                json={"username": f"parallel{index:02d}", "password": PASSWORD},
            )
            for index in range(20)
        )
    )

    assert [resp.status_code for resp in responses] == [201] * 20
