# =============================================================================
# 常用命令封装。原则：任何一条 CI 会跑的命令，本地都必须能用 make 一行跑起来。
#   make help    查看全部命令
# =============================================================================
.DEFAULT_GOAL := help
SHELL := /bin/bash

.PHONY: help install run test test-cov lint fmt fmt-check type check keygen db-init clean migrate migrate-down seed

help: ## 显示可用命令
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

install: ## 安装/同步依赖（含 dev 组）
	uv sync

run: ## 本地启动（热重载，只监听 app/ 目录）
	# --reload-dir app：否则 uvicorn 会监听当前目录，logs/、docs/ 一有写入就重启
	uv run uvicorn app.main:app --reload --reload-dir app --port 8000

test: ## 跑全部测试
	uv run pytest

test-cov: ## 跑测试并输出覆盖率（门槛 80%）
	uv run pytest --cov=app --cov-report=term-missing --cov-report=html

lint: ## 静态检查（只报告不修改）
	uv run ruff check .
	uv run mypy app

fmt: ## 自动格式化 + 自动修复可修复的 lint 问题
	uv run ruff format .
	uv run ruff check --fix .

fmt-check: ## CI 用：检查格式是否被改过
	uv run ruff format --check .

type: ## 只跑类型检查
	uv run mypy app

check: fmt-check lint test ## 提交前一把梭：格式 + 检查 + 测试

migrate: ## 应用数据库迁移（alembic upgrade head）
	uv run alembic upgrade head

migrate-down: ## 回滚最近一次迁移
	uv run alembic downgrade -1

seed: ## 初始化权限/角色/超管种子数据（幂等）
	uv run python scripts/seed.py

keygen: ## 生成 JWT 签名密钥对
	uv run python scripts/keygen.py

db-init: ## 初始化本地数据库（需要 MySQL root 密码，交互输入）
	mysql -u root -p < scripts/init_db.sql

clean: ## 清理本地缓存与临时产物
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
