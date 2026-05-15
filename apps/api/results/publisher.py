from __future__ import annotations

import asyncio
import logging
from threading import BoundedSemaphore, Lock
from typing import TYPE_CHECKING

import httpx
from fastapi import FastAPI

from apps.api.results.schemas import ResultIngestBatchCreate, ResultIngestBatchRead

if TYPE_CHECKING:
    from sqlalchemy.orm import sessionmaker

LOGGER = logging.getLogger(__name__)

# Serialize direct DB ingest writes when using SQLite (single-writer limitation).
# PostgreSQL handles concurrent writes natively so the lock is a no-op.
_direct_ingest_lock = Lock()

# The 14-camera demo can otherwise start 14 concurrent result-ingest
# transactions while the browser is also polling overlays and media.
_direct_ingest_slots = BoundedSemaphore(value=4)


class ResultPublishError(RuntimeError):
    """Raised when the authenticated ingest API rejects or cannot process a replay batch."""

    def __init__(self, message: str, *, status_code: int | None = None, response_text: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.response_text = response_text


def _normalize_api_base_url(api_base_url: str) -> str:
    return api_base_url.rstrip("/") + "/"


class DirectResultIngestPublisher:
    """Bypass HTTP entirely — call ingest_result_batch() in-process via a DB session."""

    def __init__(self, *, session_factory: sessionmaker, use_write_lock: bool = False) -> None:
        self._session_factory = session_factory
        self._use_write_lock = use_write_lock

    def publish_batch(self, payload: ResultIngestBatchCreate) -> ResultIngestBatchRead:
        from apps.api.results.service import ingest_result_batch

        _direct_ingest_slots.acquire()
        if self._use_write_lock:
            _direct_ingest_lock.acquire()
        try:
            with self._session_factory() as db:
                return ingest_result_batch(db, payload)
        except Exception as error:
            raise ResultPublishError(f"ingest request failed: {error}") from error
        finally:
            if self._use_write_lock:
                _direct_ingest_lock.release()
            _direct_ingest_slots.release()

    def close(self) -> None:
        pass


class ResultIngestPublisher:
    def __init__(
        self,
        *,
        api_base_url: str,
        edge_ingest_token: str,
        app: FastAPI | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = 5.0,
    ) -> None:
        if app is not None and transport is not None:
            raise ValueError("Provide either a local FastAPI app or a transport, not both")

        self._app = app
        self._api_base_url = _normalize_api_base_url(api_base_url)
        self._transport = transport
        self._headers = {"Authorization": f"Bearer {edge_ingest_token}"}
        self._timeout_seconds = timeout_seconds
        self._client: httpx.AsyncClient | None = None
        if self._transport is not None or self._app is not None:
            self._client = httpx.AsyncClient(
                base_url=self._api_base_url,
                transport=self._build_transport(),
                headers=self._headers,
                timeout=self._timeout_seconds,
            )

    def _build_transport(self) -> httpx.AsyncBaseTransport | None:
        if self._transport is not None:
            return self._transport
        if self._app is not None:
            return httpx.ASGITransport(app=self._app)
        return None

    async def _publish_batch_async(self, payload: ResultIngestBatchCreate) -> ResultIngestBatchRead:
        try:
            if self._client is not None:
                response = await self._client.post(
                    "results/ingest/batches",
                    json=payload.model_dump(mode="json"),
                )
            else:
                async with httpx.AsyncClient(
                    base_url=self._api_base_url,
                    headers=self._headers,
                    timeout=self._timeout_seconds,
                ) as client:
                    response = await client.post(
                        "results/ingest/batches",
                        json=payload.model_dump(mode="json"),
                    )
        except httpx.HTTPError as error:
            raise ResultPublishError(f"ingest request failed: {error}") from error

        if response.status_code != 202:
            raise ResultPublishError(
                f"ingest rejected batch: {response.status_code} {response.text}",
                status_code=response.status_code,
                response_text=response.text,
            )
        return ResultIngestBatchRead.model_validate(response.json())

    def publish_batch(self, payload: ResultIngestBatchCreate) -> ResultIngestBatchRead:
        return asyncio.run(self._publish_batch_async(payload))

    async def _close_async(self) -> None:
        if self._client is not None:
            await self._client.aclose()

    def close(self) -> None:
        try:
            asyncio.run(self._close_async())
        except Exception:
            pass


def build_result_ingest_publisher(
    *,
    api_base_url: str,
    edge_ingest_token: str,
    app: FastAPI | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    session_factory: sessionmaker | None = None,
) -> DirectResultIngestPublisher | ResultIngestPublisher:
    # Prefer direct in-process ingest when a session factory is available.
    # This avoids HTTP overhead and SQLite contention from ASGI transport.
    if session_factory is not None:
        # Only use the write lock for SQLite (single-writer limitation).
        bind = session_factory.kw.get("bind")
        is_sqlite = bind is not None and getattr(bind, "dialect", None) is not None and bind.dialect.name == "sqlite"
        return DirectResultIngestPublisher(session_factory=session_factory, use_write_lock=is_sqlite)
    return ResultIngestPublisher(
        api_base_url=api_base_url,
        edge_ingest_token=edge_ingest_token,
        app=app,
        transport=transport,
    )


__all__ = [
    "DirectResultIngestPublisher",
    "ResultIngestPublisher",
    "ResultPublishError",
    "build_result_ingest_publisher",
]
