"""P1 集成测试：种子数据（T-P1-18 ~ T-P1-20）。

种子脚本会被反复执行（新环境初始化、CI、改完权限清单补数据），
所以"幂等"是它的核心验收点，而不是"能跑一次"。
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import RoleCode
from app.models.permission import Permission
from app.models.role import Role, RolePermission
from app.models.user import User, UserRole
from app.services.seed_service import PERMISSION_SEEDS, SUPER_PERMISSION, seed_initial_data


async def _count(session: AsyncSession, model: type) -> int:
    return int((await session.execute(select(func.count()).select_from(model))).scalar_one())


async def test_p1_18_seed_is_idempotent(db_ready: None, session: AsyncSession) -> None:
    """T-P1-18 连续执行两次种子脚本：数量不变、不产生重复数据。"""
    first = await seed_initial_data(session)
    permissions_after_first = await _count(session, Permission)
    roles_after_first = await _count(session, Role)
    users_after_first = await _count(session, User)

    second = await seed_initial_data(session)

    assert first["admin_created"] == 1
    assert second["admin_created"] == 0, "第二次不应重复创建超管"
    assert await _count(session, Permission) == permissions_after_first
    assert await _count(session, Role) == roles_after_first
    assert await _count(session, User) == users_after_first == 1
    # 权限数 = 业务权限 + 超管通配符
    assert permissions_after_first == len(PERMISSION_SEEDS) + 1


async def test_p1_19_role_permission_mapping(db_ready: None, session: AsyncSession) -> None:
    """T-P1-19 角色权限映射：超管拿通配符、管理员拿业务权限、普通用户无权限码。"""
    await seed_initial_data(session)

    roles = {role.code: role for role in (await session.execute(select(Role))).scalars().all()}
    assert set(roles) == {RoleCode.SUPER_ADMIN, RoleCode.ADMIN, RoleCode.USER}
    assert all(role.is_builtin for role in roles.values()), "内置角色应标记 is_builtin"

    async def permission_codes(role_id: int) -> set[str]:
        stmt = (
            select(Permission.code)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(RolePermission.role_id == role_id)
        )
        return set((await session.execute(stmt)).scalars().all())

    assert await permission_codes(roles[RoleCode.SUPER_ADMIN].id) == {SUPER_PERMISSION[0]}
    admin_perms = await permission_codes(roles[RoleCode.ADMIN].id)
    assert "user:read" in admin_perms
    assert "system:manage" not in admin_perms, "高危运维权限只给超管"
    assert len(admin_perms) == len(PERMISSION_SEEDS) - 1
    assert await permission_codes(roles[RoleCode.USER].id) == set()


async def test_p1_20_admin_account_is_superuser(db_ready: None, session: AsyncSession) -> None:
    """T-P1-20 超管账号：is_superuser、绑定 super_admin 角色、密码为 Argon2id。"""
    await seed_initial_data(session)

    admin = (await session.execute(select(User).where(User.username == "admin"))).scalar_one()
    assert admin.is_superuser is True
    assert admin.password_hash.startswith("$argon2id$")

    role_codes = (
        (
            await session.execute(
                select(Role.code)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(UserRole.user_id == admin.id)
            )
        )
        .scalars()
        .all()
    )
    assert list(role_codes) == [RoleCode.SUPER_ADMIN]

    # 再跑一次不能重置密码（否则每次部署都会把线上口令改回默认值）
    original_hash = admin.password_hash
    await seed_initial_data(session)
    await session.refresh(admin)
    assert admin.password_hash == original_hash
