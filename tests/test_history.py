"""Tests for undo / redo."""
import unittest

from client.ui.board.history import Added, Changed, Deleted, History


class UndoRedo(unittest.TestCase):
    def test_undo_then_redo_returns_the_same_step(self):
        history = History()
        history.remember([Added({"id": "a"})])
        step = history.undo()
        self.assertEqual(step, [Added({"id": "a"})])
        self.assertEqual(history.redo(), step)
        self.assertIsNone(history.redo())

    def test_doing_something_new_forgets_what_could_be_redone(self):
        history = History()
        history.remember([Added({"id": "a"})])
        history.undo()
        history.remember([Added({"id": "b"})])
        self.assertFalse(history.can_redo)

    def test_an_object_recreated_under_a_new_id_is_still_found(self):
        history = History()
        history.remember([Changed("a", {"x": 0}, {"x": 9})])
        history.remember([Deleted({"id": "a"})])
        history.undo()  # the server recreates the object and calls it "z"
        history.replace_id("a", "z")
        self.assertEqual(history.undo(), [Changed("z", {"x": 0}, {"x": 9})])
        self.assertEqual(history.redo(), [Changed("z", {"x": 0}, {"x": 9})])
        self.assertEqual(history.redo(), [Deleted({"id": "z"})])

    def test_a_step_with_no_actions_is_ignored(self):
        history = History()
        history.remember([])
        self.assertFalse(history.can_undo)


if __name__ == "__main__":
    unittest.main()
