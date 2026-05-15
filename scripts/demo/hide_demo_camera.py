"""Hide or restore one demo camera row without deleting analysis data.

This is for presentation resets. Hiding a camera frees its original slug so the
same camera can be recreated from the frontend, while old frame results,
events, statistics, stream sessions, and recording segments remain in the
database under the hidden camera id.

Usage:
    uv run python -m scripts.demo.hide_demo_camera hide demo-14
    uv run python -m scripts.demo.hide_demo_camera status demo-14
    uv run python -m scripts.demo.hide_demo_camera unhide demo-14
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from getpass import getpass
from typing import Any

import requests
from sqlalchemy import desc, select, update
from sqlalchemy.orm import Session

from apps.api.db.models import Camera, StreamSession
from apps.api.db.session import SessionLocal
from apps.api.devices.service import DEMO_HIDDEN_CAMERA_CONFIG_KEY
from apps.api.settings import get_settings

DEFAULT_API_BASE_URL = "http://127.0.0.1:8000/api/v1"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _isoformat_z(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _hidden_config(camera: Camera) -> dict[str, Any] | None:
    config = camera.config
    if not isinstance(config, dict):
        return None
    hidden = config.get(DEMO_HIDDEN_CAMERA_CONFIG_KEY)
    return hidden if isinstance(hidden, dict) else None


def _is_hidden(camera: Camera) -> bool:
    return _hidden_config(camera) is not None


def _merge_camera_config(camera: Camera, hidden_payload: dict[str, object] | None) -> dict[str, object] | None:
    config = dict(camera.config or {})
    if hidden_payload is None:
        config.pop(DEMO_HIDDEN_CAMERA_CONFIG_KEY, None)
    else:
        config[DEMO_HIDDEN_CAMERA_CONFIG_KEY] = hidden_payload
    return config or None


def _hidden_slug(original_slug: str, camera_id: int, hidden_at: datetime) -> str:
    suffix = f"__hidden__{camera_id}_{hidden_at.strftime('%Y%m%d%H%M%S')}"
    max_prefix = max(64 - len(suffix), 0)
    return f"{original_slug[:max_prefix]}{suffix}"


def _hidden_name(original_name: str, hidden_at: datetime) -> str:
    suffix = f" (hidden {hidden_at.strftime('%Y%m%d%H%M%S')})"
    max_prefix = max(128 - len(suffix), 0)
    return f"{original_name[:max_prefix]}{suffix}"


def _active_stream_session_ids(db: Session, camera_id: int) -> list[int]:
    return list(
        db.scalars(
            select(StreamSession.id)
            .where(StreamSession.camera_id == camera_id, StreamSession.stopped_at.is_(None))
            .order_by(desc(StreamSession.started_at), desc(StreamSession.id))
        )
    )


def _api_is_available(api_base_url: str, timeout_seconds: float) -> bool:
    try:
        response = requests.get(f"{api_base_url.rstrip('/')}/healthz", timeout=timeout_seconds)
    except requests.RequestException:
        return False
    return response.ok


def _login(api_base_url: str, email: str, password: str, timeout_seconds: float) -> str:
    response = requests.post(
        f"{api_base_url.rstrip('/')}/auth/login",
        json={"email": email, "password": password},
        timeout=timeout_seconds,
    )
    response.raise_for_status()
    return str(response.json()["access_token"])


def _stop_via_api(
    *,
    camera_id: int,
    api_base_url: str,
    email: str,
    password: str,
    timeout_seconds: float,
) -> None:
    token = _login(api_base_url, email, password, timeout_seconds)
    response = requests.post(
        f"{api_base_url.rstrip('/')}/devices/cameras/{camera_id}/stop",
        headers={"Authorization": f"Bearer {token}"},
        timeout=timeout_seconds,
    )
    if response.status_code == 404 and "no active stream session" in response.text:
        return
    response.raise_for_status()


def _mark_active_sessions_stopped_in_db(db: Session, *, camera: Camera, stopped_at: datetime) -> int:
    result = db.execute(
        update(StreamSession)
        .where(StreamSession.camera_id == camera.id, StreamSession.stopped_at.is_(None))
        .values(
            status="stopped",
            health_state="stopped",
            stopped_at=stopped_at,
            last_heartbeat_at=stopped_at,
            last_error="Stopped by demo camera hide reset.",
        )
    )
    camera.status = "stopped"
    camera.last_error = "Hidden for demo reset."
    db.add(camera)
    return int(result.rowcount or 0)


def _resolve_admin_credentials(args: argparse.Namespace) -> tuple[str | None, str | None]:
    settings = get_settings()
    email = args.admin_email or (str(settings.bootstrap_admin_email) if settings.bootstrap_admin_email else None)
    password = args.admin_password
    if password is None and settings.bootstrap_admin_password is not None:
        password = settings.bootstrap_admin_password.get_secret_value()
    if password is None and args.prompt_password:
        password = getpass("Admin password: ")
    return email, password


def _stop_active_sessions_for_hide(
    *,
    db: Session,
    camera: Camera,
    args: argparse.Namespace,
) -> None:
    active_ids = _active_stream_session_ids(db, int(camera.id))
    if not active_ids:
        return

    api_base_url = args.api_base_url
    timeout_seconds = args.api_timeout_seconds
    if _api_is_available(api_base_url, timeout_seconds):
        email, password = _resolve_admin_credentials(args)
        if email is None or password is None:
            raise RuntimeError(
                "Camera has active sessions and the API is running, but admin credentials are unavailable. "
                "Pass --admin-email/--admin-password or stop the backend before hiding."
            )
        try:
            _stop_via_api(
                camera_id=int(camera.id),
                api_base_url=api_base_url,
                email=email,
                password=password,
                timeout_seconds=timeout_seconds,
            )
        except requests.RequestException as error:
            if not args.force_db_stop:
                raise RuntimeError(
                    "Timed out or failed while stopping the active session through the API. "
                    "Retry with --api-timeout-seconds 30, or use --force-db-stop if this is only a demo reset."
                ) from error
            stopped_count = _mark_active_sessions_stopped_in_db(db, camera=camera, stopped_at=_utcnow())
            print(
                "  API stop failed; "
                f"marked {stopped_count} active session(s) stopped in DB because --force-db-stop was set."
            )
            return
        db.expire_all()
        remaining = _active_stream_session_ids(db, int(camera.id))
        if remaining:
            raise RuntimeError(f"API stop returned but active sessions remain: {remaining}")
        return

    if not args.force_db_stop:
        raise RuntimeError(
            "Camera has active sessions but the API is not reachable. "
            "Run with --force-db-stop if the backend is stopped and you want to mark sessions stopped in DB."
        )
    stopped_count = _mark_active_sessions_stopped_in_db(db, camera=camera, stopped_at=_utcnow())
    print(f"  Marked {stopped_count} active session(s) stopped in DB.")


def hide_camera(args: argparse.Namespace) -> None:
    with SessionLocal() as db:
        camera = db.scalar(select(Camera).where(Camera.slug == args.camera_slug))
        if camera is None:
            print(f"No visible camera with slug {args.camera_slug!r}.")
            print_hidden_status(db, args.camera_slug)
            return
        if _is_hidden(camera):
            print(f"Camera id={camera.id} is already hidden as {camera.slug!r}.")
            return

        _stop_active_sessions_for_hide(db=db, camera=camera, args=args)
        hidden_at = _utcnow()
        original_slug = camera.slug
        original_name = camera.name
        next_slug = _hidden_slug(original_slug, int(camera.id), hidden_at)
        next_name = _hidden_name(original_name, hidden_at)
        hidden_payload = {
            "original_slug": original_slug,
            "original_name": original_name,
            "hidden_slug": next_slug,
            "hidden_at": _isoformat_z(hidden_at),
            "reason": args.reason,
        }
        camera.slug = next_slug
        camera.name = next_name
        camera.status = "stopped"
        camera.last_error = "Hidden for demo reset."
        camera.config = _merge_camera_config(camera, hidden_payload)
        db.add(camera)
        db.commit()
        print(f"Hidden camera id={camera.id}: {original_slug!r} -> {next_slug!r}")
        print(f"The slug {original_slug!r} is now free for frontend recreation.")


def _hidden_candidates(db: Session, original_slug: str) -> list[Camera]:
    cameras = list(db.scalars(select(Camera).order_by(desc(Camera.id))))
    candidates: list[Camera] = []
    for camera in cameras:
        hidden = _hidden_config(camera)
        if hidden is not None and hidden.get("original_slug") == original_slug:
            candidates.append(camera)
    candidates.sort(
        key=lambda camera: str((_hidden_config(camera) or {}).get("hidden_at") or ""),
        reverse=True,
    )
    return candidates


def unhide_camera(args: argparse.Namespace) -> None:
    with SessionLocal() as db:
        visible = db.scalar(select(Camera).where(Camera.slug == args.camera_slug))
        if visible is not None:
            raise RuntimeError(
                f"Cannot unhide {args.camera_slug!r}: visible camera id={visible.id} already uses that slug."
            )

        if args.camera_id is not None:
            camera = db.get(Camera, args.camera_id)
            if camera is None:
                raise RuntimeError(f"Hidden camera id={args.camera_id} does not exist.")
            hidden = _hidden_config(camera)
            if hidden is None or hidden.get("original_slug") != args.camera_slug:
                raise RuntimeError(f"Camera id={args.camera_id} is not a hidden {args.camera_slug!r} camera.")
        else:
            candidates = _hidden_candidates(db, args.camera_slug)
            if not candidates:
                print(f"No hidden camera found for original slug {args.camera_slug!r}.")
                return
            camera = candidates[0]
            hidden = _hidden_config(camera)
            assert hidden is not None

        original_name = str(hidden.get("original_name") or args.camera_slug)
        previous_slug = camera.slug
        camera.slug = args.camera_slug
        camera.name = original_name[:128]
        camera.last_error = None
        camera.config = _merge_camera_config(camera, None)
        db.add(camera)
        db.commit()
        print(f"Restored camera id={camera.id}: {previous_slug!r} -> {args.camera_slug!r}")


def print_hidden_status(db: Session, camera_slug: str) -> None:
    visible = db.scalar(select(Camera).where(Camera.slug == camera_slug))
    if visible is None:
        print(f"Visible {camera_slug!r}: none")
    else:
        active_ids = _active_stream_session_ids(db, int(visible.id))
        print(
            f"Visible {camera_slug!r}: id={visible.id}, name={visible.name!r}, "
            f"status={visible.status}, active_sessions={active_ids}"
        )

    candidates = _hidden_candidates(db, camera_slug)
    if not candidates:
        print(f"Hidden {camera_slug!r}: none")
        return
    print(f"Hidden {camera_slug!r}:")
    for camera in candidates:
        hidden = _hidden_config(camera) or {}
        print(
            f"  id={camera.id}, slug={camera.slug!r}, hidden_at={hidden.get('hidden_at')}, "
            f"name={camera.name!r}"
        )


def status_camera(args: argparse.Namespace) -> None:
    with SessionLocal() as db:
        print_hidden_status(db, args.camera_slug)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--api-base-url",
        default=DEFAULT_API_BASE_URL,
        help="CityMOT API base URL used to stop active sessions before hiding.",
    )
    parser.add_argument("--api-timeout-seconds", type=float, default=5.0)
    parser.add_argument("--admin-email", default=None)
    parser.add_argument("--admin-password", default=None)
    parser.add_argument("--prompt-password", action="store_true")
    subparsers = parser.add_subparsers(dest="action", required=True)

    hide = subparsers.add_parser("hide", help="Hide the visible camera and free its slug.")
    hide.add_argument("camera_slug")
    hide.add_argument(
        "--force-db-stop",
        action="store_true",
        help="If the API is down, mark active sessions stopped directly in DB.",
    )
    hide.add_argument(
        "--reason",
        default="frontend recreation demo reset",
        help="Reason stored in camera.config for audit/debugging.",
    )
    hide.set_defaults(func=hide_camera)

    unhide = subparsers.add_parser("unhide", help="Restore the latest hidden camera for a slug.")
    unhide.add_argument("camera_slug")
    unhide.add_argument("--camera-id", type=int, default=None)
    unhide.set_defaults(func=unhide_camera)

    status = subparsers.add_parser("status", help="Show visible and hidden rows for a slug.")
    status.add_argument("camera_slug")
    status.set_defaults(func=status_camera)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
