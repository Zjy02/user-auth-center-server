"""用户认证中心（user-auth-center-server）。

包结构（依赖方向单向：api → services → repositories → models，P1 起逐步补齐）：

    app/
      api/         HTTP 接口层：只负责收参数、调 service、包响应
      core/        与业务无关的基础设施：配置、日志、异常、响应、中间件
      infra/       外部依赖客户端：MySQL 连接池、Redis 连接池
      models/      SQLAlchemy ORM（P1 加入）
      schemas/     Pydantic 请求/响应模型（P1 加入）
      services/    业务编排与事务边界（P1 加入）
      repositories/数据访问（P1 加入）
"""
