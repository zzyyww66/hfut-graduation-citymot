from collections.abc import Iterable

from sqlalchemy import delete, select

from apps.api.auth.security import hash_password, verify_password
from apps.api.auth.service import SECTION_PERMISSION_MAP
from apps.api.db.models.auth import Permission, Role, User, role_permissions, user_roles
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.settings import Settings, get_settings

ROLE_PERMISSION_MAP = {
    "system_admin": {
        "overview:view",
        "realtime:view",
        "history:view",
        "events:view",
        "events:manage",
        "devices:view",
        "devices:manage",
        "system:view",
        "users:manage",
        "roles:manage",
        "permissions:manage",
        "system_settings:manage",
    },
    "monitoring_operator": {
        "overview:view",
        "realtime:view",
        "history:view",
        "events:view",
    },
}

ROLE_METADATA = {
    "system_admin": {
        "name": "系统管理员",
        "description": "拥有用户、设备、事件和系统配置的完整管理权限。",
    },
    "monitoring_operator": {
        "name": "监控操作员",
        "description": "可查看实时监控、历史回放、事件记录和统计分析。",
    },
}

PERMISSION_DESCRIPTIONS = {
    "overview:view": "查看系统总览",
    "realtime:view": "查看实时监控",
    "history:view": "查看历史回放",
    "events:view": "查看事件与统计",
    "events:manage": "管理事件规则",
    "devices:view": "查看设备",
    "devices:manage": "管理设备",
    "system:view": "查看系统管理",
    "users:manage": "管理用户",
    "roles:manage": "管理角色",
    "permissions:manage": "管理权限",
    "system_settings:manage": "管理系统设置",
}

RETIRED_ROLE_SLUGS = {"analyst"}
RETIRED_PERMISSION_SLUGS = {"algorithm_lab:view", "analysis_jobs:manage"}
DEFAULT_ADMIN_DISPLAY_NAMES = {"System Administrator", "System Admin", "Local Admin"}


class BootstrapConfigurationError(RuntimeError):
    """Raised when the bootstrap admin settings are incomplete."""


def _permission_description(slug: str) -> str:
    return PERMISSION_DESCRIPTIONS.get(slug, slug.replace(":", " "))


def _role_name(role_slug: str) -> str:
    return ROLE_METADATA.get(role_slug, {}).get("name", role_slug.replace("_", " ").title())


def _role_description(role_slug: str) -> str:
    return ROLE_METADATA.get(role_slug, {}).get(
        "description",
        f"Canonical {role_slug.replace('_', ' ')} role",
    )


def _all_permission_slugs() -> list[str]:
    return sorted({slug for permission_slugs in ROLE_PERMISSION_MAP.values() for slug in permission_slugs})


def _bootstrap_admin_values(settings: Settings) -> tuple[str, str, str]:
    email = str(settings.bootstrap_admin_email or "").strip()
    if not email:
        raise BootstrapConfigurationError("CITYMOT_BOOTSTRAP_ADMIN_EMAIL is not configured")

    password_secret = settings.bootstrap_admin_password
    password = password_secret.get_secret_value().strip() if password_secret is not None else ""
    if not password:
        raise BootstrapConfigurationError("CITYMOT_BOOTSTRAP_ADMIN_PASSWORD is not configured")

    display_name = settings.bootstrap_admin_name.strip() or "系统管理员"
    if display_name in DEFAULT_ADMIN_DISPLAY_NAMES:
        display_name = "系统管理员"
    return email, password, display_name


def _resolve_permissions(session, permission_slugs: Iterable[str]) -> dict[str, Permission]:
    permissions_by_slug: dict[str, Permission] = {}
    for permission_slug in permission_slugs:
        permission = session.scalar(select(Permission).where(Permission.slug == permission_slug))
        if permission is None:
            permission = Permission(
                slug=permission_slug,
                description=_permission_description(permission_slug),
            )
            session.add(permission)
            session.flush()
        else:
            permission.description = _permission_description(permission_slug)
        permissions_by_slug[permission_slug] = permission
    return permissions_by_slug


def _delete_role_by_slug(session, role_slug: str) -> bool:
    role_id = session.scalar(select(Role.id).where(Role.slug == role_slug))
    if role_id is None:
        return False
    session.execute(delete(user_roles).where(user_roles.c.role_id == role_id))
    session.execute(delete(role_permissions).where(role_permissions.c.role_id == role_id))
    session.execute(delete(Role).where(Role.id == role_id))
    return True


def _delete_permission_by_slug(session, permission_slug: str) -> bool:
    permission_id = session.scalar(select(Permission.id).where(Permission.slug == permission_slug))
    if permission_id is None:
        return False
    session.execute(delete(role_permissions).where(role_permissions.c.permission_id == permission_id))
    session.execute(delete(Permission).where(Permission.id == permission_id))
    return True


def seed_rbac() -> dict[str, object]:
    """Seed canonical Phase 2 roles, permissions, and the bootstrap admin user."""

    settings = get_settings()
    admin_email, admin_password, admin_display_name = _bootstrap_admin_values(settings)
    configure_session_local(settings.database_url)

    with SessionLocal() as session:
        permissions_by_slug = _resolve_permissions(session, _all_permission_slugs())

        roles_by_slug: dict[str, Role] = {}
        for role_slug, permission_slugs in ROLE_PERMISSION_MAP.items():
            role = session.scalar(select(Role).where(Role.slug == role_slug))
            if role is None:
                role = Role(
                    slug=role_slug,
                    name=_role_name(role_slug),
                    description=_role_description(role_slug),
                )
                session.add(role)
                session.flush()

            role.name = _role_name(role_slug)
            role.description = _role_description(role_slug)
            role.permissions = [permissions_by_slug[slug] for slug in sorted(permission_slugs)]
            roles_by_slug[role_slug] = role

        retired_roles = sorted(
            role_slug
            for role_slug in RETIRED_ROLE_SLUGS
            if _delete_role_by_slug(session, role_slug)
        )
        retired_permissions = sorted(
            permission_slug
            for permission_slug in RETIRED_PERMISSION_SLUGS
            if _delete_permission_by_slug(session, permission_slug)
        )

        admin = session.scalar(select(User).where(User.email == admin_email))
        created_admin = admin is None
        if admin is None:
            admin = User(
                email=admin_email,
                display_name=admin_display_name,
                password_hash=hash_password(admin_password),
                is_active=True,
            )
            session.add(admin)
        elif not verify_password(admin_password, admin.password_hash):
            admin.password_hash = hash_password(admin_password)

        admin.display_name = admin_display_name
        admin.is_active = True
        admin.roles = [roles_by_slug["system_admin"]]

        session.commit()

    return {
        "created_admin": created_admin,
        "role_count": len(roles_by_slug),
        "roles": sorted(roles_by_slug),
        "sections": sorted(SECTION_PERMISSION_MAP),
        "retired_roles": retired_roles,
        "retired_permissions": retired_permissions,
    }


def main() -> None:
    """Run the RBAC bootstrap seed from the command line."""

    print(seed_rbac())


if __name__ == "__main__":
    main()
