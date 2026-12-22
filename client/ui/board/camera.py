"""Panning and zooming.

There are two kinds of position:

    BOARD position   - where something is on the endless board. This is what the server stores.
    SCREEN position  - which pixel of the window it is drawn on.

The camera converts between them:   screen = board * scale + offset

`offset` changes when you pan. `scale` changes when you zoom.
"""
from __future__ import annotations

from client.ui.board.geometry import ZOOM_MAX, ZOOM_MIN, view_that_shows


class Camera:
    """Converts between BOARD positions (where an object really is) and SCREEN positions
    (pixels in the window). Panning moves `offset`, zooming changes `zoom`.
    """

    def __init__(self, ui_scale: float = 1.0):
        # ui_scale is the Windows display scaling, e.g. 1.5 when it is set to 150%.
        self.ui_scale = ui_scale
        self.zoom = 1.0  # what the user sees as "100%"
        self.offset_x = 0.0
        self.offset_y = 0.0

    @property
    def scale(self) -> float:
        """How many screen pixels one board unit takes."""
        return self.zoom * self.ui_scale

    def to_screen(self, board_x: float, board_y: float) -> tuple:
        return board_x * self.scale + self.offset_x, board_y * self.scale + self.offset_y

    def to_board(self, screen_x: float, screen_y: float) -> tuple:
        return (screen_x - self.offset_x) / self.scale, (screen_y - self.offset_y) / self.scale

    def pan(self, screen_dx: float, screen_dy: float) -> None:
        self.offset_x += screen_dx
        self.offset_y += screen_dy

    def zoom_at(self, zoom: float, screen_x: float, screen_y: float) -> None:
        """Change the zoom while the point at (screen_x, screen_y) stays where it is."""
        board_x, board_y = self.to_board(screen_x, screen_y)
        self.zoom = max(ZOOM_MIN, min(ZOOM_MAX, zoom))
        # Choose the offset that puts the same board point back on the same pixel.
        self.offset_x = screen_x - board_x * self.scale
        self.offset_y = screen_y - board_y * self.scale

    def show(self, objects, screen_width: float, screen_height: float) -> None:
        """Move and zoom so that all these objects are visible."""
        self.zoom, self.offset_x, self.offset_y = view_that_shows(
            objects, screen_width, screen_height, self.ui_scale)
