"""Turning the path of the mouse into a freehand stroke.

No window code here, so it is easy to test. Points are BOARD positions (see camera.py).
How a stroke is saved (pen width, then points) is explained by `format_stroke` in
common/models.py.
"""
from __future__ import annotations

import math

from common.models import MAX_STROKE_POINTS, format_stroke

# The three pen sizes the user can choose, as the width of the line in board units.
PEN_WIDTHS = (2, 4, 8)
MIN_POINT_GAP = 2.0  # a new point is only kept if it is at least this far from the last one


def keep_if_far_enough(points: list, new_point: tuple, minimum_gap: float = MIN_POINT_GAP) -> bool:
    """Add `new_point` to `points` unless it is almost on top of the previous point.

    Returns True if the point was added. Without this a slow mouse would produce
    hundreds of points that all say the same thing.
    """
    if points:
        last_x, last_y = points[-1]
        if math.hypot(new_point[0] - last_x, new_point[1] - last_y) < minimum_gap:
            return False
    points.append(new_point)
    return True


def thin_to_limit(points: list, limit: int = MAX_STROKE_POINTS) -> list:
    """If there are more points than the server accepts, keep an evenly spread selection.

    The first and last point are always kept, so the stroke still starts and ends where
    the user started and ended it.
    """
    if len(points) <= limit:
        return list(points)
    step = (len(points) - 1) / (limit - 1)  # how many original points to skip each time
    return [points[round(index * step)] for index in range(limit)]


def stroke_fields(points: list, pen_width: float, color: str) -> dict:
    """The values to send to the server for a new stroke ("obj_add" with kind "stroke").

    `x` and `y` become the top-left corner of the box around the drawing, and every
    point is saved as a distance from that corner.
    """
    points = thin_to_limit(points)
    left = min(x for x, _ in points)
    top = min(y for _, y in points)
    right = max(x for x, _ in points)
    bottom = max(y for _, y in points)
    relative_points = [(x - left, y - top) for x, y in points]
    return {
        "x": left,
        "y": top,
        "w": max(1.0, right - left),  # the server needs at least 1 (a dot has no width)
        "h": max(1.0, bottom - top),
        "color": color,
        "content": format_stroke(pen_width, relative_points),
    }
