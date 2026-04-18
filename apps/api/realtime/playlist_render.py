"""Shared HLS playlist rendering helpers (A8).

Both ``routes/realtime.py`` and ``routes/history.py`` used to keep their own
copy of the ticket-injection logic. That duplication meant a fix in one had
to be mirrored manually into the other. This module centralises the logic
so every playlist response in the system serialises identically.

The rendering keeps non-asset lines (comment directives like ``#EXTM3U`` and
empty lines) untouched and appends ``?ticket=<value>`` to every asset line
regardless of whether it is a bare filename, an absolute path, or a fully
qualified URL.  ``urlsplit``/``urlunsplit`` handle each form correctly:

* bare filename (``segment-000001.ts``) → ``segment-000001.ts?ticket=...``
* rooted path (``/hls/_direct/…/segment-000001.ts``) → path is preserved, the
  ticket is appended as a query parameter
* absolute URL (``https://host/seg.ts``) → host/scheme preserved, ticket
  appended to the query string

An existing ``ticket`` query parameter on the line is replaced so repeatedly
rendering the same playlist with fresh tickets stays safe.
"""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def append_media_ticket(asset_reference: str, ticket: str) -> str:
    """Append ``ticket`` as a ``?ticket=`` query parameter to ``asset_reference``."""

    parts = urlsplit(asset_reference)
    query_items = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key != "ticket"
    ]
    query_items.append(("ticket", ticket))
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(query_items), parts.fragment)
    )


def render_ticketed_playlist(*, playlist_body: str, ticket: str) -> str:
    """Return ``playlist_body`` with every asset line tagged with ``?ticket=...``.

    Directive lines (``#``-prefixed) and blank lines are preserved exactly.
    The trailing newline is preserved when the input body ends with one, so
    callers can round-trip playlists through this helper without losing the
    final line terminator expected by HLS clients.
    """

    rendered_lines: list[str] = []
    for line in playlist_body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            rendered_lines.append(line)
            continue
        rendered_lines.append(append_media_ticket(stripped, ticket))
    suffix = "\n" if playlist_body.endswith("\n") or rendered_lines else ""
    return "\n".join(rendered_lines) + suffix


__all__ = ["append_media_ticket", "render_ticketed_playlist"]
