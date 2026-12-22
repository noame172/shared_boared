"""Tests for pasted pictures (no window needed):  python -m unittest discover tests"""
import struct
import unittest
import zlib

from client.ui.board.pictures import PictureCache, PictureError, _dib_to_png, png_size
from common.models import BoardObject, ValidationError


def read_png_pixels(png: bytes) -> list:
    """Decode the simple PNGs made by `_dib_to_png` (8-bit RGB, no row filters) into rows of (r, g, b)."""
    width, height = png_size(png)
    position, compressed = 8, b""
    while position < len(png):
        length, name = struct.unpack(">I4s", png[position:position + 8])
        if name == b"IDAT":
            compressed += png[position + 8:position + 8 + length]
        position += 12 + length
    raw = zlib.decompress(compressed)
    rows = []
    for row_number in range(height):
        row = raw[row_number * (1 + 3 * width) + 1:(row_number + 1) * (1 + 3 * width)]
        rows.append([tuple(row[i:i + 3]) for i in range(0, len(row), 3)])
    return rows


def make_dib(bits_per_pixel: int, top_down: bool = False) -> bytes:
    """A 2x2 picture: top row red, green; bottom row blue, white. Stored as Windows stores it."""
    pixels = {(0, 0): (255, 0, 0), (1, 0): (0, 255, 0), (0, 1): (0, 0, 255), (1, 1): (255, 255, 255)}
    bytes_per_pixel = bits_per_pixel // 8
    row_length = (2 * bits_per_pixel + 31) // 32 * 4
    rows = []
    for y in range(2):
        row = b"".join(bytes([b, g, r] + [0] * (bytes_per_pixel - 3)) for r, g, b in (pixels[(x, y)] for x in range(2)))
        rows.append(row.ljust(row_length, b"\x00"))  # rows are padded to a multiple of 4 bytes
    height = -2 if top_down else 2
    if not top_down:
        rows.reverse()  # normally the bottom row comes first
    header = struct.pack("<IiiHHIIiiII", 40, 2, height, 1, bits_per_pixel, 0, 0, 0, 0, 0, 0)
    return header + b"".join(rows)


class ClipboardPicture(unittest.TestCase):
    RED, GREEN, BLUE, WHITE = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)

    def test_all_kinds_of_bitmap_give_the_same_picture(self):
        for bits, top_down in ((24, False), (32, False), (32, True)):
            with self.subTest(bits=bits, top_down=top_down):
                rows = read_png_pixels(_dib_to_png(make_dib(bits, top_down)))
                self.assertEqual(rows, [[self.RED, self.GREEN], [self.BLUE, self.WHITE]])

    def test_unsupported_bitmaps_give_a_clear_error(self):
        header = struct.pack("<IiiHHIIiiII", 40, 2, 2, 1, 8, 0, 0, 0, 0, 0, 0)  # 8 bits per pixel needs a palette
        with self.assertRaises(PictureError):
            _dib_to_png(header + bytes(16))

    def test_a_cut_off_bitmap_is_refused(self):
        with self.assertRaises(PictureError):
            _dib_to_png(make_dib(24)[:-5])


class PictureObjects(unittest.TestCase):
    def test_a_picture_needs_an_id_not_data(self):
        good = {"x": 0, "y": 0, "w": 100, "h": 50, "content": "a" * 32}
        self.assertEqual(BoardObject.create("image", good, "dana").content, "a" * 32)
        for bad in ("", "short", "G" * 32, "a" * 33, "a" * 31 + "!"):
            with self.subTest(content=bad):
                with self.assertRaises(ValidationError):
                    BoardObject.create("image", dict(good, content=bad), "dana")


class ResizingForTheScreen(unittest.TestCase):
    def test_fractions_stay_close_to_the_wanted_size(self):
        for ratio in (0.5, 1.0, 1.5, 0.33, 2.2, 0.2):
            zoom, keep = PictureCache._fraction(ratio)
            self.assertLess(abs(zoom / keep - ratio) / ratio, 0.1)

    def test_extreme_sizes_are_limited(self):
        zoom, keep = PictureCache._fraction(100)
        self.assertLessEqual(zoom / keep, 6)
        zoom, keep = PictureCache._fraction(0.0001)
        self.assertGreaterEqual(zoom / keep, 1 / 13)


if __name__ == "__main__":
    unittest.main()
