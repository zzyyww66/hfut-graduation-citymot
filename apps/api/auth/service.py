from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from apps.api.db.models.auth import Role, User

SECTION_PERMISSION_MAP = {
    "overview": "overview:view",
    "realtime": "realtime:view",
    "history": "history:view",
    "events": "events:view",
    "statistics": "events:view",
    "devices": "devices:view",
    "system": "system:view",
}


def get_user_by_email(db: Session, email: str) -> User | None:
    """Fetch a user and eagerly load roles and permissions needed for auth."""

    statement = (
        select(User)
        .options(selectinload(User.roles).selectinload(Role.permissions))
        .where(User.email == email)
    )
    return db.scalar(statement)


def get_user_by_id(db: Session, user_id: int) -> User | None:
    """Fetch a user by immutable identifier with auth relationships eager loaded."""

    statement = (
        select(User)
        .options(selectinload(User.roles).selectinload(Role.permissions))
        .where(User.id == user_id)
    )
    return db.scalar(statement)


def collect_permissions(user: User) -> list[str]:
    """Return the deduplicated permission slugs granted to the user."""

    permission_slugs = {permission.slug for role in user.roles for permission in role.permissions}
    return sorted(permission_slugs)


def allowed_sections(permission_slugs: list[str]) -> list[str]:
    """Map permission slugs to the shell sections visible to the user."""

    sections = [
        section
        for section, permission in SECTION_PERMISSION_MAP.items()
        if permission in permission_slugs
    ]
    if permission_slugs and "system" not in sections:
        sections.append("system")
    return sections
