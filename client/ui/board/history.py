"""Undo and redo of your own actions (not your teammates').

One user gesture is one "step", and a step is a list of actions. Deleting three notes at
once is one step with three `Deleted` actions, so a single Ctrl+Z brings all three back.

This file only REMEMBERS what happened. Actually reversing it is done in actions.py.
"""
from __future__ import annotations

from dataclasses import dataclass, replace


# `@dataclass` writes the boring parts of a class (__init__, ==) for us.
@dataclass
class Added:
    board_object: dict


@dataclass
class Deleted:
    board_object: dict


@dataclass
class Changed:
    object_id: str
    before: dict  # only the fields that changed, e.g. {"x": 10}
    after: dict


class History:
    """The undo and redo stacks. Each entry is a list of changes that can be reversed together.
    """

    MAX_STEPS = 100  # older steps are forgotten

    def __init__(self):
        self._undo_stack: list = []  # steps that can be undone, newest last
        self._redo_stack: list = []  # steps that were undone and can be done again

    @property
    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def remember(self, step: list) -> None:
        if not step:
            return
        self._undo_stack.append(list(step))
        if len(self._undo_stack) > self.MAX_STEPS:
            del self._undo_stack[0]
        self._redo_stack.clear()  # after doing something new there is nothing to redo

    def undo(self):
        """Move the newest step to the redo stack and return it (None if there is none)."""
        if not self._undo_stack:
            return None
        step = self._undo_stack.pop()
        self._redo_stack.append(step)
        return step

    def redo(self):
        if not self._redo_stack:
            return None
        step = self._redo_stack.pop()
        self._undo_stack.append(step)
        return step

    def replace_id(self, old_id: str, new_id: str) -> None:
        """Point every remembered action at an object's new id.

        Needed because bringing a deleted object back makes the server create a new
        object, with a new id.
        """
        for step in self._undo_stack + self._redo_stack:
            for position, action in enumerate(step):
                if isinstance(action, Changed):
                    if action.object_id == old_id:
                        step[position] = replace(action, object_id=new_id)  # a copy with one value changed
                elif action.board_object["id"] == old_id:
                    renamed = dict(action.board_object, id=new_id)
                    step[position] = replace(action, board_object=renamed)
