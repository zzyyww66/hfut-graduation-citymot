from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import jwt
from fastapi import APIRouter, Depends, HTTPException, Path as FastApiPath, Query, Response, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from apps.api.analysis.schemas import AnalysisJobCreate, AnalysisJobRead
from apps.api.analysis.service import create_analysis_job, get_analysis_job, list_analysis_jobs
from apps.api.auth.dependencies import get_db, require_permission
from apps.api.db.models import AnalysisResultVersion, User
from apps.api.history.export_service import (
    create_history_export_job,
    get_history_export_job,
    resolve_history_export_asset,
)
from apps.api.history.schemas import (
    HistoryExportJobCreate,
    HistoryExportJobRead,
    HistoryTrackDetailRead,
    HistoryTrackSearchRead,
    HistoryTrackSummaryState,
    HistoryTimelineRead,
    HistoryWorkspaceSnapshotRead,
    validate_history_window,
)
from apps.api.history.service import (
    build_history_workspace,
    query_history_timeline,
    resolve_history_media_asset,
)
from apps.api.history.tracks import (
    InvalidTrackKeyError,
    get_history_track_detail,
    get_history_track_preview_image,
    search_history_tracks,
)
from apps.api.recordings.service import ensure_camera_exists
from apps.api.history.tickets import HistoryMediaTicketPayload, decode_history_media_ticket
from apps.api.results.schemas import ResultOverlayRead
from apps.api.results.service import query_camera_result_overlay

router = APIRouter(prefix="/history", tags=["history"])


def _not_found(error: ValueError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))


def _media_forbidden(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def _media_service_unavailable(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail)


def _invalid_window(error: ValueError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


def _invalid_track_key(error: ValueError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))


def _require_result_version_exists(db: Session, result_version_id: int | None) -> None:
    if result_version_id is None:
        return
    if db.get(AnalysisResultVersion, result_version_id) is None:
        raise _not_found(ValueError(f"Result version {result_version_id} does not exist"))


def _media_type_for_asset(asset_name: str) -> str:
    suffix = Path(asset_name).suffix.lower()
    if suffix == ".m3u8":
        return "application/vnd.apple.mpegurl"
    if suffix == ".ts":
        return "video/mp2t"
    if suffix == ".mp4":
        return "video/mp4"
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    return "application/octet-stream"


def _with_media_ticket(asset_reference: str, ticket: str) -> str:
    parts = urlsplit(asset_reference)
    query_items = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key != "ticket"]
    query_items.append(("ticket", ticket))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query_items), parts.fragment))


def _render_ticketed_playlist(*, playlist_body: str, ticket: str) -> str:
    rendered_lines: list[str] = []
    for line in playlist_body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            rendered_lines.append(line)
            continue
        rendered_lines.append(_with_media_ticket(stripped, ticket))
    return "\n".join(rendered_lines) + ("\n" if playlist_body.endswith("\n") or rendered_lines else "")


def _validate_media_ticket_scope(
    *,
    ticket: str | None,
    camera_id: int,
    profile: str,
) -> HistoryMediaTicketPayload:
    if ticket is None:
        raise _media_forbidden("Missing history media ticket")

    try:
        payload = decode_history_media_ticket(ticket)
    except (jwt.InvalidTokenError, ValueError, RuntimeError) as error:
        raise _media_forbidden("Invalid history media ticket") from error

    if payload.camera_id != camera_id or payload.profile != profile:
        raise _media_forbidden("History media ticket scope does not match requested asset")
    return payload


@router.get("/workspace", response_model=HistoryWorkspaceSnapshotRead)
async def get_history_workspace(
    camera_ids: list[int] | None = Query(default=None),
    anchor_at: datetime | None = Query(default=None),
    primary_camera_id: int | None = Query(default=None),
    result_version_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("history:view")),
) -> HistoryWorkspaceSnapshotRead:
    _require_result_version_exists(db, result_version_id)
    try:
        return await asyncio.to_thread(
            build_history_workspace,
            db,
            user_id=user.id,
            camera_ids=camera_ids,
            anchor_at=anchor_at,
            primary_camera_id=primary_camera_id,
            result_version_id=result_version_id,
        )
    except ValueError as error:
        raise _not_found(error) from error


@router.get("/cameras/{camera_id}/timeline", response_model=HistoryTimelineRead)
def get_history_timeline(
    camera_id: int,
    start: datetime,
    end: datetime,
    anchor_at: datetime = Query(...),
    result_version_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("history:view")),
) -> HistoryTimelineRead:
    try:
        start, end = validate_history_window(start, end)
    except ValueError as error:
        raise _invalid_window(error) from error
    _require_result_version_exists(db, result_version_id)
    try:
        return query_history_timeline(
            db,
            camera_id=camera_id,
            anchor_at=anchor_at,
            start=start,
            end=end,
            result_version_id=result_version_id,
        )
    except ValueError as error:
        raise _not_found(error) from error


@router.get("/cameras/{camera_id}/overlay", response_model=ResultOverlayRead)
async def get_history_overlay(
    camera_id: int,
    start: datetime,
    end: datetime,
    result_version_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("history:view")),
) -> ResultOverlayRead:
    try:
        start, end = validate_history_window(start, end)
    except ValueError as error:
        raise _invalid_window(error) from error
    _require_result_version_exists(db, result_version_id)
    try:
        ensure_camera_exists(db, camera_id)
    except ValueError as error:
        raise _not_found(error) from error
    return await asyncio.to_thread(
        query_camera_result_overlay,
        db,
        camera_id,
        start=start,
        end=end,
        result_version_id=result_version_id,
    )


@router.get("/tracks/search", response_model=HistoryTrackSearchRead)
def get_history_track_search(
    camera_ids: list[int] = Query(...),
    window_start: datetime = Query(...),
    window_end: datetime = Query(...),
    result_version_id: int = Query(...),
    min_duration_seconds: float = Query(default=0.0, ge=0.0),
    summary_state: HistoryTrackSummaryState | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("history:view")),
) -> HistoryTrackSearchRead:
    try:
        window_start, window_end = validate_history_window(
            window_start,
            window_end,
            start_label="window_start",
            end_label="window_end",
        )
    except ValueError as error:
        raise _invalid_window(error) from error

    try:
        return search_history_tracks(
            db,
            camera_ids=camera_ids,
            window_start=window_start,
            window_end=window_end,
            result_version_id=result_version_id,
            min_duration_seconds=min_duration_seconds,
            summary_state=summary_state,
            limit=limit,
            offset=offset,
        )
    except ValueError as error:
        raise _not_found(error) from error


@router.get("/tracks/{track_key}", response_model=HistoryTrackDetailRead)
def get_history_track_detail_route(
    track_key: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("history:view")),
) -> HistoryTrackDetailRead:
    try:
        return get_history_track_detail(db, track_key=track_key)
    except InvalidTrackKeyError as error:
        raise _invalid_track_key(error) from error
    except ValueError as error:
        raise _not_found(error) from error


@router.get("/tracks/{track_key}/representative-frames/{frame_index}/preview")
def get_history_track_preview(
    track_key: str,
    frame_index: int = FastApiPath(..., ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("history:view")),
) -> Response:
    try:
        return Response(
            content=get_history_track_preview_image(
                db,
                track_key=track_key,
                frame_index=frame_index,
            ),
            media_type="image/jpeg",
        )
    except InvalidTrackKeyError as error:
        raise _invalid_track_key(error) from error
    except ValueError as error:
        raise _not_found(error) from error
    except RuntimeError as error:
        raise _media_service_unavailable(str(error)) from error


@router.get("/media/cameras/{camera_id}/{profile}/index.m3u8")
async def get_history_media_playlist(
    camera_id: int,
    profile: str,
    ticket: str | None = None,
    db: Session = Depends(get_db),
) -> Response:
    payload = _validate_media_ticket_scope(ticket=ticket, camera_id=camera_id, profile=profile)
    try:
        asset_path = await asyncio.to_thread(
            resolve_history_media_asset,
            db,
            camera_id=camera_id,
            profile=profile,
            window_start=payload.window_start,
            window_end=payload.window_end,
            asset_name="index.m3u8",
        )
    except ValueError as error:
        raise _not_found(error) from error
    except (OSError, RuntimeError) as error:
        raise _media_service_unavailable(str(error)) from error

    try:
        playlist_body = await asyncio.to_thread(asset_path.read_text, encoding="utf-8")
    except OSError as error:
        raise _media_service_unavailable(str(error)) from error

    return Response(
        content=_render_ticketed_playlist(playlist_body=playlist_body, ticket=ticket or ""),
        media_type=_media_type_for_asset(asset_path.name),
    )


@router.get("/media/cameras/{camera_id}/{profile}/{asset_name}")
async def get_history_media_asset(
    camera_id: int,
    profile: str,
    asset_name: str,
    ticket: str | None = None,
    db: Session = Depends(get_db),
) -> FileResponse:
    payload = _validate_media_ticket_scope(ticket=ticket, camera_id=camera_id, profile=profile)
    try:
        asset_path = await asyncio.to_thread(
            resolve_history_media_asset,
            db,
            camera_id=camera_id,
            profile=profile,
            window_start=payload.window_start,
            window_end=payload.window_end,
            asset_name=asset_name,
        )
    except ValueError as error:
        raise _not_found(error) from error
    except (OSError, RuntimeError) as error:
        raise _media_service_unavailable(str(error)) from error
    return FileResponse(asset_path, media_type=_media_type_for_asset(asset_path.name))


@router.post("/exports", response_model=HistoryExportJobRead, status_code=status.HTTP_202_ACCEPTED)
def post_history_export(
    payload: HistoryExportJobCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("history:view")),
) -> HistoryExportJobRead:
    return create_history_export_job(db, user_id=user.id, payload=payload)


@router.post("/analysis-jobs", response_model=AnalysisJobRead, status_code=status.HTTP_202_ACCEPTED)
def post_analysis_job(
    payload: AnalysisJobCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("history:view")),
) -> AnalysisJobRead:
    try:
        return create_analysis_job(db, user_id=user.id, payload=payload)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error


@router.get("/analysis-jobs", response_model=list[AnalysisJobRead])
def get_analysis_jobs(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("history:view")),
) -> list[AnalysisJobRead]:
    return list_analysis_jobs(db, user_id=user.id)


@router.get("/analysis-jobs/{job_id}", response_model=AnalysisJobRead)
def get_analysis_job_route(
    job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("history:view")),
) -> AnalysisJobRead:
    try:
        return get_analysis_job(db, job_id=job_id, user_id=user.id)
    except ValueError as error:
        raise _not_found(error) from error


@router.get("/trackers")
def get_available_trackers(
    user: User = Depends(require_permission("history:view")),
) -> list[dict[str, str]]:
    from apps.api.analysis.runner import AVAILABLE_TRACKERS

    return [
        {"key": key, "label": info["label"]}
        for key, info in AVAILABLE_TRACKERS.items()
    ]


@router.get("/exports/{export_job_id}", response_model=HistoryExportJobRead)
def get_history_export(
    export_job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("history:view")),
) -> HistoryExportJobRead:
    return get_history_export_job(db, export_job_id=export_job_id, user_id=user.id)


@router.get("/exports/{export_job_id}/asset")
async def get_history_export_asset(
    export_job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("history:view")),
) -> FileResponse:
    asset_path, content_type = await asyncio.to_thread(
        resolve_history_export_asset,
        db,
        export_job_id=export_job_id,
        user_id=user.id,
    )
    return FileResponse(asset_path, media_type=content_type)
