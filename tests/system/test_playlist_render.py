"""Tests for the shared ticketed HLS playlist renderer (A8)."""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest

from apps.api.realtime.playlist_render import append_media_ticket, render_ticketed_playlist


def test_append_media_ticket_to_bare_filename() -> None:
    rendered = append_media_ticket("segment-000001.ts", "abc")
    parts = urlsplit(rendered)

    assert parts.scheme == ""
    assert parts.netloc == ""
    assert parts.path == "segment-000001.ts"
    assert parse_qs(parts.query) == {"ticket": ["abc"]}


def test_append_media_ticket_to_rooted_path() -> None:
    rendered = append_media_ticket("/hls/_direct/demo-01/1/primary/segment-000001.ts", "abc")
    parts = urlsplit(rendered)

    assert parts.scheme == ""
    assert parts.netloc == ""
    assert parts.path == "/hls/_direct/demo-01/1/primary/segment-000001.ts"
    assert parse_qs(parts.query) == {"ticket": ["abc"]}


def test_append_media_ticket_to_absolute_url() -> None:
    rendered = append_media_ticket("https://cdn.example/hls/seg.ts?foo=bar", "abc")
    parts = urlsplit(rendered)

    assert parts.scheme == "https"
    assert parts.netloc == "cdn.example"
    assert parts.path == "/hls/seg.ts"
    query = parse_qs(parts.query)
    assert query["foo"] == ["bar"]
    assert query["ticket"] == ["abc"]


def test_append_media_ticket_replaces_existing_ticket() -> None:
    rendered = append_media_ticket("segment.ts?ticket=old&x=y", "new")
    parts = urlsplit(rendered)

    query = parse_qs(parts.query)
    assert query["ticket"] == ["new"]
    assert query["x"] == ["y"]


def test_render_ticketed_playlist_preserves_directives() -> None:
    body = "\n".join(
        [
            "#EXTM3U",
            "#EXT-X-VERSION:3",
            "",
            "#EXTINF:2.000,",
            "segment-000001.ts",
            "#EXTINF:2.000,",
            "segment-000002.ts",
            "#EXT-X-ENDLIST",
        ]
    ) + "\n"

    rendered = render_ticketed_playlist(playlist_body=body, ticket="tk")
    lines = rendered.splitlines()

    assert lines[0] == "#EXTM3U"
    assert lines[1] == "#EXT-X-VERSION:3"
    assert lines[2] == ""
    assert lines[3] == "#EXTINF:2.000,"
    assert lines[4] == "segment-000001.ts?ticket=tk"
    assert lines[5] == "#EXTINF:2.000,"
    assert lines[6] == "segment-000002.ts?ticket=tk"
    assert lines[7] == "#EXT-X-ENDLIST"
    assert rendered.endswith("\n")


def test_render_ticketed_playlist_handles_mixed_line_forms() -> None:
    body = "\n".join(
        [
            "#EXTM3U",
            "segment.ts",
            "/hls/_direct/demo-01/1/primary/segment.ts",
            "https://cdn.example/segment.ts",
            "",
        ]
    )

    rendered = render_ticketed_playlist(playlist_body=body, ticket="zz")
    lines = rendered.splitlines()

    assert lines[0] == "#EXTM3U"
    assert lines[1] == "segment.ts?ticket=zz"
    assert lines[2] == "/hls/_direct/demo-01/1/primary/segment.ts?ticket=zz"
    assert urlsplit(lines[3]).netloc == "cdn.example"
    assert "ticket=zz" in urlsplit(lines[3]).query


def test_render_ticketed_playlist_preserves_empty_body() -> None:
    assert render_ticketed_playlist(playlist_body="", ticket="tk") == ""


def test_render_ticketed_playlist_appends_final_newline_when_any_line_rendered() -> None:
    """HLS clients expect a trailing newline; preserve the original renderer's behavior."""

    body = "#EXTM3U\nsegment.ts"
    rendered = render_ticketed_playlist(playlist_body=body, ticket="tk")
    assert rendered == "#EXTM3U\nsegment.ts?ticket=tk\n"


def test_routes_import_shared_renderer() -> None:
    """Regression guard: the two route modules must not duplicate playlist rendering."""

    realtime_source = open("apps/api/routes/realtime.py").read()
    history_source = open("apps/api/routes/history.py").read()

    for source in (realtime_source, history_source):
        assert "def _render_ticketed_playlist" not in source
        assert "def _with_media_ticket" not in source
        assert "render_ticketed_playlist" in source


@pytest.mark.parametrize(
    "line, expected_ticketed",
    [
        ("segment.ts", True),
        ("/abs/segment.ts", True),
        ("https://host/seg.ts", True),
        ("#EXTINF:2.0,", False),
        ("#EXTM3U", False),
        ("", False),
    ],
)
def test_render_ticketed_playlist_ticket_presence(line: str, expected_ticketed: bool) -> None:
    rendered = render_ticketed_playlist(playlist_body=line, ticket="tk")
    has_ticket = "ticket=tk" in rendered
    assert has_ticket is expected_ticketed
