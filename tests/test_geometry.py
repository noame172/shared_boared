"""Tests for the shape maths (no window needed):  python -m unittest discover tests"""
import unittest

from client.ui.board.geometry import bounding_box, object_at, resized, view_that_shows


def make_object(object_id="a", kind="rect", x=0, y=0, w=100, h=50, created=1.0):
    return {"id": object_id, "kind": kind, "x": x, "y": y, "w": w, "h": h, "created": created}


class BoundingBox(unittest.TestCase):
    def test_line_drawn_up_and_left_still_has_left_before_right(self):
        line = make_object(kind="line", x=100, y=80, w=-60, h=-30)
        self.assertEqual(bounding_box(line), (40, 50, 100, 80))


class ObjectAt(unittest.TestCase):
    def test_newest_of_two_overlapping_objects_wins(self):
        objects = [make_object("new", created=2.0), make_object("old", created=1.0)]
        self.assertEqual(object_at(objects, 10, 10), "new")

    def test_line_is_only_hit_close_to_the_stroke(self):
        objects = [make_object("line", kind="line", w=100, h=100)]
        self.assertEqual(object_at(objects, 52, 49), "line")
        self.assertIsNone(object_at(objects, 90, 10))

    def test_corner_next_to_a_circle_is_a_miss(self):
        self.assertIsNone(object_at([make_object(kind="circle")], 2, 2))


class Resized(unittest.TestCase):
    def test_dragging_top_left_keeps_bottom_right_in_place(self):
        self.assertEqual(resized(make_object(), "nw", 20, 10), {"x": 20, "y": 10, "w": 80, "h": 40})

    def test_cannot_shrink_below_the_minimum(self):
        self.assertEqual(resized(make_object(), "se", -500, -500), {"x": 0, "y": 0, "w": 24, "h": 24})
        self.assertEqual(resized(make_object(), "nw", 500, 500), {"x": 76, "y": 26, "w": 24, "h": 24})

    def test_each_end_of_a_line_moves_on_its_own(self):
        line = make_object(kind="line", w=100, h=0)
        self.assertEqual(resized(line, "start", 10, 5), {"x": 10, "y": 5, "w": 90, "h": -5})
        self.assertEqual(resized(line, "end", 0, 40), {"x": 0, "y": 0, "w": 100, "h": 40})


class ViewThatShows(unittest.TestCase):
    def test_small_content_is_centred_and_not_magnified(self):
        zoom, offset_x, offset_y = view_that_shows([make_object(x=100, y=100, w=200, h=100)], 1000, 600)
        self.assertEqual(zoom, 1.0)
        self.assertEqual((200 * zoom + offset_x, 150 * zoom + offset_y), (500, 300))

    def test_large_content_is_zoomed_out(self):
        zoom, _, _ = view_that_shows([make_object(w=4000, h=100)], 1000, 600)
        self.assertLess(zoom, 0.3)


if __name__ == "__main__":
    unittest.main()
