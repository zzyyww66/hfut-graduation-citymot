import asyncio
import hashlib
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session as DbSession, selectinload

from apps.api.auth.dependencies import get_current_user, get_db, require_permission
from apps.api.auth.security import hash_password
from apps.api.auth.service import collect_permissions
from apps.api.db.models import Camera, User
from apps.api.db.models.auth import AuditLog, Permission, Role
from apps.api.db.models.results import AnalysisResultVersion, FrameResult, TrackObservation
from apps.api.platform_contract import build_phase_one_contract
from apps.api.results.dataset_health import build_demo_dataset_health
from apps.api.results.package import ReplayDatasetManifestError
from apps.api.results.schemas import ResultOverlayFrameRead, ResultOverlayRead, ResultOverlayTrackRead
from apps.api.results.service import _probe_video_resolution_for_camera
from apps.api.settings import get_settings

system_router = APIRouter(tags=["system"])
runtime_router = APIRouter(tags=["system"])
_RUNTIME_DEMO_DATASET_PERMISSION_SLUGS = frozenset({"devices:view", "realtime:view"})


class SystemUserCreate(BaseModel):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=8, max_length=128)
    role_slugs: list[str] = Field(default_factory=list)
    permission_slugs: list[str] = Field(default_factory=list)
    is_active: bool = True


def require_runtime_demo_dataset_access(user: User = Depends(get_current_user)) -> User:
    """Allow diagnostics access to operators who can view devices or realtime state."""

    permissions = set(collect_permissions(user))
    if permissions.isdisjoint(_RUNTIME_DEMO_DATASET_PERMISSION_SLUGS):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return user


@system_router.get("/healthz")
def healthz() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "service": "citymot-api",
        "app_name": settings.app_name,
    }


@system_router.get("/demo/cameras/{camera_id}/overlay")
async def get_demo_overlay(
    camera_id: int,
    source_ms_start: int = Query(default=0),
    source_ms_end: int = Query(default=999_999),
    db: DbSession = Depends(get_db),
) -> JSONResponse:
    return await asyncio.to_thread(
        _compute_demo_overlay,
        camera_id=camera_id,
        source_ms_start=source_ms_start,
        source_ms_end=source_ms_end,
        db=db,
    )


def _compute_demo_overlay(
    *,
    camera_id: int,
    source_ms_start: int,
    source_ms_end: int,
    db: DbSession,
) -> JSONResponse:
    """Return overlay frames by source_timestamp_ms, no session required."""
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise HTTPException(status_code=404, detail="Camera not found")

    version = db.scalar(
        select(AnalysisResultVersion)
        .join(FrameResult, FrameResult.analysis_result_version_id == AnalysisResultVersion.id)
        .where(
            AnalysisResultVersion.is_active.is_(True),
            FrameResult.camera_id == camera_id,
            FrameResult.source_timestamp_ms.is_not(None),
        )
        .group_by(AnalysisResultVersion.id)
        .order_by(desc(AnalysisResultVersion.created_at), desc(AnalysisResultVersion.id))
        .limit(1)
    )
    if version is None:
        return JSONResponse(content=ResultOverlayRead(
            camera_id=camera_id, result_version_id=None,
            result_version_slug=None, dataset_slug=None,
            frame_width=None, frame_height=None,
            frames=[], alignment_warning_count_total=0,
        ).model_dump(mode="json"))

    _SAMPLE_INTERVAL_MS = 200
    all_source_ms = db.execute(
        select(FrameResult.source_timestamp_ms)
        .where(
            FrameResult.camera_id == camera_id,
            FrameResult.analysis_result_version_id == version.id,
            FrameResult.source_timestamp_ms.is_not(None),
            FrameResult.source_timestamp_ms >= source_ms_start,
            FrameResult.source_timestamp_ms <= source_ms_end,
        )
        .distinct()
        .order_by(asc(FrameResult.source_timestamp_ms))
    ).scalars().all()

    sampled_ms: list[int] = []
    next_threshold = source_ms_start
    for ms in all_source_ms:
        if ms >= next_threshold:
            sampled_ms.append(ms)
            next_threshold = ms + _SAMPLE_INTERVAL_MS
    if not sampled_ms:
        frame_width, frame_height = _probe_video_resolution_for_camera(camera_id)
        return JSONResponse(content=ResultOverlayRead(
            camera_id=camera_id, result_version_id=version.id,
            result_version_slug=version.slug, dataset_slug=None,
            frame_width=frame_width, frame_height=frame_height,
            frames=[], alignment_warning_count_total=0,
        ).model_dump(mode="json"))

    frame_rows = db.scalars(
        select(FrameResult)
        .where(
            FrameResult.camera_id == camera_id,
            FrameResult.analysis_result_version_id == version.id,
            FrameResult.source_timestamp_ms.in_(sampled_ms),
        )
        .order_by(asc(FrameResult.source_timestamp_ms), asc(FrameResult.id))
    ).all()
    seen_ms: set[int | None] = set()
    deduped: list[FrameResult] = []
    for fr in frame_rows:
        if fr.source_timestamp_ms not in seen_ms:
            seen_ms.add(fr.source_timestamp_ms)
            deduped.append(fr)
    frame_rows = deduped

    frame_ids = [fr.id for fr in frame_rows]
    track_rows = db.scalars(
        select(TrackObservation)
        .where(TrackObservation.frame_result_id.in_(frame_ids))
        .order_by(asc(TrackObservation.frame_result_id), asc(TrackObservation.track_id))
    ).all()
    tracks_by_frame: dict[int, list[TrackObservation]] = {}
    for tr in track_rows:
        tracks_by_frame.setdefault(int(tr.frame_result_id), []).append(tr)

    # Query track events for event labels on overlay tracks
    from apps.api.db.models.events import TrackEvent as _TrackEvent
    from sqlalchemy import func as _func

    frame_timestamps = [fr.absolute_timestamp for fr in frame_rows]
    _event_labels_by_track: dict[int, str] = {}
    if frame_timestamps:
        _t_min = min(frame_timestamps)
        _t_max = max(frame_timestamps)
        _event_rows = db.execute(
            select(
                _TrackEvent.track_id,
                _TrackEvent.event_type,
                _func.max(_TrackEvent.occurred_at),
            )
            .where(
                _TrackEvent.camera_id == camera_id,
                _TrackEvent.occurred_at >= _t_min,
                _TrackEvent.occurred_at <= _t_max,
            )
            .group_by(_TrackEvent.track_id, _TrackEvent.event_type)
        ).all()
        for _tid, _etype, _ in _event_rows:
            _event_labels_by_track[int(_tid)] = str(_etype)

    frames = []
    for fr in frame_rows:
        trs = tracks_by_frame.get(int(fr.id), [])
        frames.append(ResultOverlayFrameRead(
            id=fr.id,
            absolute_timestamp=fr.absolute_timestamp,
            source_timestamp_ms=fr.source_timestamp_ms,
            alignment_status=fr.alignment_status,
            detections=fr.raw_detections or [],
            tracks=[
                ResultOverlayTrackRead(
                    track_id=t.track_id,
                    bbox=[t.bbox_x1, t.bbox_y1, t.bbox_x2, t.bbox_y2],
                    score=t.score, class_id=t.class_id,
                    event_label=_event_labels_by_track.get(t.track_id),
                ) for t in trs
            ],
        ))

    frame_width, frame_height = _probe_video_resolution_for_camera(camera_id)
    result = ResultOverlayRead(
        camera_id=camera_id, result_version_id=version.id,
        result_version_slug=version.slug, dataset_slug=None,
        frame_width=frame_width, frame_height=frame_height,
        frames=frames, alignment_warning_count_total=0,
    )
    return JSONResponse(content=result.model_dump(mode="json"))


@system_router.get("/meta")
def meta() -> dict[str, object]:
    settings = get_settings()
    response: dict[str, object] = {
        "app_name": settings.app_name,
        "api_prefix": settings.api_prefix,
        "phase": "phase-6-realtime-monitoring-dashboard",
        "sections": [
            "overview",
            "realtime",
            "history",
            "events",
            "statistics",
            "devices",
            "system",
        ],
    }
    response.update(build_phase_one_contract())
    return response


@runtime_router.get("/citymot-runtime.json")
def runtime_config(request: Request) -> dict[str, str]:
    settings = get_settings()
    request_origin = str(request.base_url).rstrip("/")

    return {
        "app_name": settings.app_name,
        "api_prefix": settings.api_prefix,
        "api_base_url": f"{request_origin}{settings.api_prefix}",
    }


@system_router.get("/demo/videos/{camera_slug}.mp4")
async def get_demo_video(
    camera_slug: str,
) -> FileResponse:
    """Serve a demo camera MP4 directly for lightweight playback."""
    settings = get_settings()
    # Prefer h264-transcoded versions (browser-compatible) over originals.
    h264_path = Path(settings.results_root / "videos-h264" / f"{camera_slug}.mp4")
    video_path = Path(settings.results_root / "videos" / f"{camera_slug}.mp4")
    if h264_path.is_file():
        video_path = h264_path
    elif not video_path.is_file():
        alt_h264 = settings.result_manifest_path.parent / "videos-h264" / f"{camera_slug}.mp4"
        alt_orig = settings.result_manifest_path.parent / "videos" / f"{camera_slug}.mp4"
        if alt_h264.is_file():
            video_path = alt_h264
        elif alt_orig.is_file():
            video_path = alt_orig
        else:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")
    return FileResponse(
        str(video_path),
        media_type="video/mp4",
        headers={"Accept-Ranges": "bytes", "Cache-Control": "public, max-age=3600"},
    )


@system_router.get("/system/users")
def list_users(
    current_user: User = Depends(get_current_user),
    db: DbSession = Depends(get_db),
) -> list[dict]:
    current_permissions = set(collect_permissions(current_user))
    if "users:manage" in current_permissions:
        users = db.scalars(
            select(User).options(selectinload(User.roles)).order_by(asc(User.id))
        ).all()
    else:
        users = [current_user]
    return [
        {
            "id": u.id,
            "email": u.email,
            "display_name": u.display_name,
            "is_active": u.is_active,
            "roles": [r.slug for r in u.roles],
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in users
    ]


@system_router.post("/system/users", status_code=status.HTTP_201_CREATED)
def create_user(
    payload: SystemUserCreate,
    current_user: User = Depends(get_current_user),
    db: DbSession = Depends(get_db),
) -> dict:
    email = payload.email.lower()
    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="用户已存在")
    if payload.role_slugs and payload.permission_slugs:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="请选择角色授权或自定义权限，不要同时选择",
        )

    creator_permissions = set(collect_permissions(current_user))
    roles = []
    for slug in payload.role_slugs:
        role = db.scalar(
            select(Role)
            .options(selectinload(Role.permissions))
            .where(Role.slug == slug)
        )
        if role is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"角色 {slug} 不存在")
        role_permissions = {permission.slug for permission in role.permissions}
        if not role_permissions.issubset(creator_permissions):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"角色 {slug} 超出当前账号权限")
        roles.append(role)

    requested_permissions = sorted(set(payload.permission_slugs))
    permissions: list[Permission] = []
    if requested_permissions:
        if not set(requested_permissions).issubset(creator_permissions):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="自定义权限超出当前账号权限")
        permissions = db.scalars(
            select(Permission).where(Permission.slug.in_(requested_permissions))
        ).all()
        found_slugs = {permission.slug for permission in permissions}
        missing = [slug for slug in requested_permissions if slug not in found_slugs]
        if missing:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"权限 {missing[0]} 不存在")

    if not roles and not permissions:
        default_role = db.scalar(
            select(Role)
            .options(selectinload(Role.permissions))
            .where(Role.slug == "monitoring_operator")
        )
        if default_role is not None and {
            permission.slug for permission in default_role.permissions
        }.issubset(creator_permissions):
            roles.append(default_role)
        elif default_role is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="请选择当前账号可分配的角色或权限",
            )

    user = User(
        email=email,
        display_name=payload.display_name.strip(),
        password_hash=hash_password(payload.password),
        is_active=payload.is_active,
    )
    db.add(user)
    db.flush()

    if permissions:
        digest = hashlib.sha1(email.encode("utf-8")).hexdigest()[:10]
        custom_role = Role(
            slug=f"custom_user_{user.id}_{digest}",
            name=f"自定义权限用户 {user.id}",
            description=f"{email} 的自定义权限",
        )
        custom_role.permissions = permissions
        db.add(custom_role)
        db.flush()
        roles.append(custom_role)

    user.roles = roles
    db.add(
        AuditLog(
            actor_user_id=current_user.id,
            action="user.create",
            resource_type="user",
            resource_id=str(user.id),
            details={
                "email": email,
                "roles": [role.slug for role in roles],
                "custom_permissions": requested_permissions,
            },
        )
    )
    db.commit()
    db.refresh(user)
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "is_active": user.is_active,
        "roles": [role.slug for role in user.roles],
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


@system_router.get("/system/roles")
def list_roles(
    current_user: User = Depends(get_current_user),
    db: DbSession = Depends(get_db),
) -> list[dict]:
    current_permissions = set(collect_permissions(current_user))
    roles = db.scalars(
        select(Role).options(selectinload(Role.permissions)).order_by(asc(Role.id))
    ).all()
    return [
        {
            "id": r.id,
            "slug": r.slug,
            "name": r.name,
            "description": r.description,
            "permissions": sorted(p.slug for p in r.permissions),
        }
        for r in roles
        if {permission.slug for permission in r.permissions}.issubset(current_permissions)
    ]


@system_router.get("/system/permissions")
def list_permissions(
    current_user: User = Depends(get_current_user),
    db: DbSession = Depends(get_db),
) -> list[dict]:
    current_permissions = set(collect_permissions(current_user))
    perms = db.scalars(
        select(Permission)
        .where(Permission.slug.in_(current_permissions))
        .order_by(asc(Permission.slug))
    ).all()
    return [{"id": p.id, "slug": p.slug, "description": p.description} for p in perms]


@system_router.get("/system/audit-logs")
def list_audit_logs(
    limit: int = Query(default=50, le=200),
    _: User = Depends(require_permission("system:view")),
    db: DbSession = Depends(get_db),
) -> list[dict]:
    logs = db.scalars(
        select(AuditLog).order_by(desc(AuditLog.created_at)).limit(limit)
    ).all()
    return [
        {
            "id": log.id,
            "actor_user_id": log.actor_user_id,
            "action": log.action,
            "resource_type": log.resource_type,
            "resource_id": log.resource_id,
            "details": log.details,
            "created_at": log.created_at.isoformat() if log.created_at else None,
        }
        for log in logs
    ]


@system_router.get("/system/runtime/demo-dataset")
def runtime_demo_dataset(
    _: User = Depends(require_runtime_demo_dataset_access),
) -> dict[str, object]:
    """Return manifest-backed diagnostics for the active replay dataset."""

    settings = get_settings()
    try:
        return build_demo_dataset_health(settings.result_manifest_path)
    except ReplayDatasetManifestError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
