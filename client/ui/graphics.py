"""Draws smooth rounded rectangles, icons and the dotted background as images.

Why not just use Tkinter's shapes? Tkinter draws jagged edges. To get smooth ones we
colour the pixels ourselves: a pixel that is partly inside a shape gets a partly blended
colour. This is called "anti-aliasing".

You only need to change this file to add an icon (see ICONS).
"""
from __future__ import annotations

import math
import sys
import tkinter as tk

from client.ui import theme

# Images already drawn, so each one is calculated only once.
_cache: dict = {}
MAX_CACHED_IMAGES = 600  # made-once pictures kept in memory; the cache is emptied when it grows past this


def clear_cache() -> None:
    _cache.clear()


def _coverage(distance_outside: float) -> float:
    """How much of a pixel a shape covers, from the pixel centre's distance to its edge.

    Negative distance means inside. 0.5 or more inside -> 1. 0.5 or more outside -> 0.
    """
    return max(0.0, min(1.0, 0.5 - distance_outside))


class _RoundedRectanglePainter:
    """Works out the colour of every pixel of a rounded rectangle (with optional border and shadow).

    The picture is anti-aliased: pixels on the edge get a blend of inside and outside colours,
    which is what makes the corners look smooth instead of jagged.
    """

    SHADOW_DARKNESS = 0.13  # how black the shadow is at its darkest (0 = invisible, 1 = black)

    def __init__(self, width, height, radius, fill, background, border, shadow):
        self.width, self.height = width, height
        self.fill, self.background, self.border = fill, background, border
        self.shadow = shadow  # pixels kept free on every side for the shadow
        self.radius = max(0, min(radius, (width - 2 * shadow) // 2, (height - 2 * shadow) // 2))
        self.shadow_drop = shadow // 4  # light comes from above, so the shadow sits a bit lower
        self.border_width = max(1, theme.px(1)) if border else 0
        self.half_width = (width - 2 * shadow) / 2.0  # of the rectangle itself, without the shadow area
        self.half_height = (height - 2 * shadow) / 2.0

    def distance_outside(self, x, y, moved_down=0.0):
        """Distance from the point to the rectangle's edge; negative when inside."""
        # This is a well known formula (the "signed distance" of a rounded box): measure how far
        # the point is from the centre, minus the part of the box that is straight (not rounded).
        from_center_x = abs(x - self.shadow - self.half_width) - (self.half_width - self.radius)
        from_center_y = abs(y - self.shadow - self.half_height - moved_down) - (self.half_height - self.radius)
        corner = math.hypot(max(from_center_x, 0), max(from_center_y, 0))
        return corner + min(max(from_center_x, from_center_y), 0) - self.radius

    def pixel_color(self, x, y):
        distance = self.distance_outside(x, y)
        behind = self._color_behind(x, y)
        if distance >= 0.5:  # completely outside the rectangle
            return behind
        inside = self.fill
        if self.border_width:  # near the edge the colour turns into the border colour
            inside = theme.mix(self.border, self.fill, -distance - self.border_width + 0.5)
        return theme.mix(behind, inside, _coverage(distance))

    def _color_behind(self, x, y):
        """The background colour, darkened where the soft shadow falls."""
        if not self.shadow:
            return self.background
        shadow_distance = max(0.0, self.distance_outside(x, y, self.shadow_drop))
        if shadow_distance >= self.shadow:
            return self.background
        darkness = self.SHADOW_DARKNESS * (1 - shadow_distance / self.shadow) ** 2  # fades with distance
        return theme.mix(self.background, "#000000", darkness)

    def paint(self) -> tk.PhotoImage:
        width, height = self.width, self.height
        image = tk.PhotoImage(width=width, height=height)

        # Calculating every pixel would be slow. Only the corners need it: along a straight
        # side all pixels in a row (or column) are the same, and the middle is one colour.
        corner_size = self.shadow + self.radius + self.shadow_drop + self.border_width + 1
        corner_width = min(width // 2, corner_size)
        corner_height = min(height // 2, corner_size)
        has_middle_x = width > 2 * corner_width
        has_middle_y = height > 2 * corner_height

        # `image.put(colour, to=(left, top, right, bottom))` fills an area with one colour.
        if has_middle_x and has_middle_y:
            image.put(self.fill, to=(corner_width, corner_height, width - corner_width, height - corner_height))
        if has_middle_x:  # the top and bottom sides: one colour per row
            for y in list(range(corner_height)) + list(range(height - corner_height, height)):
                color = self.pixel_color(width / 2.0, y + 0.5)  # + 0.5 = the centre of the pixel
                image.put(color, to=(corner_width, y, width - corner_width, y + 1))
        if has_middle_y:  # the left and right sides: one colour per column
            for x in list(range(corner_width)) + list(range(width - corner_width, width)):
                color = self.pixel_color(x + 0.5, height / 2.0)
                image.put(color, to=(x, corner_height, x + 1, height - corner_height))
        for top in (0, height - corner_height):  # the four corners, pixel by pixel
            for left in (0, width - corner_width):
                self._paint_corner(image, left, top, corner_width, corner_height)
        return image

    def _paint_corner(self, image, left, top, corner_width, corner_height) -> None:
        rows = []
        for y in range(top, top + corner_height):
            colors = [self.pixel_color(x + 0.5, y + 0.5) for x in range(left, left + corner_width)]
            rows.append("{" + " ".join(colors) + "}")  # Tk's format for a row of pixels
        image.put(" ".join(rows), to=(left, top))


def rounded_rectangle(width: int, height: int, radius: int, fill: str, background: str,
                      border: str | None = None, shadow: int = 0) -> tk.PhotoImage:
    """An image of exactly width x height pixels containing a rounded rectangle.

    background - the colour of whatever is behind it (images here have no transparency)
    shadow     - this many pixels on every side are kept free for a soft shadow
    """
    width, height = max(2, int(width)), max(2, int(height))
    key = ("rectangle", width, height, radius, fill, background, border, shadow)
    if key not in _cache:  # drawing is slow, so every picture is made only once
        if len(_cache) > MAX_CACHED_IMAGES:
            _cache.clear()
        _cache[key] = _RoundedRectanglePainter(width, height, radius, fill, background, border, shadow).paint()
    return _cache[key]


# Icons are drawn on a 20 x 20 grid. Each icon is a list of parts:
#   ("line", x1, y1, x2, y2, ...)  connected straight strokes through those points
#   ("ring", x, y, radius)         an empty circle
#   ("dot", x, y, radius)          a filled circle
ICONS = {
    "select": [("line", 5, 3, 5, 15.5, 8.4, 12.4, 11, 17.4, 13.3, 16.2, 10.8, 11.4, 15.4, 11.2, 5, 3)],
    "hand": [("line", 10, 2.5, 10, 17.5), ("line", 2.5, 10, 17.5, 10), ("line", 7.8, 4.7, 10, 2.5, 12.2, 4.7),
             ("line", 7.8, 15.3, 10, 17.5, 12.2, 15.3), ("line", 4.7, 7.8, 2.5, 10, 4.7, 12.2),
             ("line", 15.3, 7.8, 17.5, 10, 15.3, 12.2)],
    "text": [("line", 4, 6, 4, 4, 16, 4, 16, 6), ("line", 10, 4, 10, 16), ("line", 7.5, 16, 12.5, 16)],
    "sticky": [("line", 3.5, 3.5, 16.5, 3.5, 16.5, 11.5, 11.5, 16.5, 3.5, 16.5, 3.5, 3.5),
               ("line", 16.5, 11.5, 11.5, 11.5, 11.5, 16.5)],
    "rect": [("line", 3, 5, 17, 5, 17, 15, 3, 15, 3, 5)],
    "circle": [("ring", 10, 10, 7)],
    "line": [("line", 4.5, 15.5, 15.5, 4.5), ("dot", 4.5, 15.5, 1.8), ("dot", 15.5, 4.5, 1.8)],
    "undo": [("line", 7.5, 4, 3.5, 8, 7.5, 12),
             ("line", 3.5, 8, 12.5, 8, 15.3, 9.2, 16.5, 12, 15.3, 14.8, 12.5, 16, 9, 16)],
    "redo": [("line", 12.5, 4, 16.5, 8, 12.5, 12),
             ("line", 16.5, 8, 7.5, 8, 4.7, 9.2, 3.5, 12, 4.7, 14.8, 7.5, 16, 11, 16)],
    "trash": [("line", 3.5, 5.5, 16.5, 5.5), ("line", 7.5, 5.5, 7.5, 3, 12.5, 3, 12.5, 5.5),
              ("line", 5, 5.5, 6, 17, 14, 17, 15, 5.5), ("line", 8.5, 8.5, 8.5, 14),
              ("line", 11.5, 8.5, 11.5, 14)],
    "copy": [("line", 7, 7, 16.5, 7, 16.5, 16.5, 7, 16.5, 7, 7), ("line", 4, 13, 3.5, 13, 3.5, 3.5, 13, 3.5, 13, 4)],
    "back": [("line", 9, 4.5, 3.5, 10, 9, 15.5), ("line", 3.5, 10, 17, 10)],
    "plus": [("line", 10, 4, 10, 16), ("line", 4, 10, 16, 10)],
    "minus": [("line", 4, 10, 16, 10)],
    "close": [("line", 5, 5, 15, 15), ("line", 15, 5, 5, 15)],
    "spark": [("line", 9, 3, 10.8, 8.2, 16, 10, 10.8, 11.8, 9, 17, 7.2, 11.8, 2, 10, 7.2, 8.2, 9, 3),
              ("line", 15.5, 2.5, 15.5, 6.5), ("line", 13.5, 4.5, 17.5, 4.5)],
    "user_plus": [("ring", 8, 6.5, 3.2), ("line", 2.5, 17, 3.5, 13.5, 6, 12, 10, 12, 12.5, 13.5, 13.5, 17),
                  ("line", 16, 6, 16, 12), ("line", 13, 9, 19, 9)],
    "more": [("dot", 4, 10, 1.7), ("dot", 10, 10, 1.7), ("dot", 16, 10, 1.7)],
    "pen": [("line", 4, 16, 4.8, 12.4, 13.2, 4, 16, 6.8, 7.6, 15.2, 4, 16), ("line", 11.2, 6, 14, 8.8)],
    "eraser": [("line", 4, 12.5, 11, 5.5, 16.5, 11, 10, 17, 6.5, 17, 4, 12.5), ("line", 7.5, 9, 13.5, 15),
               ("line", 10, 17, 17, 17)],
    "fill": [("line", 3.5, 11, 9.5, 4.5, 15.5, 10.5, 10, 16.5, 3.5, 11), ("line", 7, 4, 10.5, 1.5),
             ("line", 17, 13, 17, 13.2), ("line", 17, 13, 15.8, 15.2, 17, 17, 18.2, 15.2, 17, 13)],
    "folder": [("line", 2.5, 6, 2.5, 16, 17.5, 16, 17.5, 7.5, 9.5, 7.5, 8, 5, 2.5, 5, 2.5, 6)],
    "grid": [("line", 3, 3, 8.5, 3, 8.5, 8.5, 3, 8.5, 3, 3), ("line", 11.5, 3, 17, 3, 17, 8.5, 11.5, 8.5, 11.5, 3),
             ("line", 3, 11.5, 8.5, 11.5, 8.5, 17, 3, 17, 3, 11.5),
             ("line", 11.5, 11.5, 17, 11.5, 17, 17, 11.5, 17, 11.5, 11.5)],
    "inbox": [("line", 2.5, 11, 5, 4.5, 15, 4.5, 17.5, 11, 17.5, 16, 2.5, 16, 2.5, 11),
              ("line", 2.5, 11, 7, 11, 8, 13, 12, 13, 13, 11, 17.5, 11)],
    "users": [("ring", 7, 7, 3), ("line", 1.5, 17, 2.5, 13.5, 5, 12, 9, 12, 11.5, 13.5, 12.5, 17),
              ("ring", 14, 7.5, 2.4), ("line", 14.2, 12, 16.5, 12.8, 18.5, 15.5)],
    "check": [("line", 4, 10.5, 8.5, 15, 16, 5.5)],
    "fit": [("line", 3, 7, 3, 3, 7, 3), ("line", 13, 3, 17, 3, 17, 7), ("line", 17, 13, 17, 17, 13, 17),
            ("line", 7, 17, 3, 17, 3, 13)],
}


def icon(name: str, size: int, color: str, background: str) -> tk.PhotoImage:
    """The icon called `name`, size x size pixels."""
    key = ("icon", name, size, color, background)
    if key in _cache:
        return _cache[key]

    scale = size / 20.0  # from the 20 x 20 design grid to the wanted size
    half_stroke = max(0.7, 0.78 * scale)
    segments, rings, dots = [], [], []
    for part in ICONS[name]:
        kind, numbers = part[0], [number * scale for number in part[1:]]
        if kind == "line":
            points = list(zip(numbers[0::2], numbers[1::2]))  # pair them up: (x, y), (x, y)...
            segments.extend(zip(points, points[1:]))  # each point joined to the next
        elif kind == "ring":
            rings.append(tuple(numbers))
        else:
            dots.append(tuple(numbers))

    def pixel_color(x, y):
        # Find how far this pixel is from the nearest part of the icon.
        nearest = 1e9
        for (start_x, start_y), (end_x, end_y) in segments:
            line_x, line_y = end_x - start_x, end_y - start_y
            length_squared = (line_x * line_x + line_y * line_y) or 1
            position = max(0.0, min(1.0, ((x - start_x) * line_x + (y - start_y) * line_y) / length_squared))
            distance = math.hypot(x - start_x - position * line_x, y - start_y - position * line_y)
            nearest = min(nearest, distance - half_stroke)
        for center_x, center_y, radius in rings:
            nearest = min(nearest, abs(math.hypot(x - center_x, y - center_y) - radius) - half_stroke)
        for center_x, center_y, radius in dots:
            nearest = min(nearest, math.hypot(x - center_x, y - center_y) - radius)
        return theme.mix(background, color, _coverage(nearest))

    image = tk.PhotoImage(width=size, height=size)
    rows = []
    for y in range(size):
        rows.append("{" + " ".join(pixel_color(x + 0.5, y + 0.5) for x in range(size)) + "}")
    image.put(" ".join(rows))
    _cache[key] = image
    return image


def dot_grid(width: int, height: int, spacing: int) -> tk.PhotoImage:
    """The dotted board background: one image a little bigger than the window.

    When the user pans we simply slide this image, by less than one `spacing`, which
    looks the same as moving thousands of separate dots and is far faster.
    """
    full_width, full_height = width + 2 * spacing, height + 2 * spacing
    image = tk.PhotoImage(width=full_width, height=full_height)
    image.put(theme.CANVAS, to=(0, 0, full_width, full_height))
    dot_size = max(2, theme.px(2))

    one_row = tk.PhotoImage(width=full_width, height=dot_size)  # one row of dots, then copied downwards
    one_row.put(theme.CANVAS, to=(0, 0, full_width, dot_size))
    for x in range(0, full_width - dot_size, spacing):
        one_row.put(theme.GRID, to=(x, 0, x + dot_size, dot_size))
    for y in range(0, full_height - dot_size, spacing):
        image.tk.call(image, "copy", one_row, "-to", 0, y)
    return image


def clip_to_rounded_corners(widget: tk.Misc, width: int, height: int, radius: int) -> None:
    """Cut the widget's corners off so that whatever is behind shows through them.

    This asks Windows to do it. On other systems the widget keeps square corners.
    """
    if sys.platform != "win32":
        return
    import ctypes
    gdi, user = ctypes.windll.gdi32, ctypes.windll.user32
    # Describe the argument types, so 64-bit values are not cut short.
    gdi.CreateRoundRectRgn.restype = ctypes.c_void_p
    user.SetWindowRgn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
    region = gdi.CreateRoundRectRgn(0, 0, width + 1, height + 1, 2 * radius, 2 * radius)
    user.SetWindowRgn(widget.winfo_id(), region, True)  # Windows now owns `region`
