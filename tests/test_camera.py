"""Tests for panning and zooming."""
import unittest

from client.ui.board.camera import Camera


class CameraMaths(unittest.TestCase):
    def test_screen_and_board_positions_convert_both_ways(self):
        camera = Camera(ui_scale=1.5)
        camera.pan(40, 10)
        self.assertEqual(camera.to_board(*camera.to_screen(100, 50)), (100, 50))

    def test_zooming_keeps_the_point_under_the_mouse_still(self):
        camera = Camera()
        camera.pan(30, 70)
        before = camera.to_board(400, 300)
        camera.zoom_at(2.0, 400, 300)
        self.assertEqual(camera.to_board(400, 300), before)

    def test_zoom_stays_within_limits(self):
        camera = Camera()
        camera.zoom_at(100, 0, 0)
        self.assertEqual(camera.zoom, 3.0)
        camera.zoom_at(0.001, 0, 0)
        self.assertEqual(camera.zoom, 0.2)


if __name__ == "__main__":
    unittest.main()
