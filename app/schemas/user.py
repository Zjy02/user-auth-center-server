"""用户相关的请求/响应模型。

命名约定（全项目统一）：

* `XxxIn`     —— 请求体（入参）
* `XxxOut`    —— 响应体（出参）
* `XxxUpdate` —— 部分更新的入参（所有字段可选）

**安全约定的落地点**：`UserOut` 里根本没有 `password_hash` 字段。
不是"记得别返回"，而是"结构上返回不了" —— 这比 code review 可靠。
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, field_validator

if TYPE_CHECKING:  # 只用于类型标注，避免 schemas 层在运行时依赖 ORM 层
    from app.models.user import User

# 用户名规则：4-32 位，字母/数字/下划线/连字符。
# 故意不允许中文和空格：登录名要出现在 URL、日志、Redis key 里，字符集越窄越安全省事。
USERNAME_PATTERN = r"^[A-Za-z0-9_-]{4,32}$"

# 邮箱用宽松的"结构校验"而不是 RFC 5322 全量校验：
# 全量校验的正则极其复杂且仍会误判，真正的有效性只能靠发信验证。
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^[0-9+\-]{5,20}$")


class UserRegisterIn(BaseModel):
    """注册入参（公开接口）。"""

    username: str = Field(
        min_length=4, max_length=32, pattern=USERNAME_PATTERN, description="登录名，4-32 位"
    )
    # 只做长度约束；"不能包含用户名""不能是弱口令"等业务规则放在 service 层，
    # 因为它们需要拿 username 做上下文，且 P5 会扩展更复杂策略（Pydantic 里写不方便复用）。
    password: str = Field(min_length=8, max_length=64, description="密码，8-64 位")
    email: str | None = Field(default=None, max_length=128, description="邮箱，可空")
    phone: str | None = Field(default=None, max_length=20, description="手机号，可空")
    nickname: str = Field(default="", max_length=64, description="昵称，可空")

    @field_validator("email")
    @classmethod
    def _check_email(cls, value: str | None) -> str | None:
        """空字符串统一转 None。

        这样"不想填邮箱"和"填了个空串"在数据库里是同一个状态（NULL），
        否则唯一索引会把多个空串判为重复（空串不是 NULL）。
        """
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if not _EMAIL_RE.match(value):
            raise ValueError("邮箱格式不正确")
        return value

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if not _PHONE_RE.match(value):
            raise ValueError("手机号格式不正确")
        return value

    @field_validator("nickname")
    @classmethod
    def _strip_nickname(cls, value: str) -> str:
        return value.strip()


class UserAdminCreateIn(UserRegisterIn):
    """管理端创建用户：在注册入参基础上多一个 status，允许直接建禁用态账号。"""

    status: int = Field(default=1, ge=0, le=1, description="1=启用 0=禁用")


class UserUpdateIn(BaseModel):
    """部分更新：只改传了的字段。

    注意 `exclude_unset=True` 的用法（见 service 层）——
    它能区分"没传这个字段"和"传了 null"，这是 PATCH 语义的核心。
    """

    nickname: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=128)
    phone: str | None = Field(default=None, max_length=20)
    status: int | None = Field(default=None, ge=0, le=1, description="1=启用 0=禁用")

    @field_validator("email")
    @classmethod
    def _check_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if not _EMAIL_RE.match(value):
            raise ValueError("邮箱格式不正确")
        return value

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if not _PHONE_RE.match(value):
            raise ValueError("手机号格式不正确")
        return value


class UserOut(BaseModel):
    """用户出参。

    `model_config = ConfigDict(from_attributes=True)` 允许直接从 ORM 对象构造
    （`UserOut.model_validate(user)`）；但 `roles` 需要把 Role 对象转成 code 列表，
    所以统一走 `from_user()` 这个显式映射函数 —— 显式胜过魔法。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: str | None = None
    phone: str | None = None
    nickname: str = ""
    status: int
    is_superuser: bool = False
    roles: list[str] = Field(default_factory=list, description="角色 code 列表")
    last_login_at: datetime | None = None
    created_at: datetime

    @classmethod
    def from_user(cls, user: User) -> UserOut:
        """ORM → DTO。roles 只输出 code（前端只需要 code，不需要整张角色表）。"""
        return cls(
            id=user.id,
            username=user.username,
            email=user.email,
            phone=user.phone,
            nickname=user.nickname,
            status=user.status,
            is_superuser=user.is_superuser,
            roles=[role.code for role in user.roles],
            last_login_at=user.last_login_at,
            created_at=user.created_at,
        )
