"""配置管理：环境变量 + `.env` → 强类型 `Settings`。

三条原则（对应十二要素应用的 III. Config）：

1. **配置来自环境**，不写死在代码里 —— 同一个镜像换个 `.env` 就能在 dev/staging/prod 运行。
2. **启动即校验（fail fast）**：缺配置、或生产环境出现危险配置（开了 debug、暴露 Swagger、
   给了通配 CORS），进程直接起不来。让错误在启动时暴露，而不是等某个请求才 500。
3. **单例 + 可重置**：进程内只解析一次（`lru_cache`），测试里 `reset_settings()` 换一套环境。

关于命名：环境变量大小写不敏感，`.env` 里写 `DATABASE_URL` 或 `database_url` 都行。
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# 生产环境里出现这些子串，说明配置没改过（占位密码），必须拒绝启动。
_PLACEHOLDER_SECRETS = ("change_me", "changeme", "your_password")


class Settings(BaseSettings):
    """全部运行时配置。字段默认值 = 本地开发可跑的最小配置。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",  # .env 里有多余变量时不报错（.env 常被多个项目复用）
    )

    # ---------------- 应用 ----------------
    app_env: Literal["dev", "test", "prod"] = Field(default="dev", description="运行环境")
    app_name: str = Field(default="user-auth-center", description="服务名，写进日志与 /health")
    app_version: str = Field(default="0.1.0", description="版本号，写进 /api/v1/meta/version")
    api_prefix: str = Field(default="/api/v1", description="业务接口统一前缀")
    docs_enabled: bool = Field(default=True, description="是否暴露 /docs、/redoc、/openapi.json")
    startup_check_strict: bool = Field(
        default=False,
        description="依赖不可用时是否拒绝启动。开发期 false 便于先起服务，生产必须 true",
    )
    git_commit: str = Field(default="", description="构建时注入的 commit，便于确认线上版本")
    # P1 的管理端认证是"共享令牌"临时方案（P3 接入 RBAC 后删除）。
    # 默认值是明显的占位符：生产环境会因此拒绝启动，逼你显式配置。
    admin_bootstrap_token: str = Field(
        default="CHANGE_ME_ADMIN_TOKEN",
        description="管理端临时令牌（请求头 X-Admin-Token）；P3 起废弃",
    )

    # ---------------- MySQL ----------------
    database_url: str = Field(
        # 这里刻意只放占位口令：真实密码写在本地 .env（不进 git）。
        # 忘了配置就会连接失败并报错，而不是"悄悄用某个默认密码连上"。
        default="mysql+aiomysql://auth_app:CHANGE_ME@127.0.0.1:3306/auth_center?charset=utf8mb4",
        description="SQLAlchemy async DSN；驱动固定 aiomysql（纯 Python，无需编译）",
    )
    db_pool_size: int = Field(default=10, description="连接池常驻连接数")
    db_max_overflow: int = Field(default=5, description="连接池允许的临时溢出连接数")
    db_pool_recycle: int = Field(
        default=1800, description="连接最大存活秒数，避免被 MySQL 单方面断连"
    )
    db_pool_pre_ping: bool = Field(default=True, description="取连接前先 ping，自动剔除失效连接")
    db_echo: bool = Field(default=False, description="是否打印 SQL（仅本地调试，生产禁止）")

    # ---------------- Redis ----------------
    redis_url: str = Field(
        default="redis://127.0.0.1:6379/0",
        description="Redis DSN；测试用 db=15，业务默认 0",
    )

    # ---------------- 日志 ----------------
    log_level: str = Field(default="INFO", description="DEBUG/INFO/WARNING/ERROR")
    log_json: bool | None = Field(
        default=None, description="是否输出 JSON 日志；None 表示按环境自动决定（生产 JSON）"
    )
    log_dir: str = Field(default="logs", description="日志文件目录；test 环境不落盘")

    # ---------------- CORS ----------------
    # 为什么用逗号分隔字符串而不是 list[str]？
    # pydantic-settings 对 list 字段要求环境变量是 JSON 数组（CORS_ORIGINS=["a","b"]），
    # 手写 .env 极易写错。逗号分隔更符合直觉，由下面的属性拆开。
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        description="允许的跨域来源，逗号分隔",
    )
    cors_allow_credentials: bool = Field(
        default=False, description="是否允许携带 Cookie（Bearer 方案下应为 false）"
    )

    # ---------------- 请求/探活 ----------------
    request_id_header: str = Field(default="X-Request-Id", description="请求 ID 的 HTTP 头名")
    access_log_skip_paths: str = Field(
        default="/health,/health/ready,/metrics",
        description="访问日志降为 DEBUG 的路径（避免探针刷屏）",
    )
    probe_timeout_seconds: float = Field(
        default=2.0, description="依赖探活超时，防止健康检查被拖死"
    )

    # ---------------- 派生属性（不来自环境变量） ----------------
    @property
    def is_prod(self) -> bool:
        return self.app_env == "prod"

    @property
    def is_test(self) -> bool:
        return self.app_env == "test"

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def skip_path_set(self) -> set[str]:
        return {item.strip() for item in self.access_log_skip_paths.split(",") if item.strip()}

    @property
    def use_json_log(self) -> bool:
        """None → 生产 JSON（便于采集）、非生产彩色文本（便于人看）。"""
        if self.log_json is not None:
            return self.log_json
        return self.is_prod

    # ---------------- 校验 ----------------
    @field_validator("app_env", mode="before")
    @classmethod
    def _lower_env(cls, value: object) -> object:
        return value.lower() if isinstance(value, str) else value

    @field_validator("log_level")
    @classmethod
    def _normalize_log_level(cls, value: str) -> str:
        level = value.upper()
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if level not in allowed:
            raise ValueError(f"LOG_LEVEL 必须是 {sorted(allowed)} 之一")
        return level

    @model_validator(mode="after")
    def _guard_production(self) -> Settings:
        """生产环境的安全红线。

        这类"启动自检"比文档里的检查清单可靠得多：人一定会忘记，而代码不会。
        注意：这里一次性收集所有问题再抛出，避免"改一个报一个"的折磨。
        """
        if self.app_env != "prod":
            return self

        problems: list[str] = []
        if self.docs_enabled:
            problems.append("DOCS_ENABLED 必须为 false（生产不应公开接口文档）")
        if self.db_echo:
            problems.append("DB_ECHO 必须为 false（生产禁止打印 SQL）")
        if not self.startup_check_strict:
            problems.append("STARTUP_CHECK_STRICT 必须为 true（依赖不可用时应拒绝启动）")
        if self.log_level == "DEBUG":
            problems.append("LOG_LEVEL 不能为 DEBUG")
        if "*" in self.cors_origin_list and self.cors_allow_credentials:
            problems.append("CORS_ORIGINS 为 * 时禁止同时开启 CORS_ALLOW_CREDENTIALS")
        lowered = self.database_url.lower()
        if any(token in lowered for token in _PLACEHOLDER_SECRETS):
            problems.append("DATABASE_URL 里的密码仍是占位值，请改成真实强密码")
        if any(token in self.admin_bootstrap_token.lower() for token in _PLACEHOLDER_SECRETS):
            problems.append("ADMIN_BOOTSTRAP_TOKEN 仍是占位值，请改成强随机串")
        if problems:
            raise ValueError("生产环境配置不安全：" + "；".join(problems))
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """进程内单例。任何地方 import 后调用它，拿到的是同一份配置。"""
    return Settings()


def reset_settings() -> None:
    """清空单例缓存。测试里切换环境变量后必须调用，否则会读到旧配置。"""
    get_settings.cache_clear()
