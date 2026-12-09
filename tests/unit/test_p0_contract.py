"""单元测试：统一响应信封与请求上下文（T-P0-04 ~ T-P0-05）。"""

from __future__ import annotations

import time

from app.core.context import (
    MAX_REQUEST_ID_LEN,
    get_request_id,
    new_request_id,
    reset_request_id,
    sanitize_request_id,
    set_request_id,
)
from app.core.response import fail, ok


def test_p0_04_response_envelope_ok() -> None:
    """T-P0-04 成功响应结构固定，request_id 自动注入。"""
    token = set_request_id("trace-abc")
    try:
        resp = ok({"hello": "world"})
    finally:
        # 必须恢复上下文，否则会污染同文件里后面的用例
        reset_request_id(token)

    assert resp.code == "OK"
    assert resp.message == "success"
    assert resp.data == {"hello": "world"}
    assert resp.request_id == "trace-abc"  # 从 contextvar 取，业务代码不用传
    # 毫秒时间戳（13 位），不是秒
    assert resp.timestamp > 1_600_000_000_000
    assert abs(resp.timestamp - int(time.time() * 1000)) < 5_000


def test_p0_05_response_envelope_fail_and_request_id_sanitize() -> None:
    """T-P0-05 失败响应 + request_id 清洗规则。

    request_id 来自请求头，属于不可信输入：必须过滤控制字符（防响应头注入/日志伪造）
    并限制长度（防超长值撑爆日志）。
    """
    resp = fail("NOT_FOUND", "不存在", {"id": 1})
    assert resp.code == "NOT_FOUND"
    assert resp.data == {"id": 1}

    # 正常值原样保留
    assert sanitize_request_id("abc-123") == "abc-123"
    # 控制字符（\r\n 可造成响应头注入）被剔除
    assert sanitize_request_id("a\r\nb") == "ab"
    # 纯空白/None → None（由调用方生成新的）
    assert sanitize_request_id("   ") is None
    assert sanitize_request_id(None) is None
    # 超长截断到 64
    assert len(sanitize_request_id("x" * 200) or "") == MAX_REQUEST_ID_LEN

    # 生成器产出 32 位十六进制
    generated = new_request_id()
    assert len(generated) == 32
    assert all(ch in "0123456789abcdef" for ch in generated)

    # 不在请求上下文时，兜底值是 "-"，而不是空串（日志里一眼可辨）
    assert get_request_id() == "-"
