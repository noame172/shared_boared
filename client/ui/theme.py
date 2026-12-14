"""The look of the app: colours, fonts and screen scaling.

Change a value here and it changes everywhere.
"""
from __future__ import annotations

import os
import sys
import tkinter as tk
from tkinter import font as tkfont
from typing import NamedTuple

# ---- colours (written as #rrggbb) --------------------------------------------------------------
CANVAS = "#f5f5f2"  # background behind everything
GRID = "#d3d3cd"  # the dots on the board
SURFACE = "#ffffff"  # cards, toolbars and dialogs
SUNKEN = "#f1f1ee"  # slightly darker areas inside a surface
HOVER = "#ecece8"
BORDER = "#e3e2dd"
EDGE = "#cfcec8"  # outline of panels that float over the board without a shadow
TEXT = "#1b1c1f"
TEXT_MUTED = "#686b72"
TEXT_FAINT = "#a1a3a8"
ACCENT = "#3158e0"  # the blue of main buttons and selections
ACCENT_HOVER = "#2748c4"
ACCENT_SOFT = "#e9eefc"
DANGER = "#c4372f"
SUCCESS = "#22844b"
TOAST = "#202226"  # the dark pop-up messages and tooltips


class Swatch(NamedTuple):
    """One of the colour choices in the toolbar."""
    fill: str  # light, used to fill sticky notes and shapes
    ink: str  # dark, used for text and lines (the light colour would be unreadable)


SWATCHES = [
    Swatch("#ffe680", "#8a6200"),  # yellow
    Swatch("#ffb4a8", "#c4372f"),  # red
    Swatch("#c3ecac", "#2c7a3f"),  # green
    Swatch("#b9d2ff", "#2a52c9"),  # blue
    Swatch("#e3c6fb", "#7b3fb0"),  # purple
    Swatch("#e4e4df", "#24262b"),  # grey
]

PERSON_COLORS = ["#c2491d", "#2c7a3f", "#6f3aa8", "#0d7280", "#a8620a", "#a82a5f"]


def person_color(username: str) -> str:
    """A colour for each user. The same name always gets the same colour."""
    number = sum(ord(character) for character in username)  # ord = the character's number
    return PERSON_COLORS[number % len(PERSON_COLORS)]


def mix(first: str, second: str, amount: float) -> str:
    """Blend two colours. amount 0 gives `first`, 1 gives `second`, 0.5 is half way."""
    amount = max(0.0, min(1.0, amount))
    blended = []
    for start in (1, 3, 5):  # where red, green and blue begin in "#rrggbb"
        a = int(first[start:start + 2], 16)  # 16: the text is a hexadecimal number
        b = int(second[start:start + 2], 16)
        blended.append(round(a + (b - a) * amount))
    return "#%02x%02x%02x" % tuple(blended)


# ---- scaling and fonts --------------------------------------------------------------------------
# These are filled in by init(), once the window exists.
UI_SCALE = 1.0  # 1.5 when Windows display scaling is 150%
FAMILY = "TkDefaultFont"  # font for normal text
TITLE_FAMILY = "TkDefaultFont"  # font for large text
MONOSPACE = "TkFixedFont"  # every letter the same width; used for invite codes
REDUCED_MOTION = False  # True = no animations


def enable_dpi_awareness() -> None:
    """Tell Windows we handle screen scaling ourselves, otherwise the app looks blurry.

    Must be called before the first window is created.
    """
    if sys.platform != "win32":
        return
    import ctypes  # lets Python call Windows functions directly
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass  # very old Windows: live with the blur


def _user_prefers_no_animations() -> bool:
    if os.environ.get("BOARD_REDUCE_MOTION"):
        return True
    if sys.platform == "win32":
        import ctypes
        animations_enabled = ctypes.c_int(1)
        get_animation_setting = 0x1042  # Windows' number for "are animations turned on?"
        ctypes.windll.user32.SystemParametersInfoW(get_animation_setting, 0,
                                                   ctypes.byref(animations_enabled), 0)
        return not animations_enabled.value
    return False


def init(window: tk.Misc) -> None:
    """Read the screen scaling, pick the fonts and check the animation setting."""
    global UI_SCALE, FAMILY, TITLE_FAMILY, MONOSPACE, REDUCED_MOTION
    pixels_per_inch = window.winfo_fpixels("1i")
    UI_SCALE = max(1.0, pixels_per_inch / 96.0)  # 96 pixels per inch means 100%
    installed = set(tkfont.families(window))

    def first_installed(*names):
        return next((name for name in names if name in installed), "TkDefaultFont")

    FAMILY = first_installed("Segoe UI Variable Text", "Segoe UI", "Helvetica", "Arial")
    TITLE_FAMILY = first_installed("Segoe UI Variable Display", "Segoe UI", "Helvetica", "Arial")
    MONOSPACE = first_installed("Cascadia Mono", "Consolas", "Courier New")
    REDUCED_MOTION = _user_prefers_no_animations()


def px(size: float) -> int:
    """Convert a size designed at 100% into real pixels on this screen."""
    return int(round(size * UI_SCALE))


def font(size: float = 13, weight: str = "normal") -> tuple:
    """A Tk font. `weight` is "normal", "semibold" or "bold".

    Tk reads a NEGATIVE size as "pixels", which keeps text in step with px().
    """
    family = TITLE_FAMILY if size >= 18 else FAMILY
    if weight == "semibold":
        # "Semibold" is its own font name on Windows; elsewhere fall back to bold.
        if family.startswith("Segoe UI"):
            return ("Segoe UI Semibold", -px(size))
        weight = "bold"
    return (family, -px(size), weight)
