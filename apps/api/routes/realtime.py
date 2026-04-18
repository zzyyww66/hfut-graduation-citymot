from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import jwt
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from apps.api.auth.dependencies import get_db, require_permission
from apps.api.db.models import User
from apps.api.realtime.event_hub import RealtimeEventSubscription, get_realtime_event_hub
from apps.api.realtime.schemas import (
    RealtimeDashboardSnapshotRead,
    RealtimeFocusStateRead,
    RealtimeFocusUpdate,
)
from apps.api.realtime.service import (
    build_dashboard_snapshot,
    materialize_realtime_media_profile,
    query_realtime_overlay,
    resolve_realtime_media_asset,
    update_focus_preference,
)
from apps.api.realtime.tickets import TicketPayload, decode_media_ticket, decode_ws_ticket, issue_media_ticket
from apps.api.results.schemas import ResultOverlayRead

router = APIRouter(prefix="/realtime", tags=["realtime"])


def _not_found(error: ValueError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))


def _media_forbidden(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def _media_service_unavailable(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail)


def _media_type_for_asset(asset_name: str) -> str:
    suffix = Path(asset_name).suffix.lower()
    if suffix == ".m3u8":
        return "application/vnd.apple.mpegurl"
    if suffix == ".ts":
        return "video/mp2t"
    if suffix == ".mp4":
        return "video/mp4"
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
) -> TicketPayload:
    if ticket is None:
        raise _media_forbidden("Missing realtime media ticket")

    try:
        payload = decode_media_ticket(ticket)
    except (jwt.InvalidTokenError, ValueError) as error:
        raise _media_forbidden("Invalid realtime media ticket") from error

    if payload.camera_id != camera_id or payload.profile != profile:
        raise _media_forbidden("Realtime media ticket scope does not match requested asset")

    return payload


async def _stream_subscription_messages(
    websocket: WebSocket,
    subscription: RealtimeEventSubscription,
) -> None:
    while True:
        message = await subscription.get()
        if message is None:
            return
        await websocket.send_json(message)


async def _wait_for_websocket_disconnect(websocket: WebSocket) -> None:
    while True:
        message = await websocket.receive()
        if message["type"] == "websocket.disconnect":
            return


@router.websocket("/ws")
async def realtime_websocket(websocket: WebSocket, ticket: str | None = None) -> None:
    if ticket is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Missing realtime websocket ticket")
        return

    try:
        payload = decode_ws_ticket(ticket)
    except (jwt.InvalidTokenError, ValueError):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Invalid realtime websocket ticket")
        return

    hub = get_realtime_event_hub()
    await websocket.accept()
    subscription = hub.subscribe(payload.user_id)

    message_task = asyncio.create_task(_stream_subscription_messages(websocket, subscription))
    disconnect_task = asyncio.create_task(_wait_for_websocket_disconnect(websocket))
    try:
        done, pending = await asyncio.wait(
            {message_task, disconnect_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            if task.cancelled():
                continue
            error = task.exception()
            if error is not None and not isinstance(error, WebSocketDisconnect):
                raise error
    finally:
        hub.unsubscribe(subscription)


@router.get("/dashboard", response_model=RealtimeDashboardSnapshotRead)
async def get_dashboard(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("realtime:view")),
) -> RealtimeDashboardSnapshotRead:
    return await asyncio.to_thread(build_dashboard_snapshot, db, user.id)


@router.patch("/focus", response_model=RealtimeFocusStateRead)
async def patch_focus(
    payload: RealtimeFocusUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("realtime:view")),
) -> RealtimeFocusStateRead:
    try:
        return await asyncio.to_thread(
            update_focus_preference,
            db,
            user_id=user.id,
            payload=payload,
        )
    except ValueError as error:
        raise _not_found(error) from error


@router.get("/cameras/{camera_id}/overlay", response_model=ResultOverlayRead)
async def get_realtime_overlay(
    camera_id: int,
    start: datetime,
    end: datetime,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("realtime:view")),
) -> ResultOverlayRead:
    if start >= end:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="start must be before end")
    try:
        return await asyncio.to_thread(
            query_realtime_overlay,
            db,
            camera_id=camera_id,
            start=start,
            end=end,
        )
    except ValueError as error:
        raise _not_found(error) from error


@router.get("/media/cameras/{camera_id}/{profile}/index.m3u8")
async def get_realtime_media_playlist(
    camera_id: int,
    profile: str,
    ticket: str | None = None,
    db: Session = Depends(get_db),
) -> Response:
    payload = _validate_media_ticket_scope(ticket=ticket, camera_id=camera_id, profile=profile)
    try:
        profile_state = await asyncio.to_thread(
            materialize_realtime_media_profile,
            db,
            camera_id=camera_id,
            profile=profile,
            stream_session_id=payload.stream_session_id,
            provider_kind=payload.provider_kind,
        )
    except ValueError as error:
        raise _not_found(error) from error
    except (OSError, RuntimeError) as error:
        raise _media_service_unavailable(str(error)) from error
    try:
        playlist_body = await asyncio.to_thread(
            profile_state.playlist_path.read_text, encoding="utf-8"
        )
    except OSError as error:
        raise _media_service_unavailable(str(error)) from error
    asset_ticket = issue_media_ticket(
        user_id=payload.user_id,
        camera_id=camera_id,
        profile=profile,
        stream_session_id=payload.stream_session_id,
        provider_kind=profile_state.provider_kind,
    )
    return Response(
        content=_render_ticketed_playlist(playlist_body=playlist_body, ticket=asset_ticket),
        media_type=_media_type_for_asset(profile_state.playlist_path.name),
    )


@router.get("/media/cameras/{camera_id}/{profile}/{asset_name}")
async def get_realtime_media_asset(
    camera_id: int,
    profile: str,
    asset_name: str,
    ticket: str | None = None,
    db: Session = Depends(get_db),
) -> FileResponse:
    payload = _validate_media_ticket_scope(ticket=ticket, camera_id=camera_id, profile=profile)
    try:
        asset_path = await asyncio.to_thread(
            resolve_realtime_media_asset,
            db,
            camera_id=camera_id,
            profile=profile,
            stream_session_id=payload.stream_session_id,
            asset_name=asset_name,
            provider_kind=payload.provider_kind,
        )
    except ValueError as error:
        raise _not_found(error) from error
    except (OSError, RuntimeError) as error:
        raise _media_service_unavailable(str(error)) from error
    return FileResponse(asset_path, media_type=_media_type_for_asset(asset_path.name))
