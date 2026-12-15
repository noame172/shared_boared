"""Tests for freehand drawing (no window needed):  python -m unittest discover tests"""
import unittest

from client.ui.board.geometry import object_at, stroke_at, stroke_points
from client.ui.board.pen import keep_if_far_enough, stroke_fields, thin_to_limit
from common.models import MAX_STROKE_POINTS, ValidationError, format_stroke, parse_stroke, stroke_is_filled


def make_stroke(x=100, y=100, points=((0, 0), (50, 0)), pen_width=4, object_id="s", created=1.0):
    return {"id": object_id, "kind": "stroke", "x": x, "y": y, "w": 50, "h": 1, "created": created,
            "content": format_stroke(pen_width, points)}


class SavedFormat(unittest.TestCase):
    def test_writing_then_reading_gives_the_same_points(self):
        text = format_stroke(4, [(0, 0), (10, 5), (20, 2)])
        self.assertEqual(text, "4|0,0;10,5;20,2")
        self.assertEqual(parse_stroke(text), (4.0, [(0.0, 0.0), (10.0, 5.0), (20.0, 2.0)]))

    def test_damaged_text_is_refused(self):
        for bad_text in ("", "0,0;3,3", "4|", "4|a,b", "4|1,2,3", "0|1,1", "99|1,1", "4|1e99,1"):
            with self.subTest(bad_text=bad_text):
                with self.assertRaises(ValidationError):
                    parse_stroke(bad_text)

    def test_too_many_points_are_refused(self):
        with self.assertRaises(ValidationError):
            parse_stroke("4|" + ";".join(["1,1"] * (MAX_STROKE_POINTS + 1)))


class FilledShapes(unittest.TestCase):
    SQUARE = [(0, 0), (100, 0), (100, 100), (0, 100)]

    def test_the_filled_flag_is_saved_and_the_points_still_read_back(self):
        text = format_stroke(4, self.SQUARE, filled=True)
        self.assertEqual(text, "4f|0,0;100,0;100,100;0,100")
        self.assertTrue(stroke_is_filled(text))
        self.assertEqual(parse_stroke(text)[0], 4.0)
        self.assertFalse(stroke_is_filled(format_stroke(4, self.SQUARE)))

    def test_clicking_inside_selects_a_filled_shape_but_not_an_empty_outline(self):
        filled = make_stroke(points=self.SQUARE)
        filled["content"] = format_stroke(4, self.SQUARE, filled=True)
        outline = make_stroke(points=self.SQUARE)
        self.assertEqual(object_at([filled], 150, 150), "s")  # the middle of the square
        self.assertIsNone(object_at([outline], 150, 150))
        self.assertIsNone(object_at([filled], 300, 150))  # outside


class ClickingOnAStroke(unittest.TestCase):
    def test_points_are_measured_from_the_corner(self):
        width, points = stroke_points(make_stroke(x=100, y=100, points=[(0, 0), (50, 0)]))
        self.assertEqual((width, points), (4.0, [(100.0, 100.0), (150.0, 100.0)]))

    def test_only_the_line_itself_is_hit_not_the_box_around_it(self):
        line = make_stroke(points=[(0, 0), (50, 50)])  # a diagonal, so the box has empty corners
        self.assertEqual(object_at([line], 125, 125), "s")
        self.assertIsNone(object_at([line], 150, 100))  # inside the box, far from the line

    def test_a_single_dot_can_be_hit(self):
        dot = make_stroke(points=[(0, 0)])
        self.assertEqual(object_at([dot], 101, 101), "s")
        self.assertIsNone(object_at([dot], 120, 120))

    def test_the_eraser_ignores_everything_except_drawings(self):
        box = {"id": "box", "kind": "rect", "x": 0, "y": 0, "w": 500, "h": 500, "created": 2.0}
        self.assertEqual(stroke_at([box, make_stroke()], 120, 100), "s")
        self.assertIsNone(stroke_at([box], 120, 100))


class MakingAStroke(unittest.TestCase):
    def test_points_closer_than_the_gap_are_skipped(self):
        points = []
        added = [keep_if_far_enough(points, (index * 0.5, 0), minimum_gap=2) for index in range(10)]
        self.assertEqual(points, [(0.0, 0), (2.0, 0), (4.0, 0)])
        self.assertTrue(added[0])
        self.assertFalse(added[1])

    def test_a_very_long_stroke_is_thinned_but_keeps_both_ends(self):
        points = [(index, index) for index in range(1000)]
        thinned = thin_to_limit(points)
        self.assertEqual(len(thinned), MAX_STROKE_POINTS)
        self.assertEqual((thinned[0], thinned[-1]), ((0, 0), (999, 999)))

    def test_the_saved_stroke_is_measured_from_its_top_left_corner(self):
        fields = stroke_fields([(110, 120), (130, 150), (120, 100)], 4, "#2a52c9")
        self.assertEqual((fields["x"], fields["y"], fields["w"], fields["h"]), (110, 100, 20, 50))
        self.assertEqual(parse_stroke(fields["content"])[1], [(0, 20), (20, 50), (10, 0)])

    def test_a_dot_still_has_a_size_the_server_accepts(self):
        fields = stroke_fields([(40, 40)], 4, "#2a52c9")
        self.assertGreaterEqual(fields["w"], 1)
        self.assertGreaterEqual(fields["h"], 1)


if __name__ == "__main__":
    unittest.main()
