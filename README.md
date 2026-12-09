# 用户权限中心服务（user-auth-center-server）

> 一个独立部署的 **认证与授权中心**：给其他业务服务提供「用户登录、令牌签发、权限判定、令牌校验」能力。
> 同时它也是一个**学习型项目** —— 目标是从 Python 初学者走到「具备两年经验前端 + Node 基础」的中级后端水平。

状态：🟢 **P1（数据模型与用户管理）已完成，44 个测试全绿，等待验收**（详见 [进度文档](./docs/04-progress.md)）

## 分支说明

| 分支 | 内容 |
| --- | --- |
| `master` | 仅项目说明（本 README），保持干净，作为仓库门面 |
| `develop` | 全部代码、测试、设计文档（`docs/design.md`）与部署文档（`docs/deploy.md`） |

> 开发与发布都在 `develop` 上进行；`master` 只随重要文档更新。

---

仓库：<https://github.com/Zjy02/user-auth-center-server>（本机 `github.com:443` 被网络阻断，
推送走 SSH：`git@github.com:Zjy02/user-auth-center-server.git`）

---

## 1. 这个项目解决什么问题

| 问题 | 传统做法（烂） | 本项目做法 |
| --- | --- | --- |
| 每个服务都要写登录 | 用户表复制 N 份，改密码要改 N 个服务 | 认证中心统一维护，业务服务只验令牌 |
| 服务之间互相调用身份不明 | 内网裸奔、共享一个密钥 | 非对称 JWT + JWKS 公钥分发 + client 凭证 |
| 权限写死在代码里 | `if user.role == 'admin'` 满地都是 | RBAC + 权限码 + 依赖注入鉴权 |
| 想吊销某人的登录态 | 做不到，只能等过期 | jti 黑名单 + token_version + 刷新令牌轮换 |

---

## 2. 技术栈（一句话版）

**FastAPI + Python 3.12 + uv + SQLAlchemy 2.0(async) + aiomysql + MySQL + Redis + Pydantic v2 + PyJWT(RS256) + Argon2id + pytest + ruff/mypy + Docker/Nginx**

选型理由与备选对比见 [设计文档 §2](./docs/design.md#2-技术选型)。

---

## 3. 文档导航（**先读文档，再写代码**）

| 文档 | 作用 | 什么时候读 |
| --- | --- | --- |
| [需求文档](./docs/01-requirements.md) | 做什么、做到什么程度（功能清单 + 非功能指标） | 每次开工前回顾相关条目 |
| [设计文档](./docs/design.md) | 怎么做（架构、令牌方案、数据库、接口、安全） | 理解原理、写代码前查契约 |
| [阶段规划](./docs/03-roadmap.md) | 分几步做、每步验收标准 | 决定"现在该干什么" |
| [进度文档](./docs/04-progress.md) | 现在做到哪了 | **每次会话第一件事** |
| [P0 验收文档](./docs/phases/P0-testing.md) | 骨架阶段：实现了什么、怎么验证 | 回顾时 |
| [P1 验收文档](./docs/phases/P1-testing.md) | 数据模型与用户管理：8 张表、注册、用户管理 | **验收当前阶段** |
| `docs/phases/Px-implementation.md` | 后续阶段的同类文档 | 进入阶段 Px 时 |
| [部署流程文档](./docs/deploy.md) | 上生产、改配置、回滚 | P7 及之后运维 |

---

## 4. 目录结构（目标终态）

```text
app/          # 应用代码：api → services → repositories → models（单向依赖）
tests/        # unit / integration / e2e，与阶段编号一一对应
alembic/      # 数据库迁移脚本（唯一改表手段）
scripts/      # seed.py / keygen.py / cleanup.py
deploy/       # Dockerfile / docker-compose.yml / nginx.conf
docs/         # 全部文档（本项目的"规格来源"）
secrets/      # 私钥（不入 git）
```

详细说明见 [设计文档 §4.1](./docs/design.md#41-目录结构目标终态)。

---

## 5. 快速开始

> ⚠️ **所有命令都必须在项目根目录执行**（即包含 `pyproject.toml` 的目录）。
> `app` 是普通 Python 包，Python 从**当前工作目录**开始搜索模块；
> 在 `docs/`、`app/` 等子目录里执行会报 `ModuleNotFoundError: No module named 'app'`。

```bash
# 1. 安装 uv（一次性）
brew install uv

# 2. 固定 Python 版本并安装依赖
uv python install 3.12 && uv sync

# 3. 配置环境变量
cp deploy/.env.example .env      # 填数据库密码等

# 4. 初始化本地数据库（MySQL 已通过 Homebrew 运行）
mysql -u root -p < scripts/init_db.sql

# 5. 建表与种子数据（幂等，可重复执行）
uv run alembic upgrade head
uv run python scripts/seed.py        # 权限 13 个、角色 3 个、超管 admin/Admin_12345678

# 6. 生成签名密钥（一次性）
uv run python scripts/keygen.py

# 7. 启动
uv run uvicorn app.main:app --reload
# → http://127.0.0.1:8000/docs

# 8. 测试与检查
uv run pytest -q
uv run ruff check . && uv run ruff format --check . && uv run mypy app
```

> ⚠️ 本机当前 Python 为 3.14.5、未安装 uv 与 Docker。**不要**直接 `pip install` 依赖，务必走 uv + 3.12，
> 否则 C 扩展（`argon2-cffi`、`cryptography`、`aiomysql` 依赖）可能编译失败。

---

## 6. AI 协作规范（**给接手本项目的 AI：这部分是硬约束**）

### 6.1 会话开场必做（按顺序，不许跳）

1. 读 `docs/04-progress.md` → 确认当前阶段与"是否已获准进入下一阶段"。
2. 读 `docs/03-roadmap.md` 中当前阶段的任务清单与**放行硬门槛**。
3. 先跑 `uv run pytest -q`，确认基线是绿的，再改代码。
4. 实现完成 → 跑全量测试 + ruff + mypy → 写 `docs/phases/Px-testing.md`（验收文档）
   → 更新进度文档 → **停下来等需求方验收，不要自行进入下一阶段**（需求 §0 C-2）。

### 6.2 硬约束（违反即视为交付失败）

| # | 约束 | 说明 |
| --- | --- | --- |
| R0 | **按阶段交付，不越阶** | 一次只推进一个阶段；当前阶段未获需求方验收确认前，不得开始下一阶段。这条优先级最高 |
| R1 | **文档与代码同源更新** | 改代码必须同步改设计文档与阶段验收文档；改需求必须先升版 `01-requirements.md` 再改代码 |
| R2 | **不跳阶段** | 不允许在 P_n 未通过测试的情况下开始 P_{n+1}；不允许"顺手把后面的功能写了" |
| R3 | **历史测试必须常绿** | 新阶段不允许修改/删除旧测试；旧测试失败一定是新代码的回归 |
| R4 | **不擅自更换技术栈** | 新增依赖需先在 `design.md` §2 加一行（含理由），并同步 `uv.lock`；替换已选型技术需记 ADR |
| R5 | **改表只能走 Alembic** | 禁止手写 `ALTER TABLE` 直接执行；禁止用 `create_all()` 建生产表；每个迁移必须有 `downgrade()` |
| R6 | **分层依赖不可逆** | `api → services → repositories → models`；`repositories` 不许抛业务异常，`api` 不许写 SQL |
| R7 | **安全默认值不可降级** | 不允许把 access token TTL 调到 1 小时以上；不允许把令牌存 cookie；不允许日志打印明文密码/令牌；不允许 `CORS allow_origins=["*"]` 且带凭证 |
| R8 | **错误码只增不改** | `ErrorCode` 已有枚举值不允许重命名或复用；新增要写进设计文档 §5.2 |
| R9 | **不引入隐藏状态** | 禁止全局可变单例存业务数据；Redis key 必须带前缀且有 TTL（版本号计数器除外），新 key 要登记到设计文档 §10 |
| R10 | **进度文档必须更新** | 每阶段结束更新 `04-progress.md`（状态/日期/工时/遗留问题），否则阶段不算完成 |
| R11 | **注释写"为什么"** | 中文注释；安全判断、Lua 脚本、复杂 SQL、非直觉取舍必须解释；不许写"给变量赋值"式废话注释 |
| R12 | **测试与文档编号对齐** | 测试函数名 `test_px_nn_xxx`，与 `Px-testing.md` 的用例编号 `T-Px-nn` 一一对应 |
| R13 | **一次一个可运行增量** | 每次改动后项目都能启动、能过测试；禁止"先全拆了再重装" |
| R14 | **范围外的东西只记录不实现** | 需求文档 §6 列的范围外功能（前端、第三方登录、多租户…）一律只写进 §11 待确认，不写代码 |

### 6.3 每次交付前的自检（Checklist）

```text
[ ] uv run pytest -q                     全绿，无 skip 掩盖失败
[ ] uv run ruff check .                  无错误
[ ] uv run ruff format --check .         无差异
[ ] uv run mypy app                      无错误
[ ] 手动验证：api 能起，Swagger 能打开，本次新增接口能调通
[ ] 安全自查：本次改动是否新增了未鉴权接口？是否打印了敏感信息？
[ ] 文档同步：设计文档 / 阶段验收文档 / 进度文档 是否都更新了？
[ ] git 提交信息符合 <type>(<scope>): <subject> 规范
```

### 6.4 输出风格要求（对 AI）

- **解释"为什么"**：不只给能跑的代码，要说明这个写法解决了什么问题、换种写法会出什么 bug。
- **类比迁移**：涉及 Python 特性时，可用 Node.js/JS 经验做类比（例如 `async def` ≈ `async function`、`Pydantic ≈ zod`、`Depends ≈ Express 中间件`、`Alembic ≈ Prisma/Knex migration`）。
- **代码必须完整可运行**：不许用 `...` 省略关键实现；不许假设读者会补全 import。
- **代码必须写详细注释**：每个模块头部说明职责与坑；关键分支解释"为什么这样写"（需求 §0 C-4）。
- **交付前必须自证**：`pytest` 全绿 + `ruff` + `mypy` 干净，未验证的代码不许算完成。
- **踩坑前置**：在代码后面列 2–5 条"这里最容易错的地方"。
- **不奉承、不空谈**：直接说问题；不确定就说不确定，不要编 API。
- **不写超长文件**：单文件 ≤ 400 行，函数 ≤ 50 行；超出就拆。

### 6.5 什么时候必须停下来问人

- 要改需求（`01-requirements.md` 的任何功能条目）。
- 要在 §6 范围外新增功能。
- 要引入设计文档里没有的第三方依赖或中间件。
- 要执行破坏性操作（删表、删列、清库、改线上配置）。
- 测试连续两次修不好，且原因不明。

---

## 7. 协作工作流（我们怎么配合）

```text
AI 实现当前阶段 → 跑全量测试 + lint + mypy → 写阶段验收文档
   → 你按验收文档查看功能（curl / Swagger）→ 你决定"继续"或"调整"
   → AI 更新进度文档 + 提交 → 进入下一阶段
```

**你只需要做两件事**：① 看验收文档里列出的命令与预期，实际跑一遍；② 明确回复"继续"或"改这里"。
**AI 不做的事**：跳阶段、把测试改成通过、未验证就宣布完成。

---

## 8. 常见问题

**Q：为什么不直接用 Django？**
A：本项目核心价值在"接口设计 + 令牌 + 权限"，Django 的 ORM/Admin 会把这些盖住；且 Django 是同步为主的框架，学不到 async IO 的收益。

**Q：为什么不装 Docker 开发？**
A：本机已有 MySQL/Redis，直接连更快、更贴近真实排错；容器化留给 P7 部署阶段，那时学的才是"部署"，不是"开发"。

**Q：为什么不用 Python 3.14？**
A：`asyncmy`/`argon2-cffi` 等 C 扩展在 3.14 上未必有预编译 wheel，编译失败对初学者是灾难。3.12 生态最稳，也是大量生产环境在用的版本。

**Q：在子目录里执行 `uv run uvicorn app.main:app` 报 `No module named 'app'`？**
A：回到项目根目录再执行。Python 把**当前工作目录**作为模块搜索起点（`sys.path[0] = ''`），
`docs/phases` 里当然找不到 `app/`。用 `cd` 回到根目录，或直接 `make run`。

**Q：`uv` 和 `pip` 有什么区别？**
A：`uv` 是单个二进制，同时管虚拟环境、Python 版本、依赖解析与锁定（`uv.lock`），速度比 pip 快一个数量级；命令几乎一一对应（`uv sync` ≈ `pip install -r requirements.txt`，`uv run x` ≈ `激活 venv 后执行 x`）。

---

## 9. 许可

仅用于学习与内部实践。
