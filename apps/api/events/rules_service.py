"""CRUD service for region rules."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db.models import Camera
from apps.api.db.models.events import RegionRule
from apps.api.events.schemas import RegionRuleCreate, RegionRuleUpdate
from apps.api.events.service import is_auto_behavior_rule


class RuleNotFoundError(ValueError):
    pass


class RuleValidationError(ValueError):
    pass


def list_region_rules(db: Session, *, camera_id: int | None = None) -> list[RegionRule]:
    query = select(RegionRule).order_by(RegionRule.id)
    if camera_id is not None:
        query = query.where(RegionRule.camera_id == camera_id)
    return [rule for rule in db.scalars(query).all() if not is_auto_behavior_rule(rule)]


def get_region_rule(db: Session, rule_id: int) -> RegionRule:
    rule = db.get(RegionRule, rule_id)
    if rule is None:
        raise RuleNotFoundError(f"Rule {rule_id} does not exist")
    return rule


def _validate_geometry(rule_type: str, geometry: dict) -> None:
    points = geometry.get("points", [])
    if not isinstance(points, list):
        raise RuleValidationError("geometry.points must be a list")
    if rule_type == "region" and len(points) < 3:
        raise RuleValidationError("Region rules require at least 3 points")
    if rule_type == "line" and len(points) < 2:
        raise RuleValidationError("Line rules require at least 2 points")
    for i, p in enumerate(points):
        if not isinstance(p, (list, tuple)) or len(p) < 2:
            raise RuleValidationError(f"Point {i} must be [x, y]")


def create_region_rule(db: Session, payload: RegionRuleCreate) -> RegionRule:
    camera = db.get(Camera, payload.camera_id)
    if camera is None:
        raise RuleValidationError(f"Camera {payload.camera_id} does not exist")
    _validate_geometry(payload.rule_type, payload.geometry)

    rule = RegionRule(
        camera_id=payload.camera_id,
        name=payload.name,
        rule_type=payload.rule_type,
        geometry=payload.geometry,
        config=payload.config,
    )
    db.add(rule)
    db.flush()
    return rule


def update_region_rule(db: Session, rule_id: int, payload: RegionRuleUpdate) -> RegionRule:
    rule = get_region_rule(db, rule_id)
    if payload.name is not None:
        rule.name = payload.name
    if payload.status is not None:
        rule.status = payload.status
    if payload.geometry is not None:
        _validate_geometry(rule.rule_type, payload.geometry)
        rule.geometry = payload.geometry
    if payload.config is not None:
        rule.config = payload.config
    db.flush()
    return rule


def delete_region_rule(db: Session, rule_id: int) -> None:
    rule = get_region_rule(db, rule_id)
    db.delete(rule)
    db.flush()


__all__ = [
    "RuleNotFoundError",
    "RuleValidationError",
    "create_region_rule",
    "delete_region_rule",
    "get_region_rule",
    "list_region_rules",
    "update_region_rule",
]
