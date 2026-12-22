"""Keyboard shortcuts of the board screen.

Keyboard actions are never animated: they are used all the time and must feel instant.
"""
from __future__ import annotations

import sys
import tkinter as tk

from client.ui.board.geometry import KINDS_WITHOUT_TEXT
from client.ui.board.history import Changed
from client.ui.board.pictures import paste_picture
from client.ui.popups import Dialog

TOOL_KEYS = {"v": "select", "h": "hand", "p": "pen", "e": "eraser", "f": "fill", "t": "text", "n": "sticky", "s": "sticky", "r": "rect",
             "o": "circle", "l": "line"}
ARROW_DIRECTIONS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
NUDGE_STEP = 1  # board units an arrow key moves the selection
BIG_NUDGE_STEP = 10  # with Shift
ZOOM_STEP = 1.2  # Ctrl+= and Ctrl+- multiply the zoom by this
SHIFT_KEY = 0x1  # bits of event.state that tell which keys are held
CONTROL_KEY = 0x4  # (event.state is a number; each key sets one bit)


class KeyboardShortcuts:
    """Reacts to the keys pressed while a board is open (tool letters, Ctrl+Z, arrows, Delete...).
    """

    def __init__(self, board):
        self.board = board
        self.space_held = False  # holding Space turns the mouse into the pan tool
        board.app.bind("<KeyPress>", self.on_key_press)
        board.app.bind("<KeyRelease>", self.on_key_release)

    def unbind(self) -> None:
        """Called when leaving the board, so the shortcuts stop working."""
        self.board.app.unbind("<KeyPress>")
        self.board.app.unbind("<KeyRelease>")

    @staticmethod
    def _key_name(event) -> str:
        """The pressed key, e.g. "a", "delete", "left"."""
        # On Windows use the number of the physical key, so that shortcuts keep working when
        # the keyboard language is Hebrew. 65 to 90 are the keys A to Z.
        if sys.platform == "win32" and 65 <= event.keycode <= 90:
            return chr(event.keycode).lower()
        return event.keysym.lower()

    def on_key_press(self, event):
        typing = isinstance(event.widget, (tk.Entry, tk.Text))
        if typing or Dialog.current or not self.board.winfo_exists():
            return None  # the key belongs to the text box or the dialog

        key = self._key_name(event)
        if key == "space":
            self.space_held = True
            self.board.update_cursor()
        elif event.state & CONTROL_KEY:
            self._control_shortcut(key, shift_held=bool(event.state & SHIFT_KEY))
        elif key in ("delete", "backspace"):
            self.board.actions.delete_selected()
        elif key == "escape":
            self._escape()
        elif key == "return":
            return self._edit_selected()
        elif key in ARROW_DIRECTIONS:
            self._nudge(key, BIG_NUDGE_STEP if event.state & SHIFT_KEY else NUDGE_STEP)
        elif key in TOOL_KEYS:
            self.board.select_tool(TOOL_KEYS[key])
        return None

    def on_key_release(self, event) -> None:
        if event.keysym == "space":
            self.space_held = False
            self.board.update_cursor()

    def _control_shortcut(self, key: str, shift_held: bool) -> None:
        board = self.board
        if key == "z":
            board.actions.redo() if shift_held else board.actions.undo()
        elif key == "y":
            board.actions.redo()
        elif key == "v":
            paste_picture(board)  # a screenshot (or any picture) from the clipboard
        elif key == "d":
            board.actions.duplicate_selected()
        elif key == "a":
            board.select(board.objects)
        elif key == "0":
            board.fit()
        elif key == "1":
            board.set_zoom(1.0)
        elif key in ("equal", "plus"):  # the "+" key sends "equal" without Shift
            board.zoom_by(ZOOM_STEP)
        elif key == "minus":
            board.zoom_by(1 / ZOOM_STEP)

    def _escape(self) -> None:
        self.board.select(())
        self.board.select_tool("select")
        if self.board.assistant.is_open:
            self.board.assistant.close()

    def _edit_selected(self):
        """Enter starts typing in the selected object."""
        if len(self.board.selection) != 1:
            return None
        object_id = next(iter(self.board.selection))
        if self.board.objects[object_id]["kind"] in KINDS_WITHOUT_TEXT:
            return None
        self.board.editor.open_existing(object_id)
        return "break"  # otherwise the Enter would also type a new line in the box

    def _nudge(self, key: str, step: int) -> None:
        """Move the selection a little with the arrow keys."""
        direction_x, direction_y = ARROW_DIRECTIONS[key]
        changes = []
        for object_id in self.board.selection:
            board_object = self.board.objects[object_id]
            before = {"x": board_object["x"], "y": board_object["y"]}
            after = {"x": before["x"] + direction_x * step, "y": before["y"] + direction_y * step}
            changes.append(Changed(object_id, before, after))
        self.board.actions.change(changes)
