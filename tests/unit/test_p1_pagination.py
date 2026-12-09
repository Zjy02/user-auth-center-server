"""P1 单元测试：分页元信息计算（T-P1-04）。"""

from __future__ import annotations

from app.schemas.common import build_page_meta


def test_p1_04_page_meta_math() -> None:
    """T-P1-04 分页计算：整除不多一页、空结果 0 页、余数进一。"""
    # 恰好整除 → 2 页（不是 3 页）
    meta = build_page_meta(page=1, page_size=10, total=20)
    assert (meta.total_pages, meta.total) == (2, 20)

    # 空数据 → 0 页（不是 1 页）
    meta = build_page_meta(page=1, page_size=20, total=0)
    assert meta.total_pages == 0

    # 有余数 → 进一
    meta = build_page_meta(page=3, page_size=20, total=41)
    assert meta.total_pages == 3
    assert meta.page == 3

    # 单条
    meta = build_page_meta(page=1, page_size=100, total=1)
    assert meta.total_pages == 1
