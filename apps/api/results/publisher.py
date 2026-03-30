from __future__ import annotations

import asyncio

import httpx
from fastapi import FastAPI

from apps.api.results.schemas import ResultIngestBatchCreate, ResultIngestBatchRead


class ResultPublishError(RuntimeError):
    """Raised when the authenticated ingest API rejects or cannot process a replay batch."""

    def __init__(self, message: str, *, status_code: int | None = None, response_text: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.response_text = response_text


def _normalize_api_base_url(api_base_url: str) -> str:
    return api_base_url.rstrip("/") + "/"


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

        resolved_transport = transport
        if resolved_transport is None and app is not None:
            resolved_transport = httpx.ASGITransport(app=app)

        self._client = httpx.AsyncClient(
            base_url=_normalize_api_base_url(api_base_url),
            transport=resolved_transport,
            headers={"Authorization": f"Bearer {edge_ingest_token}"},
            timeout=timeout_seconds,
        )

    async def _publish_batch_async(self, payload: ResultIngestBatchCreate) -> ResultIngestBatchRead:
        try:
            response = await self._client.post(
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
        await self._client.aclose()

    def close(self) -> None:
        asyncio.run(self._close_async())


def build_result_ingest_publisher(
    *,
    api_base_url: str,
    edge_ingest_token: str,
    app: FastAPI | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ResultIngestPublisher:
    return ResultIngestPublisher(
        api_base_url=api_base_url,
        edge_ingest_token=edge_ingest_token,
        app=app,
        transport=transport,
    )


__all__ = [
    "ResultIngestPublisher",
    "ResultPublishError",
    "build_result_ingest_publisher",
]
