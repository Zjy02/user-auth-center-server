"""P1 单元测试：密码哈希（T-P1-01 ~ T-P1-02）。"""

from __future__ import annotations

from app.core.security import hash_password, verify_password


def test_p1_01_password_hash_is_argon2id_and_salted() -> None:
    """T-P1-01 哈希格式必须是 Argon2id，且同一密码两次哈希不同（含随机 salt）。"""
    raw = "Str0ng_Pass_9x"
    first = hash_password(raw)
    second = hash_password(raw)

    # $argon2id$v=19$m=65536,t=3,p=4$<salt>$<hash>
    assert first.startswith("$argon2id$v=19$")
    assert first != second, "两次哈希相同说明 salt 没生效，彩虹表可以批量破解"
    assert raw not in first, "哈希里绝不能出现明文"


def test_p1_02_verify_password_correct_and_tampered() -> None:
    """T-P1-02 正确密码通过；错误密码、损坏哈希都返回 False（不抛异常）。"""
    raw = "Str0ng_Pass_9x"
    hashed = hash_password(raw)

    assert verify_password(raw, hashed) is True
    assert verify_password("Wrong_Pass_9x", hashed) is False
    # 数据库里存了垃圾值（历史脏数据/被篡改）时，登录应当"校验失败"而不是 500
    assert verify_password(raw, "not-a-valid-hash") is False
    assert verify_password(raw, "") is False
