"""The "Your boards" screen: search, create a board, and join one.

The cards themselves are drawn by board_grid.py.
"""
from __future__ import annotations

import tkinter as tk

from client.ui import theme
from client.ui.board_grid import BoardGrid, HALF_GAP
from client.ui.popups import Dialog
from client.ui.widgets import Button, Field

REFRESH_MS = 4000  # how often the list is fetched again, to update who is online
MAX_NAME_LENGTH = 40
DIALOG_FIELD_WIDTH = 340


class BoardsFrame(tk.Frame):
    def __init__(self, app):
        super().__init__(app, bg=theme.CANVAS)
        self.app = app
        self.boards: list = []  # every board on the server
        self.loaded = False  # False until the first list arrives
        self.board_to_open: str | None = None  # a name, set by the demo
        self.search_text = tk.StringVar()

        self._build_header()
        self._build_toolbar()
        self._build_grid()
        self.search_text.trace_add("write", lambda *args: self._on_search_changed())
        self.refresh()
        self._refresh_timer = self.after(REFRESH_MS, self._refresh_periodically)
        self.bind("<Destroy>", self._on_destroy)

    # ---- building the screen ------------------------------------------------------------
    def _build_header(self) -> None:
        header = tk.Frame(self, bg=theme.CANVAS)
        header.pack(fill="x", padx=theme.px(40), pady=(theme.px(32), theme.px(20)))
        titles = tk.Frame(header, bg=theme.CANVAS)
        titles.pack(side="left")
        tk.Label(titles, text="Your boards", font=theme.font(26, "semibold"), bg=theme.CANVAS,
                 fg=theme.TEXT).pack(anchor="w")
        tk.Label(titles, text=f"Signed in as {self.app.username}", font=theme.font(13), bg=theme.CANVAS,
                 fg=theme.TEXT_MUTED).pack(anchor="w")
        Button(header, "Sign out", kind="ghost", command=self.app.log_out).pack(side="right")

    def _build_toolbar(self) -> None:
        toolbar = tk.Frame(self, bg=theme.CANVAS)
        toolbar.pack(fill="x", padx=theme.px(40))
        Field(toolbar, self.search_text, "Search boards", width=260).pack(side="left")
        Button(toolbar, "New board", kind="primary", icon="plus", height=40,
               command=self.show_new_board_dialog).pack(side="right")

    def _build_grid(self) -> None:
        area = tk.Frame(self, bg=theme.CANVAS)
        left_padding = theme.px(40) - theme.px(HALF_GAP)  # lines the cards up with the search box
        area.pack(fill="both", expand=True, padx=(left_padding, theme.px(20)), pady=(theme.px(12), theme.px(16)))
        self.grid_view = BoardGrid(area, self.app.username, on_open=self.join)
        self.grid_view.pack(fill="both", expand=True)
        self.grid_view.focus_set()

    def _on_destroy(self, event) -> None:
        if event.widget is self:  # <Destroy> also fires for every widget inside
            self.after_cancel(self._refresh_timer)

    # ---- the list of boards ----------------------------------------------------------------
    def _refresh_periodically(self) -> None:
        self.refresh()
        self._refresh_timer = self.after(REFRESH_MS, self._refresh_periodically)

    def refresh(self) -> None:
        def on_response(response):
            if not self.winfo_exists() or not response.get("ok"):
                return
            changed = response["boards"] != self.boards
            first_time = not self.loaded
            self.boards = response["boards"]
            self.loaded = True
            if changed or first_time:  # redrawing only when needed avoids flicker
                self._update_grid()
            self._open_requested_board()

        self.app.network.request("list_boards", on_response)

    def _update_grid(self) -> None:
        query = self.search_text.get().strip().lower()
        matches = [board for board in self.boards
                   if query in board["name"].lower() or query in board["owner"].lower()]
        if self.boards:
            title, hint = "No boards match your search", "Try a different word."
        else:
            title, hint = "No boards yet", "Create the first one with “New board”."
        self.grid_view.show_boards(matches, title, hint)

    def _on_search_changed(self) -> None:
        if self.winfo_exists() and self.loaded:
            self._update_grid()

    def join_by_name(self, name: str) -> None:
        self.board_to_open = name
        self.refresh()

    def _open_requested_board(self) -> None:
        name = self.board_to_open
        self.board_to_open = None
        for board in self.boards:
            if board["name"] == name:
                self.join(board)
                return

    # ---- creating a board ----------------------------------------------------------------------
    def show_new_board_dialog(self) -> None:
        dialog = Dialog(self.app, "New board", "Anyone you give the invite code to can edit it with you.")
        name_text = tk.StringVar()
        error_label = tk.Label(dialog.body, text="", bg=theme.SURFACE, fg=theme.DANGER, font=theme.font(12),
                               anchor="w")

        def on_response(response):
            if not response["ok"]:
                if error_label.winfo_exists():
                    error_label.config(text=response["error"].capitalize())
                return
            dialog.close()
            self.join({"id": response["board_id"]})

        def create():
            name = name_text.get().strip()
            if not 1 <= len(name) <= MAX_NAME_LENGTH:
                error_label.config(text=f"Use a name between 1 and {MAX_NAME_LENGTH} characters.")
                return
            self.app.network.request("create_board", on_response, name=name)

        field = Field(dialog.body, name_text, "Board name", width=DIALOG_FIELD_WIDTH, on_submit=create)
        field.pack(fill="x", pady=(theme.px(14), 0))
        error_label.pack(fill="x", pady=(theme.px(4), 0))
        buttons = dialog.button_row()
        Button(buttons, "Create board", kind="primary", command=create).pack(side="right")
        Button(buttons, "Cancel", command=dialog.close).pack(side="right", padx=theme.px(8))
        dialog.open(focus=field.entry)

    # ---- joining a board ------------------------------------------------------------------------
    def join(self, board: dict, invite_code: str | None = None) -> None:
        if invite_code is None:
            invite_code = self.app.auto_login.pop("invite", None)  # given by the demo

        def on_response(response):
            if not self.winfo_exists():
                return
            if response["ok"]:
                self.app.open_board(response)
                return
            needs_code = response.get("code") == "inviterequired" or response.get("error") == "wrong invite code"
            if needs_code:
                self._show_invite_code_dialog(board, previous_response=response)
            else:
                self.app.show_error(response["error"])

        self.app.network.request("join_board", on_response, board_id=int(board["id"]), invite_code=invite_code)

    def _show_invite_code_dialog(self, board: dict, previous_response: dict) -> None:
        board_name = board.get("name", "This board")
        dialog = Dialog(self.app, "Enter invite code",
                        f"“{board_name}” is private. Ask its owner for the 8-character code.")
        code_text = tk.StringVar()

        def submit():
            code = code_text.get().strip()
            if code:
                dialog.close()
                self.join(board, code)

        def make_uppercase(*_args):
            typed = code_text.get()
            if typed != typed.upper():
                code_text.set(typed.upper())

        field = Field(dialog.body, code_text, "e.g. K7MPQ2XA", width=DIALOG_FIELD_WIDTH, on_submit=submit)
        field.pack(fill="x", pady=(theme.px(14), 0))
        code_text.trace_add("write", make_uppercase)

        code_was_wrong = previous_response.get("code") == "forbidden"
        if code_was_wrong:
            field.set_invalid(True)
            tk.Label(dialog.body, text="That code didn't work. Check it and try again.", bg=theme.SURFACE,
                     fg=theme.DANGER, font=theme.font(12), anchor="w").pack(fill="x", pady=(theme.px(4), 0))

        buttons = dialog.button_row()
        Button(buttons, "Join board", kind="primary", command=submit).pack(side="right")
        Button(buttons, "Cancel", command=dialog.close).pack(side="right", padx=theme.px(8))
        dialog.open(focus=field.entry)
