"""单元测试：配置系统（T-P0-01 ~ T-P0-03）。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_p0_01_settings_defaults_and_derived_fields() -> None:
    """T-P0-01 配置默认值与派生属性。

    _env_file=None 的作用：不读本地 .env，让用例只受"显式入参 + 环境变量"影响，
    否则你本地 .env 改一行，测试结果就变了（不可重复的测试是坏测试）。
    """
    settings = Settings(_env_file=None)  # type: ignore[call-arg]

    # conftest 把 APP_ENV 设成了 test，环境变量优先级高于默认值
    assert settings.app_env == "test"
    assert settings.is_test is True
    assert settings.is_prod is False

    # 逗号分隔字符串 → 列表（手写 .env 最不容易出错的形式）
    assert settings.cors_origin_list == ["http://localhost:5173"]
    # 探针路径集合，用于把访问日志降级为 DEBUG
    assert "/health" in settings.skip_path_set
    # 非生产环境默认不输出 JSON 日志（人看彩色文本更方便）
    assert settings.use_json_log is False


def test_p0_02_prod_guard_rejects_unsafe_config() -> None:
    """T-P0-02 生产环境配置不安全 → 拒绝启动。

    这是"配置错误上线"的最后一道闸：文档会被人忘记，代码不会。
    """
    with pytest.raises(ValidationError) as excinfo:
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="prod",
            docs_enabled=True,  # 生产还开着 Swagger
            db_echo=True,  # 生产打印 SQL
            startup_check_strict=False,
            log_level="DEBUG",
            database_url="mysql+aiomysql://u:change_me_123@h:3306/db",
            # 显式传占位值：conftest 里设置了环境变量，不覆盖就取不到占位值
            admin_bootstrap_token="CHANGE_ME_ADMIN_TOKEN",
        )

    message = str(excinfo.value)
    # 一次性报出所有问题，而不是"改一个报一个"
    assert "DOCS_ENABLED" in message
    assert "DB_ECHO" in message
    assert "STARTUP_CHECK_STRICT" in message
    assert "LOG_LEVEL" in message
    assert "占位值" in message
    # P1 新增：管理端临时令牌也不许是占位值
    assert "ADMIN_BOOTSTRAP_TOKEN" in message


def test_p0_03_prod_guard_accepts_hardened_config() -> None:
    """T-P0-03 合规的生产配置可以正常启动。"""
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="prod",
        docs_enabled=False,
        db_echo=False,
        startup_check_strict=True,
        log_level="INFO",
        database_url="mysql+aiomysql://auth_app:Str0ng-Passw0rd@db.internal:3306/auth_center",
        cors_origins="https://app.example.com",
        # P1 起生产环境还必须显式配置管理令牌（占位值会被红线拦下）
        admin_bootstrap_token="prod-admin-token-8f3c1d",
    )
    assert settings.is_prod is True
    # 生产自动切 JSON 日志，方便 ELK/Loki 采集
    assert settings.use_json_log is True
