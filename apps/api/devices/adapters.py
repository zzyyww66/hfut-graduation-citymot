from dataclasses import asdict, dataclass
from pathlib import Path

from apps.api.db.models.devices import Camera
from apps.api.devices import SOURCE_TYPES
from apps.api.settings import get_settings


@dataclass(frozen=True)
class NormalizedSource:
    source_type: str
    resolved_uri: str
    health_state: str
    last_error: str | None
    connect_timeout_seconds: int | None = None

    def to_json(self) -> dict[str, object]:
        return asdict(self)


def normalize_camera_source(camera: Camera) -> NormalizedSource:
    settings = get_settings()

    if camera.source_type not in SOURCE_TYPES:
        raise ValueError(f"Unsupported source type: {camera.source_type}")

    if camera.source_type == "file":
        path = Path(camera.source_uri)
        exists = path.exists()
        return NormalizedSource(
            source_type="file",
            resolved_uri=str(path),
            health_state="healthy" if exists else "missing",
            last_error=None if exists else f"File source does not exist: {path}",
        )

    if camera.source_type == "simulated_edge":
        root = settings.simulated_edge_root.expanduser().resolve(strict=False)
        requested_path = Path(camera.source_uri.strip())
        path = (root / requested_path).resolve(strict=False)

        try:
            path.relative_to(root)
        except ValueError:
            return NormalizedSource(
                source_type="simulated_edge",
                resolved_uri=str(root),
                health_state="invalid_source_path",
                last_error=f"Simulated edge source must stay within {root}: {camera.source_uri}",
            )

        if requested_path.is_absolute():
            return NormalizedSource(
                source_type="simulated_edge",
                resolved_uri=str(root),
                health_state="invalid_source_path",
                last_error=f"Simulated edge source must stay within {root}: {camera.source_uri}",
            )

        exists = path.exists()
        return NormalizedSource(
            source_type="simulated_edge",
            resolved_uri=str(path),
            health_state="healthy" if exists else "waiting_for_source",
            last_error=None if exists else f"Simulated edge source does not exist: {path}",
        )

    resolved_uri = camera.source_uri.strip()
    is_valid = resolved_uri.startswith("rtsp://")
    return NormalizedSource(
        source_type="rtsp",
        resolved_uri=resolved_uri,
        health_state="healthy" if is_valid else "invalid_rtsp_uri",
        last_error=None if is_valid else f"RTSP source must start with rtsp://: {resolved_uri}",
        connect_timeout_seconds=settings.rtsp_connect_timeout_seconds,
    )
