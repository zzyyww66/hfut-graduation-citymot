from collections.abc import Iterable

from sqlalchemy import select

from apps.api.auth.security import hash_password, verify_password
from apps.api.auth.service import SECTION_PERMISSION_MAP
from apps.api.db.models.auth import Permission, Role, User
from apps.api.db.session import SessionLocal, configure_session_local
from apps.api.settings import Settings, get_settings

ROLE_PERMISSION_MAP = {
    "system_admin": {
        "overview:view",
        "realtime:view",
        "history:view",
        "events:view",
        "events:manage",
        "algorithm_lab:view",
        "devices:view",
        "devices:manage",
        "system:view",
        "users:manage",
        "roles:manage",
        "permissions:manage",
        "analysis_jobs:manage",
        "system_settings:manage",
    },
    "monitoring_operator": {
        "overview:view",
        "realtime:view",
        "history:view",
        "events:view",
    },
    "analyst": {
        "overview:view",
        "history:view",
        "events:view",
        "algorithm_lab:view",
        "analysis_jobs:manage",
    },
}


class BootstrapConfigurationError(RuntimeError):
    """Raised when the bootstrap admin settings are incomplete."""


def _permission_description(slug: str) -> str:
    return slug.replace(":", " ")


def _role_name(role_slug: str) -> str:
    return role_slug.replace("_", " ").title()


def _role_description(role_slug: str) -> str:
    return f"Canonical {role_slug.replace('_', ' ')} role"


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

    display_name = settings.bootstrap_admin_name.strip() or "System Administrator"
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
        permissions_by_slug[permission_slug] = permission
    return permissions_by_slug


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

            role.permissions = [permissions_by_slug[slug] for slug in sorted(permission_slugs)]
            roles_by_slug[role_slug] = role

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
    }


def main() -> None:
    """Run the RBAC bootstrap seed from the command line."""

    print(seed_rbac())


if __name__ == "__main__":
    main()
