"""Animations.

Tkinter has no built-in animation, so we redraw something many times, a little further
along each time. An "easing curve" decides how fast it moves at each moment. Ours start
fast and slow down at the end, which feels responsive.
"""
from __future__ import annotations

import time
import tkinter as tk

from client.ui import theme

FRAME_MS = 12  # milliseconds between two redraws (about 80 per second)


def cubic_bezier(x1, y1, x2, y2):
    """Make an easing function, using the same four numbers as CSS `cubic-bezier`.

    The returned function takes how much TIME has passed (0 to 1) and returns how far
    the MOVEMENT should be (0 to 1). You can design curves at https://easings.co
    """
    def point_on_curve(first_control, second_control, t):
        return 3 * first_control * t * (1 - t) ** 2 + 3 * second_control * t * t * (1 - t) + t ** 3

    def ease(time_passed):
        # The curve is described by a hidden variable t. Find the t that matches this
        # moment in time by halving the range again and again (a "binary search").
        low, high = 0.0, 1.0
        for _ in range(18):
            middle = (low + high) / 2
            if point_on_curve(x1, x2, middle) < time_passed:
                low = middle
            else:
                high = middle
        return point_on_curve(y1, y2, (low + high) / 2)

    return ease


EASE_OUT = cubic_bezier(0.23, 1, 0.32, 1)  # for things appearing
EASE_DRAWER = cubic_bezier(0.32, 0.72, 0, 1)  # for side panels sliding


class Animation:
    """One animation that can be cancelled.

    `step(progress)` is called repeatedly with progress going from 0 to 1.
    It starts as soon as it is created. With animations turned off it jumps to the end.
    """

    def __init__(self, widget: tk.Misc, duration_ms: int, step, ease=EASE_OUT, when_done=None):
        self._widget = widget
        self._duration_ms = duration_ms
        self._step = step
        self._ease = ease
        self._when_done = when_done
        self._next_frame = None  # Tk's id of the scheduled next redraw
        self._started_at = time.perf_counter()

        if theme.REDUCED_MOTION or duration_ms <= 0:
            self._finish()
        else:
            self._draw_frame()

    def _draw_frame(self) -> None:
        elapsed_ms = (time.perf_counter() - self._started_at) * 1000
        time_passed = elapsed_ms / self._duration_ms
        if time_passed >= 1:
            self._finish()
            return
        try:
            self._step(self._ease(time_passed))
            self._next_frame = self._widget.after(FRAME_MS, self._draw_frame)
        except tk.TclError:  # the widget was closed in the middle of the animation
            self._next_frame = None

    def _finish(self) -> None:
        self._next_frame = None
        try:
            self._step(1.0)
            if self._when_done:
                self._when_done()
        except tk.TclError:
            pass

    def cancel(self) -> None:
        if self._next_frame:
            try:
                self._widget.after_cancel(self._next_frame)
            except tk.TclError:
                pass
            self._next_frame = None
