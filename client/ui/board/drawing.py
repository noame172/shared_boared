"""How board objects and the marks around them look on the canvas.

Every function draws at SCREEN positions, converted by the camera (see camera.py).

Canvas "tags" are labels attached to shapes, so that we can find, move or delete them
later, all together. One object is made of several shapes that share a tag.
"""
from __future__ import annotations

import tkinter as tk

from client.ui import theme
from client.ui.board.camera import Camera
from client.ui.board.geometry import bounding_box, stroke_points
from common.models import stroke_is_filled

# Tags
BOARD = "world"  # everything that moves when you pan
OBJECT = "obj"
SELECTION = "sel"
HIGHLIGHT = "hl"  # groups pointed out by the assistant
FLASH = "flash"  # "a teammate just changed this"
PREVIEW = "preview"  # the outline shown while dragging out a new shape or a selection box
GRID = "grid"
EMPTY_HINT = "empty"
EDITOR = "editor"

TEXT_SIZE = {"text": 16, "sticky": 15, "rect": 14, "circle": 14}  # in board units
SMALLEST_TEXT_SIZE = 8  # text is shrunk to fit its note, but never below this
OUTLINE_DARKENING = 0.22  # a shape's outline is its own colour, this much darker


def object_tag(object_id: str) -> str:
    """The tag shared by all the shapes of one object."""
    return "o_" + object_id


def flash_tag(object_id: str) -> str:
    return "flash_" + object_id


def rounded_box(canvas: tk.Canvas, left, top, right, bottom, radius, **options):
    """Draw a rectangle with round corners. `options` are the usual Tk ones (fill, outline...).

    Tk has no such shape, so we draw a polygon with `smooth=True`. A point listed twice
    keeps that part straight; a corner point listed once gets curved.
    """
    radius = max(0, min(radius, (right - left) / 2, (bottom - top) / 2))
    points = (
        left + radius, top, left + radius, top, right - radius, top, right - radius, top,
        right, top,  # top-right corner
        right, top + radius, right, top + radius, right, bottom - radius, right, bottom - radius,
        right, bottom,  # bottom-right corner
        right - radius, bottom, right - radius, bottom, left + radius, bottom, left + radius, bottom,
        left, bottom,  # bottom-left corner
        left, bottom - radius, left, bottom - radius, left, top + radius, left, top + radius,
        left, top,  # top-left corner
    )
    return canvas.create_polygon(points, smooth=True, **options)


def board_font(size: float, scale: float, weight="normal") -> tuple:
    """A font that grows and shrinks with the zoom. Negative size means pixels."""
    return (theme.FAMILY, -max(1, int(round(size * scale))), weight)


def _text_that_fits(canvas, x, y, text, width, height, size, scale, **options):
    """Draw text, making it smaller until all of it fits in the given height."""
    item = canvas.create_text(x, y, text=text, width=max(1, width), font=board_font(size, scale), **options)
    while size > SMALLEST_TEXT_SIZE:
        box = canvas.bbox(item)  # the space the text takes: (left, top, right, bottom)
        if not box or box[3] - box[1] <= height:
            break
        size -= 1
        canvas.itemconfigure(item, font=board_font(size, scale))
    return item


# ---- one object ---------------------------------------------------------------------------------
def draw_object(canvas: tk.Canvas, board_object: dict, camera: Camera, pictures=None) -> None:
    tags = (BOARD, OBJECT, object_tag(board_object["id"]))
    scale = camera.scale
    x, y = camera.to_screen(board_object["x"], board_object["y"])
    width, height = board_object["w"] * scale, board_object["h"] * scale
    kind = board_object["kind"]

    if kind == "line":
        canvas.create_line(x, y, x + width, y + height, fill=board_object["color"],
                           width=max(1.0, 3 * scale), capstyle="round", tags=tags)
        return  # lines have no text and no author label
    if kind == "image":
        _draw_picture(canvas, board_object, x, y, width, height, scale, pictures, tags)
        return  # pictures have no text and no author label
    if kind == "stroke":
        pen_width, points = stroke_points(board_object)
        screen_points = [camera.to_screen(point_x, point_y) for point_x, point_y in points]
        draw_pen_line(canvas, screen_points, board_object["color"], pen_width * scale, tags,
                      filled=stroke_is_filled(board_object["content"]))
        return  # drawings have no text and no author label
    if kind == "text":
        canvas.create_text(x + 8 * scale, y + 6 * scale, anchor="nw", text=board_object["content"],
                           fill=board_object["color"], width=max(1, width - 16 * scale),
                           font=board_font(TEXT_SIZE[kind], scale), tags=tags)
        return

    if kind == "sticky":
        _draw_sticky(canvas, board_object, x, y, width, height, scale, tags)
    else:
        _draw_shape(canvas, board_object, x, y, width, height, scale, tags)
    _draw_author(canvas, board_object, x, y, width, height, scale, tags)


def draw_pen_line(canvas: tk.Canvas, screen_points: list, color: str, thickness: float, tags,
                  filled: bool = False) -> None:
    """Draw a freehand line through the points. Used for finished drawings and for the
    preview shown while the mouse button is still held down.

    `filled` closes the shape (the end joins the start) and paints the inside."""
    thickness = max(1.0, thickness)
    if filled and len(screen_points) >= 3:
        flat_numbers = [number for point in screen_points for number in point]
        canvas.create_polygon(*flat_numbers, fill=color, outline=color, width=thickness, smooth=True,
                              joinstyle="round", tags=tags)
    elif len(screen_points) == 1:  # one click makes a dot
        x, y = screen_points[0]
        canvas.create_oval(x - thickness / 2, y - thickness / 2, x + thickness / 2, y + thickness / 2,
                           fill=color, outline=color, tags=tags)
    elif len(screen_points) >= 2:
        flat_numbers = [number for point in screen_points for number in point]  # x1, y1, x2, y2, ...
        # smooth=True rounds off the corners between points; "round" ends and joints look like ink.
        canvas.create_line(*flat_numbers, fill=color, width=thickness, smooth=True,
                           capstyle="round", joinstyle="round", tags=tags)


def _draw_picture(canvas, board_object, x, y, width, height, scale, pictures, tags) -> None:
    """The picture itself, or a grey box saying "Loading" while it is being downloaded."""
    picture_id = board_object["content"]
    image = pictures.image_for_size(picture_id, width, height) if pictures else None
    if image is None:
        if pictures:
            pictures.request_if_missing(picture_id)
        rounded_box(canvas, x, y, x + width, y + height, 8 * scale, fill=theme.SUNKEN, outline=theme.BORDER, tags=tags)
        canvas.create_text(x + width / 2, y + height / 2, text="Loading picture…", fill=theme.TEXT_MUTED,
                           font=board_font(14, scale), tags=tags)
        return
    canvas.create_image(x, y, anchor="nw", image=image, tags=tags)
    canvas.create_rectangle(x, y, x + width, y + height, outline=theme.BORDER, tags=tags)  # a thin frame


def _draw_sticky(canvas, note, x, y, width, height, scale, tags) -> None:
    shadow_color = theme.mix(theme.CANVAS, "#000000", 0.08)
    rounded_box(canvas, x + scale, y + 5 * scale, x + width - scale, y + height + 4 * scale, 10 * scale,
                fill=shadow_color, tags=tags)
    rounded_box(canvas, x, y, x + width, y + height, 8 * scale, fill=note["color"], tags=tags)
    _text_that_fits(canvas, x + 12 * scale, y + 11 * scale, note["content"], width - 24 * scale,
                    height - 36 * scale, TEXT_SIZE["sticky"], scale, anchor="nw", fill=theme.TEXT, tags=tags)


def _draw_shape(canvas, shape, x, y, width, height, scale, tags) -> None:
    """A rectangle or circle, with its label in the middle."""
    outline = theme.mix(shape["color"], "#000000", OUTLINE_DARKENING)
    outline_width = max(1.0, 1.4 * scale)
    if shape["kind"] == "circle":
        canvas.create_oval(x, y, x + width, y + height, fill=shape["color"], outline=outline,
                           width=outline_width, tags=tags)
    else:
        rounded_box(canvas, x, y, x + width, y + height, 10 * scale, fill=shape["color"], outline=outline,
                    width=outline_width, tags=tags)
    if shape["content"]:
        _text_that_fits(canvas, x + width / 2, y + height / 2, shape["content"], width - 16 * scale,
                        height - 12 * scale, TEXT_SIZE[shape["kind"]], scale, anchor="center",
                        justify="center", fill=theme.TEXT, tags=tags)


def _draw_author(canvas, board_object, x, y, width, height, scale, tags) -> None:
    """The small name of whoever made it. Left out when zoomed far out (unreadable)."""
    author = board_object.get("creator")
    if not author or scale < 0.6 * theme.UI_SCALE:
        return
    if board_object["kind"] == "circle":  # bottom middle, so it stays inside the circle
        label_x, anchor = x + width / 2, "s"
    else:  # bottom left
        label_x, anchor = x + 12 * scale, "sw"
    canvas.create_text(label_x, y + height - 6 * scale, anchor=anchor, text=author,
                       font=board_font(10, scale), fill=theme.person_color(author), tags=tags)


# ---- marks around objects -----------------------------------------------------------------------
def screen_box(board_object: dict, camera: Camera, padding: float = 0) -> tuple:
    """(left, top, right, bottom) of an object on screen, grown by `padding` pixels."""
    left, top, right, bottom = bounding_box(board_object)
    screen_left, screen_top = camera.to_screen(left, top)
    screen_right, screen_bottom = camera.to_screen(right, bottom)
    return screen_left - padding, screen_top - padding, screen_right + padding, screen_bottom + padding


def handle_positions(board_object: dict, camera: Camera) -> dict:
    """Where the round resize handles of a selected object are: name -> (x, y) on screen."""
    if board_object["kind"] == "stroke":
        return {}  # a drawing cannot be resized, only moved
    if board_object["kind"] == "line":
        start = camera.to_screen(board_object["x"], board_object["y"])
        end = camera.to_screen(board_object["x"] + board_object["w"], board_object["y"] + board_object["h"])
        return {"start": start, "end": end}
    left, top, right, bottom = screen_box(board_object, camera, theme.px(4))
    # n, s, w, e = north, south, west, east
    return {"nw": (left, top), "ne": (right, top), "sw": (left, bottom), "se": (right, bottom)}


def draw_selection(canvas: tk.Canvas, selected_objects: list, camera: Camera) -> None:
    canvas.delete(SELECTION)
    tags = (BOARD, SELECTION)
    for board_object in selected_objects:
        if board_object["kind"] != "line":
            rounded_box(canvas, *screen_box(board_object, camera, theme.px(4)), radius=theme.px(6), fill="",
                        outline=theme.ACCENT, width=theme.px(1.5), tags=tags)

    if len(selected_objects) == 1:  # handles only when exactly one object is selected
        radius = theme.px(5)
        for x, y in handle_positions(selected_objects[0], camera).values():
            canvas.create_oval(x - radius, y - radius, x + radius, y + radius, fill=theme.SURFACE,
                               outline=theme.ACCENT, width=theme.px(1.5), tags=tags)
        return

    for board_object in selected_objects:  # several selected: mark lines with a dashed stroke
        if board_object["kind"] == "line":
            start_x, start_y = camera.to_screen(board_object["x"], board_object["y"])
            end_x, end_y = camera.to_screen(board_object["x"] + board_object["w"],
                                            board_object["y"] + board_object["h"])
            canvas.create_line(start_x, start_y, end_x, end_y, fill=theme.ACCENT, width=theme.px(1),
                               dash=(3, 3), tags=tags)


def draw_highlight(canvas: tk.Canvas, board_object: dict, camera: Camera, color: str) -> None:
    rounded_box(canvas, *screen_box(board_object, camera, theme.px(7)), radius=theme.px(10), fill="",
                outline=color, width=theme.px(3), tags=(BOARD, HIGHLIGHT))


def draw_flash(canvas: tk.Canvas, board_object: dict, username: str, camera: Camera) -> str:
    """Outline an object and write who just changed it. Returns the tag, to remove it later."""
    tag = flash_tag(board_object["id"])
    canvas.delete(tag)  # replace an earlier flash on the same object
    tags = (BOARD, FLASH, tag)
    color = theme.person_color(username)
    left, top, right, bottom = screen_box(board_object, camera, theme.px(6))
    rounded_box(canvas, left, top, right, bottom, theme.px(10), fill="", outline=color, width=theme.px(2),
                tags=tags)

    label = canvas.create_text(left + theme.px(8), top - theme.px(10), anchor="w", text=username,
                               fill="#ffffff", font=theme.font(11, "semibold"), tags=tags)
    text_left, text_top, text_right, text_bottom = canvas.bbox(label)
    name_tag = rounded_box(canvas, text_left - theme.px(6), text_top - theme.px(2), text_right + theme.px(6),
                           text_bottom + theme.px(2), theme.px(6), fill=color, tags=tags)
    canvas.tag_lower(name_tag, label)  # the coloured background goes behind the name
    return tag
