"""P1 单元测试：密码强度校验（T-P1-03）。"""

from __future__ import annotations

import pytest

from app.core.exceptions import BizError
from app.services.user_service import validate_password_strength


def test_p1_03_password_policy_rejects_and_reports_all_reasons() -> None:
    """T-P1-03 密码策略：长度、与用户名关系、弱口令；且**一次报全部**原因。"""
    # 合格密码不该抛异常
    validate_password_strength("Str0ng_Pass_9x", "alice")

    # 太短
    with pytest.raises(BizError) as excinfo:
        validate_password_strength("Ab1_", "alice")
    assert excinfo.value.code == "INVALID_PARAMS"
    assert excinfo.value.data is not None
    reasons = excinfo.value.data["reasons"]
    assert any("长度" in r for r in reasons)

    # 与用户名相同
    with pytest.raises(BizError) as excinfo:
        validate_password_strength("alice", "alice")
    reasons = excinfo.value.data["reasons"]
    assert any("不能与用户名相同" in r for r in reasons)

    # 包含用户名（大小写不敏感）
    with pytest.raises(BizError) as excinfo:
        validate_password_strength("Alice_2026x", "alice")
    reasons = excinfo.value.data["reasons"]
    assert any("不能包含用户名" in r for r in reasons)

    # 常见弱口令
    with pytest.raises(BizError) as excinfo:
        validate_password_strength("password", "bob")
    reasons = excinfo.value.data["reasons"]
    assert any("弱口令" in r for r in reasons)

    # 同时命中多条规则时，必须一次返回全部（避免"改一个报一个"）
    with pytest.raises(BizError) as excinfo:
        validate_password_strength("password", "password")
    reasons = excinfo.value.data["reasons"]
    assert len(reasons) >= 3
