"""Sharing a board: the invite code, exporting to a file and importing from one."""
from __future__ import annotations

import json
import tkinter as tk
from tkinter import filedialog

from client.ui import theme
from client.ui.popups import Dialog
from client.ui.widgets import Button


class InviteDialog:
    """Shows the invite code, lets the owner copy it or replace it."""

    def __init__(self, board):
        self.board = board
        self.confirming_new_code = False  # "New code" must be pressed twice
        self.dialog = Dialog(board.app, "Invite people",
                             "Share this code. They enter it once, the first time they join.")
        body = self.dialog.body
        self.code_label = tk.Label(body, text=board.invite_code, font=(theme.MONOSPACE, -theme.px(30), "bold"),
                                   bg=theme.SUNKEN, fg=theme.TEXT, pady=theme.px(14))
        self.code_label.pack(fill="x", pady=(theme.px(16), 0))
        self.note_label = tk.Label(body, text="", bg=theme.SURFACE, fg=theme.TEXT_MUTED, font=theme.font(12),
                                   justify="left", wraplength=theme.px(340), anchor="w")
        self.note_label.pack(fill="x", pady=(theme.px(8), 0))

        row = self.dialog.button_row()
        self.copy_button = Button(row, "Copy code", kind="primary", icon="copy", width=130, command=self.copy)
        self.copy_button.pack(side="right")
        self.new_code_button = Button(row, "New code", width=150, command=self.new_code)
        self.new_code_button.pack(side="left")
        self.dialog.open(focus=self.copy_button)

    def copy(self) -> None:
        self.board.app.clipboard_clear()
        self.board.app.clipboard_append(self.board.invite_code)
        self.copy_button.change(text="Copied")

    def new_code(self) -> None:
        if not self.confirming_new_code:  # first press: explain and ask again
            self.confirming_new_code = True
            self.new_code_button.change(text="Confirm new code", kind="danger")
            self.note_label.config(text="The old code will stop working. People already in keep access.")
            return
        self.board.app.network.request("reset_invite", self._on_new_code)

    def _on_new_code(self, response: dict) -> None:
        if not response["ok"]:
            self.board.app.show_error(response["error"])
            return
        self.board.invite_code = response["invite_code"]
        if self.code_label.winfo_exists():  # the dialog may have been closed meanwhile
            self.code_label.config(text=self.board.invite_code)
            self.new_code_button.change(text="New code", kind="secondary")
            self.copy_button.change(text="Copy code")
            self.note_label.config(text="New code created.")
            self.confirming_new_code = False


def show_invite_dialog(board) -> None:
    InviteDialog(board)


def export_board(board) -> None:
    """Save the board to a .json file the user chooses."""
    board.editor.commit()

    def on_response(response):
        if not response["ok"]:
            board.app.show_error(response["error"])
            return
        path = filedialog.asksaveasfilename(defaultextension=".json", initialfile=f"{board.board_name}.json",
                                            parent=board.app)
        if not path:  # cancelled
            return
        try:
            with open(path, "w", encoding="utf-8") as file:
                json.dump(response["data"], file, indent=2)
        except OSError as error:
            board.app.show_error(f"Could not save the file: {error}")
            return
        board.app.notify(f"Exported (server backup: {response['server_file']})")

    board.app.network.request("export_board", on_response)


def import_board(board) -> None:
    """Add the objects of a previously exported file to this board."""
    path = filedialog.askopenfilename(filetypes=[("Board JSON", "*.json")], parent=board.app)
    if not path:
        return
    try:
        with open(path, encoding="utf-8") as file:
            objects = json.load(file)["objects"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        board.app.show_error(f"Not a valid board file: {error}")
        return

    def on_response(response):
        if not board.winfo_exists():
            return
        if not response["ok"]:
            board.app.show_error(response["error"])
            return
        board.reload(response["objects"])
        board.fit()
        board.app.notify(f"Imported {response['imported']} items")

    board.app.network.request("import_board", on_response, objects=objects)
