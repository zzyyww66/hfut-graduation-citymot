"""Pure geometric calculation functions for event rule evaluation.

All coordinates are in normalized [0, 1] frame space matching TrackPoint.anchor_x/anchor_y.
"""

from __future__ import annotations


def point_in_polygon(point: tuple[float, float], polygon: list[tuple[float, float]]) -> bool:
    """Ray-casting algorithm for point-in-polygon test."""
    x, y = point
    n = len(polygon)
    if n < 3:
        return False

    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def _cross(o: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    """Cross product of vectors OA and OB."""
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _on_segment(
    p: tuple[float, float],
    q: tuple[float, float],
    r: tuple[float, float],
) -> bool:
    """Check if point q lies on segment pr."""
    return (
        min(p[0], r[0]) <= q[0] <= max(p[0], r[0])
        and min(p[1], r[1]) <= q[1] <= max(p[1], r[1])
    )


def line_segments_intersect(
    p1: tuple[float, float],
    p2: tuple[float, float],
    q1: tuple[float, float],
    q2: tuple[float, float],
) -> bool:
    """Test whether segment (p1, p2) intersects segment (q1, q2)."""
    d1 = _cross(q1, q2, p1)
    d2 = _cross(q1, q2, p2)
    d3 = _cross(p1, p2, q1)
    d4 = _cross(p1, p2, q2)

    if ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and (
        (d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)
    ):
        return True

    if d1 == 0 and _on_segment(q1, p1, q2):
        return True
    if d2 == 0 and _on_segment(q1, p2, q2):
        return True
    if d3 == 0 and _on_segment(p1, q1, p2):
        return True
    if d4 == 0 and _on_segment(p1, q2, p2):
        return True

    return False


def crossing_direction(
    prev_point: tuple[float, float],
    curr_point: tuple[float, float],
    line_start: tuple[float, float],
    line_end: tuple[float, float],
) -> str | None:
    """Determine crossing direction relative to a line.

    Returns "left_to_right", "right_to_left", or None if no crossing.
    """
    if not line_segments_intersect(prev_point, curr_point, line_start, line_end):
        return None

    cross_prev = _cross(line_start, line_end, prev_point)
    cross_curr = _cross(line_start, line_end, curr_point)

    if cross_prev <= 0 and cross_curr > 0:
        return "left_to_right"
    if cross_prev >= 0 and cross_curr < 0:
        return "right_to_left"
    return None


__all__ = [
    "crossing_direction",
    "line_segments_intersect",
    "point_in_polygon",
]
