"""日志配置：loguru 单例 + 把标准库 logging 也接到 loguru。

为什么要"接管"标准库 logging？
    uvicorn、SQLAlchemy、aiomysql 内部用的是标准库 `logging`。如果只配 loguru，
    这些库的日志会走默认 handler 输出成另一种格式（甚至被丢弃），一个请求的日志就
    分裂成两种风格、两处输出，排障极其痛苦。InterceptHandler 把它们的 record 转发给
    loguru，实现"一个出口、一种格式"。

三个 sink（输出去向）：
    1. stderr —— 容器环境由 docker/系统收集；非生产用彩色文本，生产用 JSON
    2. 文件   —— 便于本地排查（logs/app.log，100MB 滚动，保留 10 个）
    3. 测试环境不落盘 —— 否则跑一次测试在仓库里留一堆垃圾文件

日志里必须能回答："这个请求发生了什么、耗时多久、谁调的、对应哪个 trace_id"。
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from types import FrameType

from loguru import logger

from app.core.config import Settings

# stderr 的人读格式：时间 | 级别 | request_id | 消息
# {extra[request_id]} 依赖 setup_logging 里 logger.configure(extra={...}) 设的默认值，
# 否则 record 里没有这个 key，格式化时会抛 KeyError。
_CONSOLE_FORMAT = (
    "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
    "<level>{level: <8}</level> | "
    "<cyan>{extra[request_id]}</cyan> | "
    "<level>{message}</level>"
)


class InterceptHandler(logging.Handler):
    """把标准库 logging 的 record 转发给 loguru。"""

    def emit(self, record: logging.LogRecord) -> None:  # noqa: D102 - 继承自 Handler
        # 级别名 → loguru 级别（loguru 自己知道的信息更全，取不到就用原始数字）
        try:
            level: str | int = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno

        # 找到真正调用 logger 的那一帧，这样日志里的 "文件:行号" 才不会全指向本文件
        frame: FrameType | None = logging.currentframe()
        depth = 2
        while frame is not None and frame.f_code.co_filename == logging.__file__:
            frame = frame.f_back
            depth += 1

        logger.opt(depth=depth, exception=record.exc_info).log(level, record.getMessage())


def setup_logging(settings: Settings) -> None:
    """初始化日志。幂等：重复调用会先移除旧 sink（测试里每个用例重建 app 时会用到）。"""
    logger.remove()

    # 默认 extra：所有日志都带上 request_id，不在请求上下文里时是 "-"
    logger.configure(extra={"request_id": "-"})

    is_prod = settings.is_prod
    logger.add(
        sys.stderr,
        level=settings.log_level,
        format=_CONSOLE_FORMAT,
        # serialize=True 输出 JSON（每行一个对象），方便 ELK/Loki 采集；生产开启
        serialize=settings.use_json_log,
        # 生产关掉 backtrace/diagnose：它们会打印局部变量，可能把密码、令牌带进日志
        backtrace=not is_prod,
        diagnose=not is_prod,
        enqueue=False,  # 单进程协程模型下不需要额外线程队列，保持日志顺序
    )

    # 测试环境不写文件，避免污染工作区
    if not settings.is_test:
        log_path = Path(settings.log_dir)
        log_path.mkdir(parents=True, exist_ok=True)
        logger.add(
            log_path / "app.log",
            level=settings.log_level,
            rotation="100 MB",
            retention=10,
            encoding="utf-8",
            serialize=True,  # 文件里永远是 JSON，便于 grep/jq 分析
            backtrace=not is_prod,
            diagnose=not is_prod,
        )

    # 接管标准库 logging（uvicorn / sqlalchemy / aiomysql 等）
    logging.basicConfig(handlers=[InterceptHandler()], level=0, force=True)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "sqlalchemy.engine", "aiomysql"):
        std_logger = logging.getLogger(name)
        std_logger.handlers = [InterceptHandler()]
        std_logger.propagate = False

    logger.debug(
        "日志已初始化 | env={} json={} level={}",
        settings.app_env,
        settings.use_json_log,
        settings.log_level,
    )
