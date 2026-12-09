"""通用 Pydantic 模型：分页与请求/响应公共结构。

分层原则：`schemas/` 只负责**契约**（校验入参、序列化出参），不碰数据库。
所以这里没有任何 ORM 相关代码。
"""

from __future__ import annotations

from math import ceil
from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageMeta(BaseModel):
    """分页元信息。前端做分页器需要这 4 个值，缺一个都得自己算。"""

    page: int = Field(description="当前页码，从 1 开始")
    page_size: int = Field(description="每页条数")
    total: int = Field(description="总记录数")
    total_pages: int = Field(description="总页数")


class PageData(BaseModel, Generic[T]):
    """分页数据体：`data.items` + `data.meta`。"""

    items: list[T] = Field(default_factory=list, description="当前页数据")
    meta: PageMeta


def build_page_meta(page: int, page_size: int, total: int) -> PageMeta:
    """由总数算出分页元信息。

    用 `ceil` 而不是 `total // page_size + 1`：后者在 total 恰好整除时会多算一页
    （0 条数据时还会算出 1 页），这是分页实现最常见的 off-by-one。
    """
    total_pages = ceil(total / page_size) if total > 0 else 0
    return PageMeta(page=page, page_size=page_size, total=total, total_pages=total_pages)
