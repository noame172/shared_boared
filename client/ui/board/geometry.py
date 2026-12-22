"""Shape maths: where objects are, which one was clicked, and how resizing changes them.

There is no window code here, which is why this file is easy to test.

An "object" is the dictionary the server sends: it has "x", "y", "w", "h", "kind" and so on.
All numbers are BOARD units, not screen pixels (see camera.py for the difference).
"""
from __future__ import annotations

import math

from common.models import ValidationError, parse_stroke, stroke_is_filled

MIN_SIZE = 24  # an object cannot be resized smaller than this
ZOOM_MIN, ZOOM_MAX = 0.2, 3.0  # 20% to 300%
# Kinds of object that cannot hold typed text (double-click and Enter do nothing on them).
KINDS_WITHOUT_TEXT = ("line", "stroke", "image")


def bounding_box(board_object: dict) -> tuple:
    """The smallest upright rectangle around the object: (left, top, right, bottom).

    A line's w and h may be negative (drawn leftwards or upwards), so we take the
    smaller and larger of the two ends rather than assuming which is which.
    """
    start_x, start_y = board_object["x"], board_object["y"]
    end_x, end_y = start_x + board_object["w"], start_y + board_object["h"]
    return min(start_x, end_x), min(start_y, end_y), max(start_x, end_x), max(start_y, end_y)


def distance_to_segment(point_x, point_y, start_x, start_y, end_x, end_y) -> float:
    """How far a point is from the straight line between `start` and `end`."""
    line_x, line_y = end_x - start_x, end_y - start_y
    length_squared = line_x * line_x + line_y * line_y
    # `position` says where on the line the closest point is: 0 = start, 1 = end.
    position = 0.0
    if length_squared:
        position = ((point_x - start_x) * line_x + (point_y - start_y) * line_y) / length_squared
        position = max(0.0, min(1.0, position))  # do not go past either end
    closest_x = start_x + position * line_x
    closest_y = start_y + position * line_y
    return math.hypot(point_x - closest_x, point_y - closest_y)


def stroke_points(stroke: dict) -> tuple:
    """A stroke's pen width and its points as BOARD positions: (width, [(x, y), ...]).

    The saved points are measured from the stroke's x, y corner, so we add that back.
    A damaged stroke gives a width of 1 and no points rather than crashing the screen.
    """
    try:
        pen_width, offsets = parse_stroke(stroke["content"])
    except ValidationError:
        return 1.0, []
    return pen_width, [(stroke["x"] + dx, stroke["y"] + dy) for dx, dy in offsets]


def _is_inside_shape(x: float, y: float, corners: list) -> bool:
    """Is the point inside the shape made by joining the corners in order?

    Draw a line from the point to the right. Every time it crosses an edge of the shape
    we switch between "outside" and "inside"; an odd number of crossings means inside.
    """
    inside = False
    previous_x, previous_y = corners[-1]  # the last corner joins back to the first
    for corner_x, corner_y in corners:
        crosses_height = (corner_y > y) != (previous_y > y)  # this edge is above on one end, below on the other
        if crosses_height:
            crossing_x = previous_x + (y - previous_y) * (corner_x - previous_x) / (corner_y - previous_y)
            if x < crossing_x:
                inside = not inside
        previous_x, previous_y = corner_x, corner_y
    return inside


def _touches_stroke(stroke: dict, x: float, y: float, tolerance: float) -> bool:
    """Is the point close to any part of the drawn line?"""
    pen_width, points = stroke_points(stroke)
    reach = pen_width / 2 + tolerance  # half the line's thickness, plus some slack
    if len(points) == 1:  # a single dot
        return math.hypot(x - points[0][0], y - points[0][1]) <= reach
    if stroke_is_filled(stroke["content"]) and _is_inside_shape(x, y, points):  # the painted inside counts too
        return True
    for (start_x, start_y), (end_x, end_y) in zip(points, points[1:]):  # each piece of the line
        if distance_to_segment(x, y, start_x, start_y, end_x, end_y) <= reach:
            return True
    return False


def _touches(board_object: dict, x: float, y: float, tolerance: float) -> bool:
    """Is the point on this object? `tolerance` makes thin things easier to click."""
    if board_object["kind"] == "stroke":
        return _touches_stroke(board_object, x, y, tolerance)
    if board_object["kind"] == "line":
        end_x = board_object["x"] + board_object["w"]
        end_y = board_object["y"] + board_object["h"]
        distance = distance_to_segment(x, y, board_object["x"], board_object["y"], end_x, end_y)
        return distance <= 4 + tolerance

    left, top, right, bottom = bounding_box(board_object)
    if board_object["kind"] == "circle":
        radius_x = (right - left) / 2 + tolerance
        radius_y = (bottom - top) / 2 + tolerance
        center_x, center_y = (left + right) / 2, (top + bottom) / 2
        # The standard test for "is a point inside an ellipse".
        return ((x - center_x) / radius_x) ** 2 + ((y - center_y) / radius_y) ** 2 <= 1

    return left - tolerance <= x <= right + tolerance and top - tolerance <= y <= bottom + tolerance


def object_at(objects, x: float, y: float, tolerance: float = 2.0):
    """The id of the object under the point, or None.

    Newer objects are drawn on top, so they are checked first.
    """
    newest_first = sorted(objects, key=lambda item: item.get("created", 0), reverse=True)
    for board_object in newest_first:
        if _touches(board_object, x, y, tolerance):
            return board_object["id"]
    return None


def shape_at(objects, x: float, y: float):
    """The id of the topmost drawing whose closed shape contains the point, or None.

    Unlike `stroke_at`, the point may be in the empty middle of a drawing (a circle you
    drew with the pen counts as a shape even though nothing is painted inside yet).
    """
    for board_object in sorted(objects, key=lambda item: item["created"], reverse=True):  # newest first
        if board_object["kind"] != "stroke":
            continue
        _, points = stroke_points(board_object)
        if len(points) >= 3 and _is_inside_shape(x, y, points):
            return board_object["id"]
    return None


def stroke_at(objects, x: float, y: float, tolerance: float = 4.0):
    """Like `object_at`, but only drawings count. Used by the eraser."""
    strokes = [board_object for board_object in objects if board_object["kind"] == "stroke"]
    return object_at(strokes, x, y, tolerance)


def resized(board_object: dict, handle: str, moved_x: float, moved_y: float) -> dict:
    """The new x, y, w, h after dragging one of the small round handles.

    `handle` is "nw", "ne", "sw" or "se" (compass directions: the four corners), or
    "start" / "end" for the two ends of a line. `moved_x`, `moved_y` is how far the
    mouse has moved since the drag began.
    """
    x, y = board_object["x"], board_object["y"]
    width, height = board_object["w"], board_object["h"]

    if handle == "start":  # move the first end; the other end stays where it is
        return {"x": x + moved_x, "y": y + moved_y, "w": width - moved_x, "h": height - moved_y}
    if handle == "end":
        return {"x": x, "y": y, "w": width + moved_x, "h": height + moved_y}

    if "w" in handle:  # dragging the LEFT side: x moves and the width changes the opposite way
        moved_x = min(moved_x, width - MIN_SIZE)
        x, width = x + moved_x, width - moved_x
    else:  # dragging the right side
        width = max(MIN_SIZE, width + moved_x)

    if "n" in handle:  # dragging the TOP side
        moved_y = min(moved_y, height - MIN_SIZE)
        y, height = y + moved_y, height - moved_y
    else:  # dragging the bottom side
        height = max(MIN_SIZE, height + moved_y)

    return {"x": x, "y": y, "w": width, "h": height}


def view_that_shows(objects, screen_width: float, screen_height: float, ui_scale: float = 1.0,
                    margin: float = 90) -> tuple:
    """Choose a zoom and position so that all the objects are visible and centred.

    Returns (zoom, offset_x, offset_y), where
        screen position = board position * zoom * ui_scale + offset
    """
    if not objects:  # an empty board: put the usual working area in the middle
        return 1.0, screen_width / 2 - 450 * ui_scale, screen_height / 2 - 260 * ui_scale

    boxes = [bounding_box(board_object) for board_object in objects]
    left = min(box[0] for box in boxes)
    top = min(box[1] for box in boxes)
    right = max(box[2] for box in boxes)
    bottom = max(box[3] for box in boxes)

    free_width = screen_width - 2 * margin * ui_scale
    free_height = screen_height - 2 * margin * ui_scale
    # Zoom out until it fits, but never zoom in beyond 100%.
    zoom = min(1.0,
               free_width / max(1, (right - left) * ui_scale),
               free_height / max(1, (bottom - top) * ui_scale))
    zoom = max(ZOOM_MIN, zoom)

    scale = zoom * ui_scale
    offset_x = screen_width / 2 - (left + right) / 2 * scale
    offset_y = screen_height / 2 - (top + bottom) / 2 * scale
    return zoom, offset_x, offset_y
