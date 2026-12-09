# 用户权限中心服务 —— 方案设计文档

| 项目 | 内容 |
| --- | --- |
| 文档编号 | DES-001 |
| 版本 | v1.0 |
| 对应需求 | [REQ-001 v1.0](./01-requirements.md) |
| 最后更新 | 2026-12-01 |
| 读者 | 需求方（唯一开发者）+ 后续接手的 AI |

---

## 1. 设计目标与原则

| 原则 | 落地方式 |
| --- | --- |
| **认证中心只有一个** | 用户/角色/权限/客户端都只存这一份；业务服务不许再建用户表 |
| **热路径不打网络** | 业务服务验签用 JWKS 本地验签（RS256），不回调认证中心 |
| **分层单向依赖** | `api → service → repository → model`，反向 import 在 CI 中禁止 |
| **同步简单、异步高效** | 全链路 async（FastAPI + async SQLAlchemy + redis asyncio），IO 密集场景吞吐更高 |
| **默认安全** | 令牌短命、密码慢哈希、错误信息不泄露、日志脱敏；安全是默认值而不是可选项 |
| **可测试** | 业务逻辑不写死在路由里；外部依赖（DB/Redis/时钟）可注入，便于单测 |
| **拒绝过度设计** | 不上微服务、不上消息队列、不上 K8s；单体 + 清晰边界 + Docker 足够 |

**一句话架构**：一个 FastAPI 单体服务 + MySQL（持久化）+ Redis（会话/缓存/限流），
对外提供 4 类接口：**认证接口**、**管理接口**、**OAuth2 标准接口**、**运维接口**。

---

## 2. 技术选型

### 2.1 最终选型表

| 关注点 | 选型 | 版本基线 | 为什么选它 / 备选为什么放弃 |
| --- | --- | --- | --- |
| 运行时 | **Python 3.12** | 3.12.x | 本机默认是 3.14.5，但 `asyncmy`/`argon2-cffi` 等 C 扩展在 3.14 上未必有预编译 wheel，编译失败对初学者是灾难。3.12 生态最稳、wheel 最全、也仍是主流生产版本 |
| 包管理 | **uv** | ≥ 0.5 | 比 pip/poetry 快 10 倍以上，`uv sync` / `uv run` 零心智负担，自动管理 Python 版本（`uv python install 3.12`）。备选 poetry：慢且在 CI 上常卡依赖解析 |
| Web 框架 | **FastAPI** | ≥ 0.115 | 原生 async、Pydantic 校验、自动 OpenAPI 文档、依赖注入（做鉴权极其顺手）。备选 Django：自带 ORM/Admin 很重，且是"全栈框架"思路，学不到接口设计；Flask 无类型、无依赖注入 |
| ASGI 服务器 | **Uvicorn**（开发）/ **Gunicorn + UvicornWorker**（生产） | — | Gunicorn 负责多进程管理与优雅重启，Uvicorn 负责协议，是 FastAPI 生产标准组合 |
| 校验/配置 | **Pydantic v2** + **pydantic-settings** | v2 | 请求/响应 DTO 与配置同源；v2 比 v1 快 5–50 倍 |
| ORM | **SQLAlchemy 2.0（async）** | 2.0.x | Python 事实标准，`select()` 2.0 风格 + 类型标注对 mypy 友好。备选 Tortoise ORM：生态小、迁移工具弱 |
| MySQL 驱动 | **aiomysql**（纯 Python） | ≥ 0.2 | 基于 PyMySQL，**纯 Python 无需编译**，在 3.12/3.14 上都不会装不上；性能足够本项目。备选 asyncmy 更快但需要编译，出问题排查成本高（可在 P6 压测后作为优化项） |
| 迁移 | **Alembic** | ≥ 1.13 | 与 SQLAlchemy 同源；每次改表都有可回滚脚本，是"中级后端"必须掌握的技能 |
| 缓存/会话 | **Redis 7+** + **redis-py（asyncio）** | ≥ 5.0 | 刷新令牌存储、jti 黑名单、权限缓存、限流，全部依赖 Redis 的 TTL 与原子操作。本机已装 Redis 8.10 |
| 密码哈希 | **pwdlib[argon2]**（Argon2id） | ≥ 0.2 | Argon2id 是 OWASP 当前推荐；`passlib` 已长期不维护（且与 bcrypt 4.x 有兼容坑），新项目不要再用 |
| JWT | **PyJWT** + **cryptography** | ≥ 2.9 | 只需要签名/验签，不需要完整的 OAuth 库；RS256 用 `cryptography` 生成/加载 RSA 密钥 |
| 日志 | **loguru** | ≥ 0.7 | 一行配置即获得结构化彩色/JSON 日志 + 自动文件轮转；比标准 logging 少 80% 样板代码。备选 structlog：更纯粹但配置成本高 |
| HTTP 客户端（测试/内部调用） | **httpx** | ≥ 0.27 | 支持 ASGI transport，测试时不用真的起服务器 |
| 测试 | **pytest** + **pytest-asyncio** + **fakeredis** + **pytest-cov** | — | 单元测试不依赖真实中间件，跑得快 |
| 压测 | **locust** | ≥ 2.20 | Python 写压测脚本，能复用项目的 schema |
| 代码质量 | **ruff**（lint + format）+ **mypy** + **pre-commit** | — | ruff 一个工具替代 flake8/isort/black；pre-commit 把检查卡在提交前 |
| 容器化 | **Docker**（多阶段构建）+ **docker-compose** | — | 注意：本机**未安装 Docker**，开发期不用容器，P7 部署阶段再装（部署文档会给出步骤） |
| 反向代理 | **Nginx** | — | TLS 终止、静态限流、`X-Request-Id` 透传、健康检查摘流 |
| CI | **GitHub Actions** | — | lint → type → test → 构建镜像，一条 pipeline 走完 |
| 监控 | **prometheus-fastapi-instrumentator** + Prometheus + Grafana | — | 指标先暴露，面板后补（P2） |

### 2.2 关键选型说明（面试/复盘可直接用）

1. **为什么 JWT 用 RS256 而不是 HS256？**
   HS256 需要所有验签方共享同一个密钥 —— 只要有一个业务服务泄露密钥，全系统令牌可被伪造。
   RS256 下认证中心持有私钥签发，业务服务只拿公钥验签，泄露公钥无法伪造令牌。
   代价是签名慢（约 1ms/次），但对认证中心（签发侧 QPS 不高）完全可接受。

2. **为什么刷新令牌不用 JWT？**
   刷新令牌必须**可撤销、可轮换、可检测重放**，这些都需要服务端状态。
   用 32 字节随机串 + Redis 存储，天然满足；用 JWT 反而要额外维护黑名单，得不偿失。

3. **为什么 access token 的权限不直接塞进 JWT？**
   权限多了 JWT 会膨胀（HTTP 头体积、每次请求解析成本），且权限变更多签发的 token 会长期携带旧权限。
   方案：JWT 只放 `roles` 概要和 `ver`（令牌版本），权限明细走 Redis 缓存（5 分钟 TTL + 版本号失效）。

4. **为什么还要做 introspect，本地验签不够吗？**
   本地验签无法感知"用户被禁用/令牌被吊销"这类**实时**状态（access token 最长 15 分钟窗口）。
   敏感操作（转账、改密码、后台管理）用 introspect 拿到强一致结果；普通读接口用本地验签吃性能红利。两种手段并存是业界常态。

---

## 3. 总体架构

### 3.1 逻辑架构

```mermaid
flowchart TB
    subgraph 接入层
      N[Nginx<br/>TLS/限流/请求ID]
    end
    subgraph 应用层["FastAPI 应用 (Gunicorn × N worker)"]
      M[中间件<br/>CORS·TraceId·访问日志·异常]
      API[API 路由层<br/>参数校验·依赖鉴权]
      SVC[Service 业务层<br/>事务·业务规则]
      REPO[Repository 数据访问层]
      INFRA[基础设施<br/>DB Session·Redis·JWT·Hash]
      M --> API --> SVC --> REPO --> INFRA
    end
    N --> M
    INFRA --> DB[("MySQL<br/>users/roles/perms")]
    INFRA --> RD[("Redis<br/>rt/bl/perm/ratelimit")]
    EXT["业务服务 / 内部服务"] -->|JWKS 公钥| N
    EXT -->|introspect / client_credentials| N
```

### 3.2 部署拓扑（生产）

```mermaid
flowchart LR
    C["客户端"] -->|HTTPS 443| NG["Nginx<br/>(2 vCPU)"]
    NG -->|"HTTP 127.0.0.1:8000"| A1["api 容器 A"]
    NG --> A2["api 容器 B (可选)"]
    A1 --> MY[("MySQL 8<br/>主库 + 每日备份")]
    A2 --> MY
    A1 --> RE[("Redis 7<br/>AOF 持久化")]
    A2 --> RE
    MON["Prometheus + Grafana"] -.->|/metrics| A1
```

单机部署（推荐起步）：1 台 4C8G 云主机跑 `docker compose`（nginx + api + mysql + redis）。
扩展时：api 无状态，直接加副本；MySQL/Redis 上云托管。

---

## 4. 代码结构与分层规则

### 4.1 目录结构（目标终态）

```text
user-auth-center-server/
├── app/
│   ├── main.py                     # 应用工厂 create_app()：装配中间件/路由/异常/生命周期
│   ├── api/
│   │   ├── deps.py                 # 公共依赖：get_db、get_current_user、require_permissions
│   │   └── v1/
│   │       ├── __init__.py         # 聚合 APIRouter（v1 前缀）
│   │       ├── auth.py             # 登录/刷新/登出/me
│   │       ├── users.py            # 用户管理（管理端）
│   │       ├── roles.py            # 角色与角色-权限
│   │       ├── permissions.py      # 权限（P2 开放）
│   │       ├── clients.py          # 服务客户端管理
│   │       ├── oauth.py            # /oauth/token、/oauth/introspect、/.well-known/jwks.json
│   │       └── meta.py             # 版本信息
│   ├── health.py                   # /health、/health/ready（运维接口挂在根路径，不套信封）
│   ├── core/
│   │   ├── config.py               # Settings（pydantic-settings），单例 get_settings()
│   │   ├── constants.py            # 错误码枚举、权限码常量、Redis key 模板
│   │   ├── context.py              # ContextVar 传递 request_id（≈ Node AsyncLocalStorage）
│   │   ├── exceptions.py           # BizError 体系 + 全局异常处理器
│   │   ├── response.py             # 统一响应包装 Ok()/PageOk()
│   │   ├── logging.py              # loguru 配置（开发彩色 / 生产 JSON）
│   │   ├── security.py             # 密码哈希、JWT 签发/验签、密钥加载
│   │   └── middlewares.py          # TraceIdMiddleware、AccessLogMiddleware、限流中间件
│   ├── models/                     # SQLAlchemy ORM（只描述表，不含业务）
│   │   ├── base.py                 # Base、TimestampMixin、软删除 Mixin
│   │   ├── user.py  role.py  permission.py  client.py  log.py
│   ├── schemas/                    # Pydantic DTO（请求/响应），与 models 严格分离
│   │   ├── common.py               # Resp、PageMeta、分页入参
│   │   ├── auth.py  user.py  role.py  permission.py  client.py
│   ├── services/                   # 业务编排（事务边界在这一层）
│   │   ├── auth_service.py  user_service.py  rbac_service.py
│   │   ├── client_service.py  token_service.py  audit_service.py
│   ├── repositories/               # 纯数据访问（只有 SQL，不含业务判断）
│   │   ├── base.py  user_repo.py  role_repo.py  permission_repo.py
│   │   ├── client_repo.py  log_repo.py
│   ├── infra/
│   │   ├── db.py                   # async engine / sessionmaker / get_session
│   │   ├── redis.py                # Redis 连接池、Lua 脚本注册
│   │   ├── cache.py                # 权限缓存与版本号封装
│   │   └── rate_limit.py           # 滑动窗口限流器
│   └── utils/
│       ├── mask.py  time.py  pagination.py  token_hash.py
├── alembic/
│   ├── env.py
│   └── versions/
├── tests/
│   ├── conftest.py                 # 全局 fixture：app、db、redis、client、factory
│   ├── unit/                       # security、token、rbac 计算、mask
│   ├── integration/                # 走 API 的接口测试（真 DB 事务回滚）
│   └── e2e/                        # 完整用户旅程：注册→登录→刷新→登出
├── scripts/
│   ├── seed.py                     # 种子数据：超管、角色、权限
│   ├── keygen.py                   # 生成 RSA 密钥对
│   └── cleanup.py                  # 过期数据清理（P6）
├── deploy/
│   ├── Dockerfile
│   ├── docker-compose.yml
│   ├── nginx.conf
│   └── .env.example
├── docs/
│   ├── 01-requirements.md  design.md  03-roadmap.md  04-progress.md
│   └── phases/                     # P0~P7 的阶段验收文档（测试清单 + 验证命令 + 结果）
├── pyproject.toml  uv.lock  .python-version  Makefile  .pre-commit-config.yaml
└── README.md
```

### 4.2 分层职责与禁止事项

| 层 | 可以做什么 | 绝对不能做 |
| --- | --- | --- |
| `api/`（路由） | 收参数、调 service、包装响应、声明依赖鉴权 | 写 SQL、写业务规则、开事务 |
| `services/` | 业务规则、事务边界、编排多个 repo、写审计日志 | 直接 isinstance 判断 HTTP 状态、抛 HTTPException |
| `repositories/` | 拼 SQL、返回 ORM 对象/元组 | 加密密码、判权限、抛业务异常 |
| `models/` | 表结构、关系、索引声明 | 业务方法（如 `verify_password`） |
| `schemas/` | 出入参校验、字段级约束、序列化 | 访问数据库 |

**依赖方向检查**（CI 里用 `import-linter` 或简单 grep 兜底）：
`api → services → repositories → models`；`core/infra` 可被任何层依赖，但它们不 import `api`。

### 4.3 一个完整的调用链示例（登录）

```python
# api/v1/auth.py —— 只做三件事：接参、调服务、包响应
@router.post("/login", response_model=Resp[TokenPair])
async def login(payload: LoginIn, svc: AuthService = Depends(get_auth_service)):
    pair = await svc.login(payload)      # HTTP 无关，可单测
    return Ok(pair)

# services/auth_service.py —— 业务规则在这里，事务在这里
class AuthService:
    def __init__(self, session: AsyncSession, redis: Redis, clock: Clock):
        self.session = session
        self.redis = redis
        self.clock = clock                                       # 时间可注入 → 测试可"拨表"
        self.user_repo = UserRepository(session)
        self.token_repo = TokenRepository(redis)                  # Redis 当仓储用

    async def login(self, payload: LoginIn) -> TokenPair:
        async with self.session.begin():                          # 事务边界：service 层
            user = await self.user_repo.get_by_login(payload.username)
            if user is None or not verify_password(payload.password, user.password_hash):
                raise BizError(ErrorCode.BAD_CREDENTIALS)         # 不区分"用户不存在/密码错"
            if user.status != UserStatus.ACTIVE:
                raise BizError(ErrorCode.ACCOUNT_DISABLED)
            ...
```

---

## 5. 横切设计

### 5.1 配置管理

`.env`（不入 git）+ `pydantic-settings` 强类型读取，缺失关键项启动即失败（fail fast）。

```python
# app/core/config.py（节选）
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_nested_delimiter="__", extra="ignore")

    app_env: Literal["dev", "test", "prod"] = "dev"
    app_name: str = "user-auth-center"
    api_prefix: str = "/api/v1"

    database_url: str                      # mysql+aiomysql://user:pwd@127.0.0.1:3306/auth_center
    db_pool_size: int = 10
    db_pool_pre_ping: bool = True
    db_echo: bool = False

    redis_url: str = "redis://127.0.0.1:6379/0"

    jwt_issuer: str = "user-auth-center"
    jwt_audience: str = "user-auth-center-clients"
    jwt_private_key_path: str = "secrets/jwt_private.pem"
    jwt_public_key_path: str = "secrets/jwt_public.pem"
    jwt_active_kid: str = "k-2026-12"
    jwt_previous_kid: str | None = None
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 14 * 86400

    login_lock_threshold: int = 5
    login_lock_seconds: int = 900
    rate_limit_login_ip_per_min: int = 60
    rate_limit_login_user_per_min: int = 5

@lru_cache
def get_settings() -> Settings:
    return Settings()      # 进程内单例；测试用 get_settings.cache_clear() 切环境
```

### 5.2 统一响应与错误码

统一信封（前端老本行，调试友好；代价是 OpenAPI 里多一层 `data`，用泛型 `Resp[T]` 缓解）：

```jsonc
// 成功
{ "code": "OK", "message": "success", "data": { "...": "..." }, "request_id": "01H...", "timestamp": 1764567890123 }
// 失败（HTTP 状态码同时有意义，便于网关/前端拦截器处理）
{ "code": "TOKEN_EXPIRED", "message": "登录已过期，请重新登录", "data": null, "request_id": "01H..." }
```

```python
# app/core/constants.py（节选）
class ErrorCode(StrEnum):
    OK = "OK"
    INVALID_PARAMS = "INVALID_PARAMS"           # 400
    UNAUTHORIZED = "UNAUTHORIZED"               # 401 缺少令牌
    TOKEN_INVALID = "TOKEN_INVALID"             # 401 签名/格式错
    TOKEN_EXPIRED = "TOKEN_EXPIRED"             # 401 过期
    TOKEN_REVOKED = "TOKEN_REVOKED"             # 401 已登出/已吊销
    TOKEN_REUSED = "TOKEN_REUSED"               # 401 刷新令牌重放 → 全族失效
    BAD_CREDENTIALS = "BAD_CREDENTIALS"         # 401 账号或密码错误（不区分）
    ACCOUNT_LOCKED = "ACCOUNT_LOCKED"           # 423 附带 retry_after
    ACCOUNT_DISABLED = "ACCOUNT_DISABLED"       # 403
    PERMISSION_DENIED = "PERMISSION_DENIED"     # 403
    NOT_FOUND = "NOT_FOUND"                     # 404
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"   # 405
    USER_ALREADY_EXISTS = "USER_ALREADY_EXISTS" # 409
    RATE_LIMITED = "RATE_LIMITED"               # 429
    INTERNAL_ERROR = "INTERNAL_ERROR"           # 500（不暴露堆栈）
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE" # 503
```

`BizError(code, http_status, message, data?)` 由全局处理器统一转成上面信封；
未捕获异常一律 500 + `INTERNAL_ERROR`，同时用 `trace_id` 写完整堆栈到日志（响应里只回 trace_id）。

### 5.3 日志与追踪

- 每个请求分配 `request_id`（优先复用 `X-Request-Id`，否则生成 uuid4 hex；需要时间序时可换 ULID），
  写入 `contextvars`，并通过响应头回写（外部传入值必须清洗，防响应头注入）。
- loguru 的 `logger.bind(trace_id=..., user_id=..., path=...)`，生产 JSON sink → 文件 + stdout（给容器采集）。
- 访问日志字段：`method path status duration_ms client_ip user_id trace_id`。
- 脱敏规则：手机号 `138****8000`、邮箱 `a***@b.com`、令牌只留 `jti` 与前 8 位。

### 5.4 事务与幂等

- 事务边界在 **service** 层，用 `async with session.begin()`；repo 只 flush 不 commit。
- 注册、角色分配等写多表的操作必须单事务，任一失败整体回滚。
- 刷新令牌轮换、限流计数、锁定计数用 **Redis Lua 脚本**保证原子性（见 §6.4）。
- 管理端写接口可选支持 `Idempotency-Key` 头（P2，存 Redis 24h）。

### 5.5 优雅启停

`lifespan` 中：启动时建连接池 → 探活 MySQL/Redis（失败则退出，让编排层重启）→ 加载签名密钥；
关闭时先置「未就绪」（`/health/ready` 返回 503，等 Nginx 摘流 5s）→ 关闭连接池。
Gunicorn 配 `--graceful-timeout 30`。

---

## 6. 认证设计（核心）

### 6.1 登录与令牌签发时序

```mermaid
sequenceDiagram
    autonumber
    participant C as 客户端
    participant A as 认证中心
    participant DB as MySQL
    participant R as Redis

    C->>A: POST /api/v1/auth/login {username, password}
    A->>R: 限流检查（IP / 账号）
    alt 超限
        A-->>C: 429 RATE_LIMITED
    end
    A->>DB: 查用户（含 password_hash）
    A->>A: Argon2id 校验（恒定时间）
    alt 失败
        A->>DB: failed_login_count +1，达阈值写 locked_until
        A->>DB: 写登录日志（成功=false，原因=密码错误）
        A-->>C: 401 BAD_CREDENTIALS（与"用户不存在"完全一致）
    else 成功
        A->>A: 生成 access JWT（RS256，15min）
        A->>A: 生成 refresh 随机串（32B），算 sha256
        A->>R: SET auth:rt:{hash} = {uid,family,...} EX 14d
        A->>R: SADD auth:uid:{uid} {hash}
        A->>DB: 更新 last_login_at / 清零失败次数
        A->>DB: 写登录日志（成功=true）
        A-->>C: 200 {access_token, refresh_token, expires_in, token_type}
    end
```

### 6.2 三条"失效"路径（必须分清，很多人做混）

| 场景 | 手段 | 影响范围 | 生效时间 |
| --- | --- | --- | --- |
| 登出（当前设备） | 当前 access 的 `jti` 进 Redis 黑名单；删当前 refresh | 仅这一个会话 | 立即（对走 introspect 的调用方）；≤ 15min（对本地验签的调用方） |
| 全端登出 / 改密码 / 禁用账号 | 删该用户**全部** refresh；`sys_user.token_version` +1 | 该用户所有会话 | 同上 |
| 单条刷新令牌泄露 | 复用检测 → 整条 token family 作废 | 该登录链 | 立即（下次刷新就失败） |

`ver` 校验：JWT 里带 `ver`，与 DB `token_version` 比较。业务方本地验签时看不到 DB，所以这里存在
「最长 access TTL」的延迟窗口——**这是刻意接受的权衡**（换取热路径零 RTT）；高敏感接口必须用 introspect 或查 `ver`。

### 6.3 令牌定义

**Access Token（JWT, RS256）**

| claim | 示例 | 说明 |
| --- | --- | --- |
| `iss` | `user-auth-center` | 签发者，验签方校验 |
| `aud` | `user-auth-center-clients` 或具体服务名 | 受众，防止 A 服务的令牌拿去打 B 服务 |
| `sub` | `u:1001` / `c:svc_order` | 主体；`u:` 用户，`c:` 服务客户端 |
| `prt` | `user` / `client` | principal type，比解析 sub 前缀更明确 |
| `jti` | `01J8X...`（ULID 或 uuid4） | 唯一 ID，黑名单与审计都靠它 |
| `iat` / `nbf` / `exp` | 时间戳 | `nbf = iat`，`exp = iat + ttl` |
| `typ` | `access` | 令牌类型，防止 refresh/access 混用 |
| `ver` | `3` | 用户令牌版本，用于全端失效 |
| `roles` | `["admin"]` | 角色 code 概要（便于业务方粗粒度判断，**权限明细不放**） |
| `scope` | `"user:read user:write"` | 空格分隔；客户端令牌用它对权限码做子集校验 |
| `uid` | `1001` | 用户主键（方便资源服务取 ID，避免解析 sub） |
| `cid` | `svc_order` | 仅客户端令牌有 |

**Refresh Token**：40 位 URL-safe 随机串（约 240 bit），**不透明**；库中/Redis 中只存 `sha256(token)`。

### 6.4 刷新令牌轮换（rotation + 复用检测）

数据结构：

```text
auth:rt:{sha256}        -> JSON {uid, cid, family_id, ua, ip, iat}   TTL 14d
auth:fam:{family_id}    -> SET of sha256                              TTL 14d（同族所有令牌）
auth:uid:{uid}          -> SET of sha256                              TTL 14d（该用户所有令牌，用于全端登出）
auth:rttomb:{sha256}    -> "1"（墓碑，标记"这个令牌已被轮换过"）          TTL 30d
```

Lua 脚本（原子完成"验证旧 + 注册新 + 写墓碑"）：

```lua
-- KEYS[1]=auth:rt:{old_hash}  KEYS[2]=auth:rttomb:{old_hash}
-- KEYS[3]=auth:rt:{new_hash}  KEYS[4]=auth:fam:{family}  KEYS[5]=auth:uid:{uid}
-- ARGV[1]=new_payload(JSON)  ARGV[2]=ttl
local raw = redis.call('GET', KEYS[1])
if not raw then
  if redis.call('EXISTS', KEYS[2]) == 1 then
    return 'REUSED'                       -- 旧令牌被重放：可能是攻击者，也可能是并发
  end
  return 'INVALID'
end
local old = cjson.decode(raw)
redis.call('DEL', KEYS[1])
redis.call('SET', KEYS[2], '1', 'EX', 2592000)   -- 墓碑 30 天
redis.call('SET', KEYS[3], ARGV[1], 'EX', ARGV[2])
redis.call('SREM', KEYS[4], ARGV[3])             -- ARGV[3]=old_hash
redis.call('SADD', KEYS[4], ARGV[4])             -- ARGV[4]=new_hash
redis.call('SADD', KEYS[5], ARGV[4])
return 'OK'
```

`REUSED` 的处理：读出墓碑对应的 `family_id` → 删除 `auth:fam:{family}` 中全部令牌 + 该用户的 refresh 集合 +
`token_version` +1 → 返回 `TOKEN_REUSED` 并写审计日志。
效果：攻击者偷到旧刷新令牌去用，受害者下次刷新就会失败——宁可打断会话也不让两条链同时存活。

> 并发问题：用户网络抖动导致两次 refresh 同时到达，第二次会命中墓碑判定为 REUSED 并打断会话。
> 缓解：客户端在收到 `TOKEN_REUSED` 后重新登录；服务端对 `REUSED` 增加"同一 UA+IP 且距上次轮换 < 5s"的宽限判定
> （P2 优化项，初版先严格）。

### 6.5 签名密钥管理

- 私钥/公钥文件放 `secrets/`（`.gitignore` 排除），或生产用环境变量 `JWT_PRIVATE_KEY` 注入；
- 文件名即 `kid`：`secrets/keys/k-2026-12.pem` + `secrets/keys/k-2026-12.pub.pem`；
- 轮换流程：新密钥落地 → 调 `POST /api/v1/admin/keys/reload`（超管）→ 配置 `active_kid` 指向新密钥 →
  旧密钥保留为 `previous_kid` 继续验签 → 等最大 access TTL × 2 后移除旧密钥；
- `GET /.well-known/jwks.json` 同时暴露 active + previous 的公钥，业务服务缓存 1 小时，轮换零停机。

---

## 7. 授权设计（RBAC）

### 7.1 模型

```mermaid
erDiagram
    sys_user ||--o{ sys_user_role : has
    sys_role ||--o{ sys_user_role : "granted to"
    sys_role ||--o{ sys_role_permission : has
    sys_permission ||--o{ sys_role_permission : "granted to"
```

- 用户权限集合 = ⋃(其角色的权限) ∪ 直授权限（本期无直授，表设计不预留，保持简单）。
- 超级管理员判定：`is_superuser = 1` 或角色 `super_admin`，直接放行所有权限码。
- 权限码格式 `资源:动作`：`user:read` `user:write` `role:assign` `client:manage` `audit:read`。

初始权限码清单（种子数据）：

| 资源 | 权限码 | 说明 |
| --- | --- | --- |
| user | `user:read` `user:write` `user:delete` | 用户查询/改/删 |
| role | `role:read` `role:write` `role:assign` | 角色管理、给用户分配角色 |
| permission | `permission:read` `permission:write` | 权限维护 |
| client | `client:read` `client:write` | 服务客户端管理 |
| audit | `audit:read` | 审计/登录日志查询 |
| system | `system:manage` | 密钥轮换、缓存清理等运维操作 |

内置角色：`super_admin`（`*`）、`admin`（除 `system:manage` 外全部）、`user`（仅自身接口，无需权限码）。

### 7.2 鉴权依赖（关键代码骨架）

```python
# app/api/deps.py
def require_permissions(*codes: str):
    """用法：Depends(require_permissions("user:read"))
    语义：调用者需要具备 codes 中【全部】权限；超管直接放行。
    """
    async def _checker(
        principal: Principal = Depends(get_current_principal),   # 解析并校验 access token
        cache: PermCache = Depends(get_perm_cache),
    ) -> Principal:
        if principal.is_superuser:
            return principal
        if principal.type == "client":
            # 服务令牌：用 scope 做子集校验（客户端没有角色的概念）
            if not set(codes).issubset(principal.scopes):
                raise BizError(ErrorCode.PERMISSION_DENIED)
            return principal
        granted = await cache.get_user_permissions(principal.user_id)  # Redis 缓存，TTL 300s
        if not set(codes).issubset(granted):
            raise BizError(ErrorCode.PERMISSION_DENIED)
        return principal
    return _checker
```

**缓存一致性（FR-3.7 的 5 秒要求怎么实现）**：

```text
读：key = auth:perm:{user_id}:{ver}     ver 从 auth:permver:{user_id} 读（无则 0）
写：管理员改角色/权限 → INCR auth:permver:{user_id}
      → 下一次读时 ver 变了 → 新 key 未命中 → 回源 DB → 写入新 key（TTL 300s 兜底）
      → 旧 key 靠 TTL 自然过期，无需遍历删除（"版本号 + 惰性失效"是缓存设计的经典手法）
```

同时被改的用户，其 access token 里的 `roles` 声明会短暂过期（≤ 15min）。因为**鉴权不依赖 token 里的 roles**，
只依赖 `sub` + Redis 权限集，所以权限变更实际是"立即生效"的。

### 7.3 越权防护要点

- 所有"写自己"的接口（改密码、改昵称）从 **token 取 user_id**，绝不接受请求 body 里的 `user_id`；
- 管理端接口全部走 `require_permissions`，一个都不例外（有测试用例覆盖"user 身份调用管理接口 → 403"）；
- 不允许非超管授予/回收 `super_admin` 角色；不允许删除或禁用自己（防自锁死）；
- 列表接口看不到越权数据：P2 的 `data_scope` 预留。

---

## 8. 服务间认证设计

### 8.1 三种方式并存（各有适用场景）

| 方式 | 机制 | 优点 | 缺点 | 用在哪 |
| --- | --- | --- | --- | --- |
| **A. JWKS 本地验签** | 业务服务拉 `/.well-known/jwks.json` 缓存公钥，本地验签 | 零 RTT、认证中心压力最小 | 感知不到分钟级内的吊销 | 90% 的普通业务接口 |
| **B. Introspect** | `POST /oauth/introspect` 带客户端凭证查询 | 实时、强一致 | 每次多一次 RTT + 认证中心压力 | 敏感操作、资金类、后台管理 |
| **C. Client Credentials** | 内部服务用自己的 `client_id/secret` 换服务令牌 | 有独立身份，可审计、可限权 | 需管理密钥 | 服务调用认证中心管理接口、服务间互调 |

### 8.2 Client Credentials 流程

```mermaid
sequenceDiagram
    participant S as 业务服务(带 client 凭证)
    participant A as 认证中心
    participant R as Redis
    participant DB as MySQL
    S->>A: POST /oauth/token (Basic base64(client_id:secret), grant_type=client_credentials, scope="user:read")
    A->>R: 限流 + 客户端缓存
    A->>DB: 查 sys_client（比对 sha256(secret)）
    A->>A: 校验 scope ⊆ client.scopes
    A->>A: 签发 RS256 JWT（sub=c:client_id, prt=client, scope, TTL 1h）
    A-->>S: {access_token, expires_in: 3600, scope}
```

注意：`client_credentials` **不签发 refresh token**（服务身份长期有效，凭凭证重新换即可），符合 RFC 6749。
`/oauth/token` 支持 `Content-Type: application/x-www-form-urlencoded`（RFC 标准）——这是很多自研实现踩的坑。

### 8.3 Introspect（RFC 7662）

请求：`POST /oauth/introspect`，Basic 认证 + `token=<access_token>`。
响应（有效）：

```json
{ "active": true, "sub": "u:1001", "prt": "user", "uid": 1001, "scope": "user:read",
  "roles": ["admin"], "client_id": "svc_order", "exp": 1764568000, "iat": 1764567100,
  "iss": "user-auth-center", "aud": "user-auth-center-clients", "jti": "01J8X..." }
```

无效/过期/黑名单/`ver` 不匹配 → **只返回** `{"active": false}`（不泄露原因，符合 RFC）。
实现上：先本地验签（省一次 Redis），再查 `auth:bl:jti:{jti}` 是否存在，再校验 `ver`。

---

## 9. 数据库设计

### 9.1 ER 图

```mermaid
erDiagram
    SYS_USER ||--o{ SYS_USER_ROLE : "user_id"
    SYS_ROLE ||--o{ SYS_USER_ROLE : "role_id"
    SYS_ROLE ||--o{ SYS_ROLE_PERMISSION : "role_id"
    SYS_PERMISSION ||--o{ SYS_ROLE_PERMISSION : "permission_id"
    SYS_USER ||--o{ SYS_LOGIN_LOG : "user_id"
    SYS_USER ||--o{ SYS_AUDIT_LOG : "user_id"
    SYS_CLIENT ||--o{ SYS_AUDIT_LOG : "client_id"
```

### 9.2 建表 DDL（Alembic 迁移的等价 SQL）

统一约定：InnoDB、`utf8mb4_0900_ai_ci`、`DATETIME(3)` **统一存 UTC**、主键 `BIGINT UNSIGNED AUTO_INCREMENT`、
业务字段全 `NOT NULL`（避免 NULL 三值逻辑坑），时间戳统一 `created_at/updated_at`。

```sql
-- 用户表
CREATE TABLE sys_user (
  id                 BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  username           VARCHAR(32)  NOT NULL COMMENT '登录名，4-32位',
  email              VARCHAR(128) NULL     COMMENT '邮箱，可空；NULL 不参与唯一冲突',
  phone              VARCHAR(20)  NULL     COMMENT '手机号，可空',
  password_hash      VARCHAR(255) NOT NULL COMMENT 'Argon2id 哈希',
  nickname           VARCHAR(64)  NOT NULL DEFAULT '',
  status             TINYINT      NOT NULL DEFAULT 1 COMMENT '1启用 0禁用',
  is_superuser       TINYINT      NOT NULL DEFAULT 0,
  token_version      INT          NOT NULL DEFAULT 0 COMMENT '令牌版本，+1 使全部 access 失效',
  failed_login_count SMALLINT     NOT NULL DEFAULT 0,
  locked_until       DATETIME(3)  NULL,
  pwd_changed_at     DATETIME(3)  NULL,
  last_login_at      DATETIME(3)  NULL,
  last_login_ip      VARCHAR(45)  NULL,
  created_at         DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at         DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  deleted_at         DATETIME(3)  NULL COMMENT '软删除；非 NULL 表示已删除',
  PRIMARY KEY (id),
  UNIQUE KEY uk_username (username),
  UNIQUE KEY uk_email (email),
  UNIQUE KEY uk_phone (phone),
  KEY idx_status_created (status, created_at),
  KEY idx_deleted (deleted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='用户';

-- 角色表
CREATE TABLE sys_role (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  code        VARCHAR(64)  NOT NULL COMMENT '角色标识，如 admin',
  name        VARCHAR(64)  NOT NULL,
  description VARCHAR(255) NOT NULL DEFAULT '',
  is_builtin  TINYINT      NOT NULL DEFAULT 0 COMMENT '1内置，不可删/不可改 code',
  sort        INT          NOT NULL DEFAULT 0,
  created_at  DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at  DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_code (code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='角色';

-- 权限表
CREATE TABLE sys_permission (
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  code       VARCHAR(64) NOT NULL COMMENT '权限码 resource:action',
  name       VARCHAR(64) NOT NULL,
  type       TINYINT     NOT NULL DEFAULT 1 COMMENT '1=API 2=菜单',
  resource   VARCHAR(64) NOT NULL,
  action     VARCHAR(64) NOT NULL,
  parent_id  BIGINT UNSIGNED NULL,
  sort       INT         NOT NULL DEFAULT 0,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_code (code),
  KEY idx_resource (resource)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='权限';

-- 用户-角色
CREATE TABLE sys_user_role (
  user_id    BIGINT UNSIGNED NOT NULL,
  role_id    BIGINT UNSIGNED NOT NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (user_id, role_id),
  KEY idx_role (role_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='用户角色关联';

-- 角色-权限
CREATE TABLE sys_role_permission (
  role_id       BIGINT UNSIGNED NOT NULL,
  permission_id BIGINT UNSIGNED NOT NULL,
  created_at    DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (role_id, permission_id),
  KEY idx_permission (permission_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='角色权限关联';

-- 服务客户端
CREATE TABLE sys_client (
  id                 BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  client_id          VARCHAR(64)  NOT NULL,
  client_secret_hash VARCHAR(255) NOT NULL COMMENT 'sha256(secret)，不存明文',
  name               VARCHAR(64)  NOT NULL,
  description        VARCHAR(255) NOT NULL DEFAULT '',
  scopes             VARCHAR(512) NOT NULL DEFAULT '' COMMENT '空格分隔的权限码白名单',
  status             TINYINT      NOT NULL DEFAULT 1,
  secret_rotated_at  DATETIME(3)  NULL,
  created_at         DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at         DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_client_id (client_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='服务客户端';

-- 登录日志
CREATE TABLE sys_login_log (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id     BIGINT UNSIGNED NULL COMMENT '用户不存在时为 NULL',
  username    VARCHAR(64)  NOT NULL COMMENT '尝试登录的账号（可能不存在）',
  ip          VARCHAR(45)  NOT NULL,
  user_agent  VARCHAR(512) NOT NULL DEFAULT '',
  success     TINYINT      NOT NULL,
  reason      VARCHAR(128) NOT NULL DEFAULT '' COMMENT '失败原因：BAD_PASSWORD/LOCKED/DISABLED',
  duration_ms INT          NOT NULL DEFAULT 0,
  request_id  VARCHAR(64)  NOT NULL DEFAULT '',
  created_at  DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  KEY idx_user_created (user_id, created_at),
  KEY idx_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='登录日志';

-- 审计日志（管理端写操作）
CREATE TABLE sys_audit_log (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  actor_type  VARCHAR(16)  NOT NULL COMMENT 'user/client',
  actor_id    VARCHAR(64)  NOT NULL,
  action      VARCHAR(64)  NOT NULL COMMENT 'user.update / role.assign',
  resource    VARCHAR(64)  NOT NULL,
  resource_id VARCHAR(64)  NOT NULL DEFAULT '',
  detail      JSON         NULL COMMENT '变更前后差异',
  ip          VARCHAR(45)  NOT NULL DEFAULT '',
  request_id  VARCHAR(64)  NOT NULL DEFAULT '',
  created_at  DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  KEY idx_created (created_at),
  KEY idx_actor (actor_type, actor_id),
  KEY idx_resource (resource, resource_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='审计日志';
```

### 9.3 索引设计说明（面试常问，务必理解）

- `uk_username` 唯一索引同时承担"注册查重"和"登录查询"，不需要额外索引。
- `uk_email` / `uk_phone` 可空：MySQL 唯一索引中 **多个 NULL 不冲突**，所以"邮箱可空但填了不能重复"天然成立。
- `sys_user_role` 主键 `(user_id, role_id)` 是最左前缀友好的设计：按 user 查角色走主键，按 role 查用户走 `idx_role`。
- `sys_login_log.idx_user_created` 支撑"查某用户最近登录记录"且避免排序；`idx_created` 支撑按时间清理归档。
- 唯一索引冲突 → 捕获 `IntegrityError` 转成 `USER_ALREADY_EXISTS`，**比"先查再插"更安全**（并发下先查再插一定会翻车）。
- **外键列不要重复建索引**：InnoDB 会为外键自动创建索引；模型里再写 `index=True` 就是冗余索引，
  既拖慢写入，又会导致迁移 `downgrade()` 时 MySQL 报 1553（Cannot drop index needed in a foreign key constraint）。
- 时间列统一 `DATETIME(3)`（毫秒）。注意 SQLAlchemy 里 `DateTime(3)` 的 `3` 是 **timezone 参数**，
  精度要用 MySQL 方言的 `DATETIME(fsp=3)`（实现见 `app/models/base.py` 的 `UtcDateTime`）。

### 9.4 迁移策略

- 所有表结构变更**只通过 Alembic 脚本**，禁止直接改库；禁止 `Base.metadata.create_all()`（除测试）。
- 每个迁移必须写可用的 `downgrade()`；上线顺序：先加字段（可空/带默认值）→ 发布代码 → 再回填 → 最后加约束。
- 命名规范：`alembic revision -m "add_token_version_to_user"`，文件版本号 `p0_001_init.py` 这类前缀方便和阶段对应。

### 9.5 版本兼容注意（本机 MySQL 9.x / Redis 8.x）

- 认证插件默认 `caching_sha2_password`：aiomysql 需 `cryptography`（已装）才能连；不建 `mysql_native_password` 用户。
- 不要用 `utf8mb3`、不要用已废弃的 `utf8` 别名；统一 `utf8mb4`。
- 生产请用 **MySQL 8.0/8.4 LTS**（云托管默认），本机 9.x 仅开发用；本项目用到的语法在 8.0 全都支持（这是刻意的）。
- Redis 8 的命令与 7 兼容；本项目只用 `GET/SET/EXPIRE/INCR/SADD/SREM/ZADD/EVAL` 这类最基础命令。

---

## 10. Redis Key 设计

| Key 模板 | 类型 | TTL | 内容 | 用途 |
| --- | --- | --- | --- | --- |
| `auth:rt:{sha256}` | string(JSON) | 14d/30d | `{uid, cid, family_id, ua, ip, iat}` | 刷新令牌主存 |
| `auth:fam:{family_id}` | set | 14d | 该族所有 `sha256` | 复用检测时整族作废 |
| `auth:uid:{uid}` | set | 14d | 该用户所有 `sha256` | 全端登出 |
| `auth:rttomb:{sha256}` | string | 30d | `1` | 轮换墓碑，识别重放 |
| `auth:bl:jti:{jti}` | string | 剩余 exp | `1` | access token 黑名单（登出/吊销） |
| `auth:perm:{uid}:{ver}` | string(JSON) | 300s | `["user:read", ...]` | 权限缓存 |
| `auth:permver:{uid}` | string(int) | 无（懒清理） | 版本号 | 权限缓存失效 |
| `cache:client:{client_id}` | string(JSON) | 300s | `{scopes, status, secret_hash}` | 客户端凭证校验加速 |
| `rate:login:ip:{ip}` | zset | 60s | 请求时间戳 | IP 滑动窗口限流 |
| `rate:login:user:{username}` | zset | 60s | 请求时间戳 | 账号滑动窗口限流 |
| `lock:user:{uid}` | string | 900s | `1` | 快速锁定标记（DB 也有 locked_until，Redis 用于快速拦截） |
| `idem:{scope}:{key}` | string | 24h | 响应快照 | 幂等（P2） |

**约定**：所有 key 必须带业务前缀；禁止无 TTL 的 key（除版本号这类可重建的计数器）；DB 分 index 隔离
（0=缓存/会话，1=限流，测试用 15 并在测试前后 `FLUSHDB`）。

---

## 11. 接口设计

### 11.1 通用规范

- 版本前缀 `/api/v1`；OAuth2 与 JWKS 走标准路径（不带版本，兼容第三方库）。
- 认证：`Authorization: Bearer <access_token>`。
- 分页：入参 `page`（默认 1）、`page_size`（默认 20，最大 100）；出参 `data: {items: [], meta: {page, page_size, total, total_pages}}`。
- 时间：ISO 8601 带时区（`2026-12-01T10:00:00Z`），数据库存 UTC。
- 所有写接口在 Swagger 中标注 `Idempotency-Key`（可选）与权限码。

### 11.2 接口清单

**A. 认证接口（公开，无需令牌）**

| 方法 | 路径 | 说明 | 阶段 |
| --- | --- | --- | --- |
| POST | `/api/v1/auth/register` | 注册（用户名+密码） | P1 |
| POST | `/api/v1/auth/login` | 登录，返回令牌对 | P2 |
| POST | `/api/v1/auth/refresh` | 用 refresh token 换新令牌对 | P2 |
| POST | `/api/v1/auth/logout` | 登出（幂等，令牌无效也返回成功） | P2 |
| POST | `/api/v1/auth/password/forgot` | 发送重置邮件（P2 邮件能力） | P5 |
| POST | `/api/v1/auth/password/reset` | 用一次性 code 重置密码 | P5 |

**B. 当前用户接口（需登录）**

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/v1/auth/me` | 登录即可 | 用户信息 + 角色 + 权限码 |
| PATCH | `/api/v1/auth/me` | 登录即可 | 改昵称/邮箱/手机号 |
| PUT | `/api/v1/auth/me/password` | 登录即可 | 改密码（需旧密码，其他会话失效） |
| POST | `/api/v1/auth/logout-all` | 登录即可 | 全端登出 |
| GET | `/api/v1/auth/sessions` | 登录即可 | 当前活跃会话列表（P2） |

**C. 管理接口（需权限码）**

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/v1/admin/users` | `user:read` | 用户列表（分页 / 关键字 / 状态）。**P1 暂用 `X-Admin-Token` 共享令牌，P3 换成 Bearer + 权限码** |
| POST | `/api/v1/admin/users` | `user:write` | 管理员创建用户 |
| GET | `/api/v1/admin/users/{id}` | `user:read` | 用户详情（含角色） |
| PATCH | `/api/v1/admin/users/{id}` | `user:write` | 改资料/状态 |
| DELETE | `/api/v1/admin/users/{id}` | `user:delete` | 软删除 |
| PUT | `/api/v1/admin/users/{id}/roles` | `role:assign` | 全量覆盖用户角色 |
| POST | `/api/v1/admin/users/{id}/unlock` | `user:write` | 解锁账号 |
| GET/POST | `/api/v1/admin/roles` | `role:read` / `role:write` | 角色列表/创建 |
| PATCH/DELETE | `/api/v1/admin/roles/{id}` | `role:write` | 改/删（内置角色拒绝） |
| PUT | `/api/v1/admin/roles/{id}/permissions` | `role:write` | 全量覆盖角色权限 |
| GET/POST | `/api/v1/admin/permissions` | `permission:read` / `permission:write` | 权限维护（P2 开放写） |
| GET/POST | `/api/v1/admin/clients` | `client:read` / `client:write` | 客户端管理（创建时明文 secret 只返回一次） |
| POST | `/api/v1/admin/clients/{id}/secret` | `client:write` | 重置 secret |
| GET | `/api/v1/admin/audit-logs` | `audit:read` | 审计日志查询 |
| GET | `/api/v1/admin/login-logs` | `audit:read` | 登录日志查询 |
| POST | `/api/v1/admin/keys/reload` | `system:manage` | 重载签名密钥 |

**D. OAuth2 / 标准接口**

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/oauth/token` | `grant_type=client_credentials`（form-urlencoded + Basic 认证） |
| POST | `/oauth/introspect` | RFC 7662 令牌自省 |
| GET | `/.well-known/jwks.json` | 公钥集合（含 active + previous kid） |

**E. 运维接口**（面向负载均衡/监控，**不套统一信封**，只看 HTTP 状态码）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | 存活探测（不查依赖，永远快） |
| GET | `/health/ready` | 就绪探测（MySQL + Redis 探活） |
| GET | `/metrics` | Prometheus 指标 |
| GET | `/api/v1/meta/version` | 版本 / commit / 构建时间 |
| GET | `/docs` `GET /redoc` `GET /openapi.json` | 交互式文档（生产可关） |

### 11.3 关键请求/响应示例

```jsonc
// POST /api/v1/auth/login
// 请求
{ "username": "alice", "password": "S3cret!pass", "remember_me": false }
// 响应 200
{ "code": "OK", "message": "success", "request_id": "01J8X...",
  "data": {
    "access_token": "eyJhbGciOiJSUzI1NiIsImtpZCI6Ims...",
    "refresh_token": "5Qk3...40chars",
    "token_type": "Bearer",
    "expires_in": 900,
    "user": { "id": 1001, "username": "alice", "nickname": "", "roles": ["admin"] }
  } }

// POST /api/v1/auth/refresh
{ "refresh_token": "5Qk3..." }
// 200：返回新的 token 对（refresh 一定变化）
// 401：{"code": "TOKEN_REUSED", "message": "令牌已失效，请重新登录"}

// GET /api/v1/auth/me → data
{ "id": 1001, "username": "alice", "nickname": "", "email": null,
  "status": 1, "roles": ["admin"], "permissions": ["user:read", "role:assign"] }
```

---

## 12. 测试策略

### 12.1 测试金字塔

| 层级 | 范围 | 依赖 | 速度 | 目标量 |
| --- | --- | --- | --- | --- |
| 单元 | `core/security.py`、令牌逻辑、权限集合运算、脱敏、工具函数 | 全 mock（fakeredis、假时钟） | < 1s/个 | ~60 个 |
| 集成 | 每个 API 的正常 + 异常分支（走真实 ASGI app + 真实 MySQL + 真实 Redis） | docker/本机服务 | < 100ms/个 | ~120 个 |
| E2E | 完整旅程：注册→登录→访问受保护接口→刷新→登出→再访问失败 | 同上 | 慢 | ~10 个 |

### 12.2 测试基础设施

```python
# tests/conftest.py 关键 fixture 设计（节选思路）
@pytest.fixture(scope="session")
def event_loop_policy(): ...                       # pytest-asyncio 配置

@pytest.fixture
async def db_session(engine):                      # 每个用例一个外层事务，结束回滚
    async with engine.connect() as conn:
        trans = await conn.begin()
        session = AsyncSession(bind=conn, expire_on_commit=False)
        yield session
        await session.close()
        await trans.rollback()                     # 保证用例之间零污染

@pytest.fixture
async def redis_client():                          # 用 db=15，用例前后 FLUSHDB
    ...

@pytest.fixture
async def client(app):                             # httpx + ASGITransport，不占端口
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c

@pytest.fixture
def freezer(): ...                                 # 时间旅行：改密码过期/令牌过期用例必需
```

- 集成测试库：`auth_center_test`，由 `alembic upgrade head` 建表一次，用例内回滚。
- 覆盖率门槛写入 `pyproject.toml`：`--cov-fail-under=80`，核心包单独设 90。
- **测试即文档**：每个阶段测试文档里的用例编号（如 `T-P2-07`）与代码里的测试函数名一一对应（`test_p2_07_refresh_reuse_revokes_family`）。

### 12.3 必须覆盖的"坑用例"清单（每个阶段都要从这张表取）

1. 令牌过期（把时钟拨到 exp 之后）
2. 令牌被篡改（改 payload 里的 `uid`，签名必须失败）
3. `alg=none` 攻击、`kid` 不在白名单
4. 已登出的 access token 调 introspect → `active=false`
5. 普通用户调管理接口 → 403；跨用户改资料 → 403/404
6. refresh 重放 → 整族失效
7. 并发 refresh × 10 → 只有 1 个成功
8. 用户被禁用后，旧 refresh 立即失效
9. 唯一键冲突并发注册 → 409 而非 500
10. 限流边界（第 60 次通过、第 61 次 429）

---

## 13. 安全设计（威胁 → 对策）

| # | 威胁 | 攻击手法 | 对策 | 验证方式 |
| --- | --- | --- | --- | --- |
| 1 | 暴力破解 / 撞库 | 脚本大量尝试密码 | 账号/ IP 双维度 Redis 限流 + 5 次锁定 15 分钟 + 登录失败日志告警 | 压测脚本 + T-P5 用例 |
| 2 | 用户枚举 | 根据错误提示判断账号是否存在 | 用户名不存在与密码错误返回同一错误码/文案/耗时（假哈希校验打平耗时） | 单元测试断言错误码相同 |
| 3 | 令牌伪造 | 改 payload、`alg=none`、换算法 | 固定 `algorithms=["RS256"]`、校验 `iss/aud/typ/nbf/exp`、`kid` 白名单 | T-P2 篡改用例 |
| 4 | 令牌泄露长期可用 | 偷到 token 长期使用 | access 15min + refresh 轮换 + 复用检测 + 可主动吊销 | T-P2 refresh reuse |
| 5 | 越权访问 | 改 URL 里的 id 访问别人数据 | 身份一律取自 token；管理接口全部挂权限依赖 | T-P3 越权用例 |
| 6 | SQL 注入 | 参数里拼 SQL | 全程 ORM 参数化；禁止 `text()` 拼接用户输入；CI 静态扫描 + review 清单 | 恶意输入用例 |
| 7 | 密钥泄露 | 私钥进 git / 打到镜像层 | `secrets/` 入 `.gitignore`；镜像 `COPY` 白名单；生产挂载只读卷；可轮换 | 检查 git 历史与镜像 |
| 8 | 时序攻击 | 测响应时间差猜 secret | 密码/secret 用恒定时间比较（`secrets.compare_digest` / argon2 verify） | code review |
| 9 | 重放攻击 | 重发登录/刷新请求 | refresh 一次性（墓碑）；`jti` + `nbf`；写接口幂等键 | T-P2 重放用例 |
| 10 | 敏感信息泄露 | 日志/响应带手机号令牌 | 统一脱敏函数；响应 DTO 白名单字段（`password_hash` 根本不在 schema 里） | 快照测试 |
| 11 | CSRF | 浏览器自动带 cookie | 本服务只用 Bearer 头，不用 cookie 存令牌（天然免疫） | 设计约束 |
| 12 | 依赖漏洞 | 第三方库 CVE | CI 跑 `pip-audit`；依赖锁定 `uv.lock` | CI 报告 |
| 13 | 配置错误上线 | 生产开了 debug / 弱密钥 | 启动时校验：`app_env=prod` 时禁止 `debug`、密钥长度 ≥ 2048、CORS 禁 `*` | 启动自检用例 |
| 14 | 单点故障 | 认证中心挂了全站登录瘫痪 | 健康检查 + 优雅停机 + 快速重启；业务侧 JWKS 缓存允许认证中心短时不可用 | P7 演练 |

---

## 14. 性能与容量

| 指标 | 估算 | 说明 |
| --- | --- | --- |
| 用户规模 | 1 万~10 万 | 单表足够；超过 100 万再考虑分表 |
| 登录 QPS | 峰值 50 | 登录是重操作（Argon2 约 50–100ms），不是瓶颈来源 |
| 验签/授权 QPS | 峰值 500–1000 | 走 JWKS 本地验签，认证中心不承担 |
| introspect QPS | 峰值 200 | Redis GET + 一次验签，P99 < 20ms |
| MySQL 连接 | worker 数 × pool_size（4×10=40）+ 余量 | 远低于 `max_connections=151` |
| Redis 内存 | 10 万会话 × 约 200B ≈ 20MB + 权限缓存 | 1GB 实例绰绰有余 |

优化顺序（按收益）：**减少 DB 往返（批量查角色权限）→ 权限缓存命中率 → 连接池/预编译 → 序列化**。
不要提前上多级缓存、不要提前拆服务。

---

## 15. 可观测性与运维

- **日志**：stdout（容器采集）+ 文件轮转（`logs/app.log` 100MB × 10）；JSON 字段固定。
- **指标**：`http_requests_total{method,path,status}`、`http_request_duration_seconds`（histogram）、
  `auth_login_total{result}`、`cache_hit_ratio`、`db_pool_in_use`、`redis_errors_total`。
- **告警阈值（P7）**：5xx 比例 > 1% 持续 5min；登录失败率 > 30%；P99 > 500ms 持续 10min；就绪检查失败 > 1min。
- **备份恢复演练**：每月一次从备份恢复到临时库并能启动服务（不演练的备份等于没有备份）。

---

## 16. 部署架构

| 交付物 | 内容 |
| --- | --- |
| `deploy/Dockerfile` | 多阶段：`uv` 装依赖 → 运行镜像（非 root 用户、只 `COPY` 需要的文件、`HEALTHCHECK`） |
| `deploy/docker-compose.yml` | nginx + api + mysql + redis + prometheus；卷挂载 `secrets/`、数据目录；`restart: always` |
| `deploy/nginx.conf` | TLS、gzip、`client_max_body_size`、`X-Request-Id` 透传、`/health` 直连、`limit_req` 兜底 |
| 进程模型 | `gunicorn -k uvicorn.workers.UvicornWorker -w ${WEB_CONCURRENCY:-4} --graceful-timeout 30` |
| 发布流程 | 打 tag → CI 构建镜像 → 推送 registry → 服务器 `docker compose pull && up -d --no-deps api` → 健康检查通过 → 保留上一个镜像 tag 以便回滚 |
| 回滚 | `docker compose up -d --no-deps api` 指定上一版本 tag；数据库变更遵循"先兼容后收紧"，避免不可回滚迁移 |

> 详细步骤、配置项清单、常见故障处理见 P7 的《部署流程文档》。

---

## 17. 阶段映射

设计要素 → 阶段，便于按阶段实施时不漏不重：

| 设计要素 | 阶段 |
| --- | --- |
| 目录结构、配置、日志、统一响应/异常、健康检查、CI 骨架 | P0 |
| 表结构 + Alembic + 种子数据 + 注册/用户查询 | P1 |
| 密码哈希、JWT 签发、登录/刷新/登出/me、黑名单 | P2 |
| RBAC 管理接口、权限依赖、权限缓存、越权防护 | P3 |
| 客户端管理、client_credentials、introspect、JWKS、密钥轮换 | P4 |
| 限流、锁定、审计日志、脱敏、安全自查 | P5 |
| 覆盖率、压测、性能优化、清理任务、可观测性完善 | P6 |
| 镜像、compose、Nginx、发布/回滚演练、备份恢复 | P7 |

---

## 18. 演进路线（本期不做但已预留）

| 演进项 | 预留点 | 触发条件 |
| --- | --- | --- |
| 多租户 | 所有业务表可加 `tenant_id`，权限码可加租户前缀；登录入参加 `tenant` | 需要一套系统服务多个客户 |
| OAuth2 授权码 + PKCE | `/oauth/authorize` 新增，`sys_client` 已支持 redirect_uri 扩展位 | 要接第三方应用授权 |
| 第三方登录 | 新增 `sys_user_identity(provider, openid)` 表，用户表不动 | 要接微信/GitHub |
| MFA | 用户表加 `mfa_secret`，登录流程加第二步校验 | 客户合规要求 |
| 消息队列 | 审计日志改为发事件，`audit_service` 是唯一改点 | 审计写入成为瓶颈 |
| 分库分表 | 用户表按 `id % N` 拆分，repo 层统一路由 | 单表 > 1000 万行 |

---

## 19. 架构决策记录（ADR）

| 编号 | 决策 | 备选 | 理由 | 阶段 |
| --- | --- | --- | --- | --- |
| ADR-1 | Python 3.12 + uv | 3.14 直装 / poetry | wheel 兼容性 + 依赖速度 | P0 |
| ADR-2 | FastAPI 单体 + 分层 | Django / Flask | 教学价值 + async + 依赖注入 | P0 |
| ADR-3 | async SQLAlchemy + aiomysql | 同步 + PyMySQL | 纯 Python 驱动无编译风险，async 契合 IO 密集 | P1 |
| ADR-4 | 统一响应信封 | 裸 JSON / RFC7807 | 前端一致性好，错误码可控 | P0 |
| ADR-5 | JWT RS256 + JWKS | HS256 共享密钥 | 密钥泄露影响面最小 | P2 |
| ADR-6 | refresh 用不透明串 + Redis | JWT refresh | 可撤销、可轮换、易检测重放 | P2 |
| ADR-7 | 权限缓存用版本号 + 惰性失效 | 主动遍历删 key | 无遍历成本，天然最终一致 | P3 |
| ADR-8 | 用户名永久占用直到物理清理 | 删除时改名释放 | 避免"删号后抢注"钓鱼，逻辑最简单 | P1 |
| ADR-9 | 软删除（`deleted_at`） | 物理删除 | 数据可追溯、支持恢复 | P1 |
| ADR-10 | 服务令牌 scope 用空格分隔字符串 | 独立表 | 与 OAuth2 标准一致，实现成本低 | P4 |

---

## 20. 变更记录

| 版本 | 日期 | 变更 | 作者 |
| --- | --- | --- | --- |
| v1.0 | 2026-12-01 | 初版：技术选型、分层、认证/授权/服务间认证、DB 与 Redis 设计、接口清单、测试与安全策略、部署与 ADR | lead |
