"""Pictures on the board: pasting a screenshot with Ctrl+V, and showing pictures.

How a picture travels:
  1. Ctrl+V: we read the picture from the Windows clipboard and shrink it until it is small enough.
  2. We upload it to the server ("upload_image"). The server saves the file and gives it an id.
  3. We add a board object of kind "image" whose `content` is that id. Only the id is sent to
     everybody, never the picture, so the board stays light to load.
  4. A computer that shows an "image" object it has not got yet downloads the file ("get_image").

Reading the clipboard uses only Windows' own functions (through `ctypes`) and Tk's own PNG
support, so no extra library has to be installed.
"""
from __future__ import annotations

import base64
import ctypes
import math
import struct
import sys
import time
import tkinter as tk
import zlib
from fractions import Fraction
from typing import Optional

from common.models import MAX_IMAGE_BYTES  # the same limit the server enforces

CF_DIB = 8  # Windows' name for "a picture without a file header" on the clipboard
MAX_PICTURE_WIDTH = 900  # pixels; bigger pictures are shrunk before upload
SHOWN_WIDTH = 480  # a new picture is placed on the board at most this wide (board units)
SMALLEST_PICTURE_WIDTH = 60  # we stop shrinking here and give up
MAX_ZOOMED_COPIES = 60  # how many resized copies of pictures to keep in memory
MAX_ZOOM_STEP = 6  # the biggest whole-number zoom factor Tk is asked for
CLIPBOARD_OPEN_TRIES = 10  # another program may hold the clipboard for a moment


class PictureError(Exception):
    """Something the user should be told in plain words."""


# ---- reading the clipboard -------------------------------------------------------------------
def read_clipboard_png() -> Optional[bytes]:
    """The picture on the Windows clipboard as PNG bytes, or None if there is no picture."""
    if sys.platform != "win32":
        return None
    dib = _read_clipboard_dib()
    return _dib_to_png(dib) if dib else None


def _declare_windows_function_types(user32, kernel32) -> None:
    """Tell `ctypes` what the Windows functions take and return.

    Without this, ctypes assumes every value is a 32-bit number, and a 64-bit memory address
    would be cut in half and crash the program.
    """
    from ctypes import wintypes
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalSize.argtypes = [wintypes.HANDLE]
    kernel32.GlobalSize.restype = ctypes.c_size_t


def _read_clipboard_dib() -> Optional[bytes]:
    """The raw bytes of the clipboard's picture (Windows calls this format a "DIB"), or None.

    The steps are the standard Windows ones: open the clipboard, ask for the data, "lock" the
    memory it lives in so we can read it, copy it, then unlock and close everything again.
    """
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    _declare_windows_function_types(user32, kernel32)

    for _ in range(CLIPBOARD_OPEN_TRIES):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.03)
    else:
        raise PictureError("The clipboard is busy. Try again.")
    try:  # whatever happens, the clipboard must be closed again, or other programs cannot use it
        if not user32.IsClipboardFormatAvailable(CF_DIB):
            return None
        handle = user32.GetClipboardData(CF_DIB)
        if not handle:
            return None
        size = kernel32.GlobalSize(handle)
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return None
        try:
            return ctypes.string_at(pointer, size)  # copy the bytes out before unlocking
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def _dib_to_png(dib: bytes) -> bytes:
    """Turn Windows' raw bitmap (a "DIB") into a PNG file.

    A DIB is a small header followed by the pixels: blue, green, red (and for 32-bit a
    fourth unused/alpha byte) for each pixel, usually with the bottom row first.
    """
    header_size, width, height, _planes, bits_per_pixel, compression = struct.unpack_from("<IiiHHI", dib)
    if compression not in (0, 3) or bits_per_pixel not in (24, 32) or width <= 0 or height == 0:
        raise PictureError("This kind of picture is not supported. Try a normal screenshot.")
    bottom_row_first = height > 0
    height = abs(height)
    pixel_start = header_size + (12 if compression == 3 and header_size == 40 else 0)  # colour masks
    bytes_per_pixel = bits_per_pixel // 8
    row_length = (width * bits_per_pixel + 31) // 32 * 4  # every row is padded to a multiple of 4 bytes
    if len(dib) < pixel_start + row_length * height:
        raise PictureError("The picture on the clipboard is damaged.")

    rows = []
    for row_number in range(height):
        source_row = row_number if not bottom_row_first else height - 1 - row_number
        start = pixel_start + source_row * row_length
        row = dib[start:start + width * bytes_per_pixel]
        red_green_blue = bytearray(width * 3)
        # Slices with a step pick every 3rd or 4th byte: this reorders the colours of a whole
        # row at once, which is far faster than looking at one pixel at a time.
        red_green_blue[0::3] = row[2::bytes_per_pixel]
        red_green_blue[1::3] = row[1::bytes_per_pixel]
        red_green_blue[2::3] = row[0::bytes_per_pixel]
        rows.append(b"\x00" + bytes(red_green_blue))  # the leading 0 means "no PNG row filter"
    return _make_png(width, height, b"".join(rows))


def _make_png(width: int, height: int, filtered_rows: bytes) -> bytes:
    def chunk(name: bytes, data: bytes) -> bytes:
        body = name + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # 8 bits per colour, RGB
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(filtered_rows, 6)) + chunk(b"IEND", b""))


def png_size(png: bytes) -> tuple:
    """(width, height) of a PNG file; they are stored at fixed places in its header."""
    return struct.unpack(">II", png[16:24])


# ---- shrinking -----------------------------------------------------------------------------
def shrink_png(window: tk.Misc, png: bytes) -> bytes:
    """Make the picture narrower until the file is small enough to upload.

    Tk can load a PNG and keep only every Nth pixel (`subsample`), which is all we need.
    """
    photo = tk.PhotoImage(master=window, data=base64.b64encode(png))
    width = photo.width()
    factor = max(1, math.ceil(width / MAX_PICTURE_WIDTH))
    while True:
        smaller = photo.subsample(factor) if factor > 1 else photo
        data = _photo_to_png(window, smaller)
        if len(data) <= MAX_IMAGE_BYTES:
            return data
        if width // (factor + 1) < SMALLEST_PICTURE_WIDTH:
            raise PictureError("This picture is too detailed to share. Try a smaller area.")
        factor += 1


def _photo_to_png(window: tk.Misc, photo: tk.PhotoImage) -> bytes:
    result = window.tk.call(str(photo), "data", "-format", "png")
    if isinstance(result, str):  # Tcl bytes sometimes arrive as text, one character per byte
        result = result.encode("latin-1")
    return bytes(result)


# ---- showing pictures -------------------------------------------------------------------------------
class PictureCache:
    """The pictures this board screen has, and the resized copies used for drawing."""

    def __init__(self, board):
        self.board = board
        self._originals: dict = {}  # picture id -> tk.PhotoImage
        self._resized: dict = {}  # (id, widths, heights) -> tk.PhotoImage
        self._asked_for: set = set()  # ids we already requested from the server

    def has(self, picture_id: str) -> bool:
        return picture_id in self._originals

    def add(self, picture_id: str, png: bytes) -> None:
        self._originals[picture_id] = tk.PhotoImage(master=self.board, data=base64.b64encode(png))

    def request_if_missing(self, picture_id: str) -> None:
        """Download a picture we have not got (once), then redraw the board."""
        if picture_id in self._originals or picture_id in self._asked_for:
            return
        self._asked_for.add(picture_id)

        def on_response(response):
            if not response["ok"] or not self.board.winfo_exists():
                return
            self.add(picture_id, base64.b64decode(response["data"]))
            self.board.redraw_all()

        self.board.app.network.request("get_image", on_response, image_id=picture_id)

    def image_for_size(self, picture_id: str, screen_width: float, screen_height: float):
        """The picture stretched to the given size on screen, or None if we do not have it yet.

        Tk can only enlarge or shrink by whole-number fractions (zoom by a, keep every b-th
        pixel), so we pick the fractions closest to the size we need.
        """
        original = self._originals.get(picture_id)
        if original is None:
            return None
        zoom_x, keep_x = self._fraction(screen_width / original.width())
        zoom_y, keep_y = self._fraction(screen_height / original.height())
        key = (picture_id, zoom_x, keep_x, zoom_y, keep_y)
        if key not in self._resized:
            if len(self._resized) >= MAX_ZOOMED_COPIES:
                self._resized.clear()  # simple and safe: they are cheap to make again
            image = original
            if (zoom_x, zoom_y) != (1, 1):
                image = image.zoom(zoom_x, zoom_y)
            if (keep_x, keep_y) != (1, 1):
                image = image.subsample(keep_x, keep_y)
            self._resized[key] = image
        return self._resized[key]

    @staticmethod
    def _fraction(ratio: float) -> tuple:
        """(zoom, keep) whole numbers with zoom / keep close to `ratio`."""
        ratio = min(max(ratio, 1 / 12), MAX_ZOOM_STEP)
        fraction = Fraction(ratio).limit_denominator(12)
        return max(1, fraction.numerator), max(1, fraction.denominator)


# ---- pasting ------------------------------------------------------------------------------------
def paste_picture(board) -> None:
    """Ctrl+V: put the clipboard's picture on the board, in the middle of what you see."""
    try:
        png = read_clipboard_png()
        if png is None:
            board.app.notify("There is no picture on the clipboard")
            return
        png = shrink_png(board, png)
    except PictureError as error:
        board.app.show_error(str(error))
        return

    picture_width, picture_height = png_size(png)

    def on_uploaded(response):
        if not response["ok"]:
            board.app.show_error(response["error"])
            return
        picture_id = response["image_id"]
        board.pictures.add(picture_id, png)  # we already have it: no need to download it again
        shown_scale = min(1.0, SHOWN_WIDTH / picture_width)
        width, height = picture_width * shown_scale, picture_height * shown_scale
        center_x, center_y = board.camera.to_board(board.canvas.winfo_width() / 2, board.canvas.winfo_height() / 2)
        fields = {"x": center_x - width / 2, "y": center_y - height / 2, "w": width, "h": height,
                  "color": "#ffffff", "content": picture_id}
        board.actions.create([("image", fields)])

    board.app.network.request("upload_image", on_uploaded, data=base64.b64encode(png).decode("ascii"))
