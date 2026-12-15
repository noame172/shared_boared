"""Tests for the words shown under a person's name:  python -m unittest discover tests"""
import unittest

from client.ui.people_list import describe_last_seen

NOW = 1_000_000.0


class LastSeen(unittest.TestCase):
    def test_never_seen(self):
        self.assertEqual(describe_last_seen(None), "Offline")

    def test_each_size_of_time(self):
        self.assertEqual(describe_last_seen(NOW - 20, NOW), "Last seen just now")
        self.assertEqual(describe_last_seen(NOW - 5 * 60, NOW), "Last seen 5 min ago")
        self.assertEqual(describe_last_seen(NOW - 2 * 3600, NOW), "Last seen 2 h ago")
        self.assertEqual(describe_last_seen(NOW - 3 * 86400, NOW), "Last seen 3 d ago")


if __name__ == "__main__":
    unittest.main()
