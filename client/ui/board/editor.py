"""Typing directly on the board.

While you type, a real Tk text box is placed over the object. "Committing" means closing
that box and saving what was typed.
"""
from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass

from client.ui import theme
from client.ui.board import drawing
from client.ui.board.history import Changed
from common.models import MAX_CONTENT_LENGTH

NEW_TEXT_SIZE = {"text": (300.0, 36.0), "sticky": (170.0, 140.0)}  # width, height
TEXT_LINE_HEIGHT = 22.0  # board units; used to size a note for the text typed in it
SHAPE_PADDING = 10  # keeps the text box inside a shape's outline


@dataclass
class EditSession:
    """Everything about the text box that is currently open."""
    text_box: tk.Text
    canvas_window: int  # the canvas's id for the box
    object_id: str | None  # None while typing something new
    kind: str
    x: float
    y: float
    width: float
    height: float
    original_text: str
    color: str


class TextEditor:
    """Lets the user type into a note or text label directly on the board.

    A normal Tk text box is placed over the object while editing, then its text is saved.
    """

    def __init__(self, board):
        self.board = board
        self.session: EditSession | None = None

    @property
    def is_open(self) -> bool:
        return self.session is not None

    @property
    def editing_id(self) -> str | None:
        return self.session.object_id if self.session else None

    # ---- opening ------------------------------------------------------------------------
    def open_new(self, kind: str, board_x: float, board_y: float) -> None:
        """Start a new "text" or "sticky" at the clicked position."""
        self.commit()
        if not self.board.winfo_exists():
            return
        width, height = NEW_TEXT_SIZE[kind]
        if kind == "text":  # the cursor lands where you clicked
            x, y = board_x - 8, board_y - height / 2
        else:  # a note is centred on the click
            x, y = board_x - width / 2, board_y - height / 2

        swatch = theme.SWATCHES[self.board.swatch_index]
        if kind == "sticky":
            color = swatch.fill
        elif self.board.swatch_index == 0:
            color = "#24262b"  # yellow is the default choice; plain text should then be dark
        else:
            color = swatch.ink

        self.board.select(())
        self._open(None, kind, x, y, width, height, "", color)

    def open_existing(self, object_id: str) -> None:
        self.commit()
        if not self.board.winfo_exists() or object_id not in self.board.objects:
            return
        found = self.board.objects[object_id]
        self._open(object_id, found["kind"], found["x"], found["y"], found["w"], found["h"],
                   found["content"], found["color"])
        self.board.canvas.itemconfigure(drawing.object_tag(object_id), state="hidden")  # the box replaces it
        self.board.select({object_id})

    def _open(self, object_id, kind, x, y, width, height, text, color) -> None:
        canvas, camera = self.board.canvas, self.board.camera
        text_box = self._make_text_box(kind, color)
        text_box.insert("1.0", text)  # "1.0" = line 1, character 0: the very start

        padding = SHAPE_PADDING if kind in ("rect", "circle") else 0
        screen_x, screen_y = camera.to_screen(x + padding, y + padding)
        canvas_window = canvas.create_window(
            screen_x, screen_y, anchor="nw", window=text_box,
            width=max(theme.px(60), (width - 2 * padding) * camera.scale),
            height=max(theme.px(30), (height - 2 * padding) * camera.scale),
            tags=drawing.EDITOR)

        self.session = EditSession(text_box, canvas_window, object_id, kind, x, y, width, height, text, color)
        self.board.draw_empty_hint()  # hides the "board is empty" text
        text_box.focus_set()
        text_box.mark_set("insert", "end-1c")  # cursor at the end of the text
        self.board.app.notify("Enter for a new line · Esc or click outside to finish")

    def _make_text_box(self, kind: str, color: str) -> tk.Text:
        scale = self.board.camera.scale
        if kind == "text":  # for plain text the object's colour is the letter colour
            background, letter_color = theme.SURFACE, color
        else:  # for notes and shapes it is the background
            background, letter_color = color, theme.TEXT

        text_box = tk.Text(self.board.canvas, wrap="word", bd=0, relief="flat",
                           font=drawing.board_font(drawing.TEXT_SIZE[kind], scale),
                           padx=int(8 * scale), pady=int(6 * scale), undo=True,
                           bg=background, fg=letter_color, insertbackground=theme.TEXT,
                           highlightthickness=theme.px(2), highlightbackground=theme.ACCENT,
                           highlightcolor=theme.ACCENT, width=1, height=1,
                           selectbackground="#b9ccfb", selectforeground=theme.TEXT)
        text_box.bind("<Escape>", self._finish_from_keyboard)
        text_box.bind("<Control-Return>", self._finish_from_keyboard)
        text_box.bind("<FocusOut>", lambda event: self.commit())  # clicked somewhere else
        text_box.bind("<KeyRelease>", lambda event: self._after_typing())
        return text_box

    def _finish_from_keyboard(self, _event) -> str:
        self.commit()
        self.board.canvas.focus_set()
        return "break"  # stop Tk from also handling the key

    # ---- while typing --------------------------------------------------------------------
    def _after_typing(self) -> None:
        session = self.session
        if not session:
            return
        text_box = session.text_box
        if len(text_box.get("1.0", "end-1c")) > MAX_CONTENT_LENGTH:
            text_box.delete(f"1.0+{MAX_CONTENT_LENGTH}c", "end-1c")  # cut off the extra characters
            self.board.app.show_error(f"Notes are limited to {MAX_CONTENT_LENGTH} characters")
        if session.kind == "text":
            self._grow_to_fit(session)

    def _grow_to_fit(self, session: EditSession) -> None:
        """Plain text boxes get taller as more lines are typed."""
        try:
            count = session.text_box.count("1.0", "end-1c", "displaylines")  # includes wrapped lines
        except tk.TclError:
            return
        lines = (count[0] if count else 0) + 1
        session.height = max(36.0, lines * TEXT_LINE_HEIGHT + 14)
        self.board.canvas.itemconfigure(session.canvas_window, height=session.height * self.board.camera.scale)

    # ---- closing -------------------------------------------------------------------------
    def discard(self) -> None:
        """Close the box without saving."""
        session, self.session = self.session, None
        if session:
            session.text_box.destroy()
            self.board.canvas.delete(drawing.EDITOR)

    def commit(self) -> None:
        """Close the box and save. Safe to call when nothing is open."""
        session = self.session
        if not session:
            return
        text = session.text_box.get("1.0", "end-1c").strip()[:MAX_CONTENT_LENGTH]
        self.discard()

        if session.object_id:
            self._save_existing(session, text)
        elif text:  # an empty new note is simply thrown away
            fields = {"x": session.x, "y": session.y, "w": session.width, "h": session.height,
                      "content": text, "color": session.color}
            self.board.actions.create([(session.kind, fields)])
        self.board.draw_empty_hint()

    def _save_existing(self, session: EditSession, text: str) -> None:
        object_id = session.object_id
        if object_id not in self.board.objects:  # a teammate deleted it meanwhile
            return
        self.board.canvas.itemconfigure(drawing.object_tag(object_id), state="normal")

        if text == "" and session.kind == "text":  # empty text would be invisible, so delete it
            self.board.select({object_id})
            self.board.actions.delete_selected()
        elif text != session.original_text:
            before = {"content": session.original_text}
            after = {"content": text}
            old_height = self.board.objects[object_id]["h"]
            if session.kind == "text" and session.height != old_height:
                before["h"], after["h"] = old_height, session.height
            self.board.actions.change([Changed(object_id, before, after)])
        self.board.draw_selection()
