"""ORM 模型包。

**必须在 `__init__.py` 里导入全部模型**：
SQLAlchemy 的 `Base.metadata` 只包含"被 import 过"的表；Alembic 生成迁移时靠它比对差异，
漏 import 就会导致"模型改了但迁移没生成"这种诡异问题。
"""

from app.models.base import Base, SoftDeleteMixin, TimestampMixin, utc_now
from app.models.client import Client
from app.models.log import AuditLog, LoginLog
from app.models.permission import Permission
from app.models.role import Role, RolePermission
from app.models.user import User, UserRole

__all__ = [
    "AuditLog",
    "Base",
    "Client",
    "LoginLog",
    "Permission",
    "Role",
    "RolePermission",
    "SoftDeleteMixin",
    "TimestampMixin",
    "User",
    "UserRole",
    "utc_now",
]
