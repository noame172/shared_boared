"""Sharing a board: the invite code, exporting to a file and importing from one."""
from __future__ import annotations

import json
import tkinter as tk
from tkinter import filedialog

from client.ui import theme
from client.ui.board.importing import split_into_batches
from client.ui.people_list import PeopleList, describe_last_seen
from client.ui.popups import Dialog
from client.ui.widgets import Button, Field
from common.models import ValidationError


class InviteDialog:
    """Invite people to the board: pick them from a list, or share the invite code.

    The list shows friends before everyone else, and inside each of those two groups the
    people who are online before the people who are offline (the server sorts them).
    """

    PEOPLE_LIST_HEIGHT = 250
    SEARCH_DELAY_MS = 250  # wait for the user to stop typing before asking the server
    REFRESH_MS = 5000  # who is online changes, so the list is fetched again from time to time

    def __init__(self, board):
        self.board = board
        self.app = board.app
        self.confirming_new_code = False  # "New code" must be pressed twice
        self._search_timer = None
        self._refresh_timer = None

        self.dialog = Dialog(self.app, "Invite people",
                             f"Invite someone straight to “{board.board_name}”, or share the code.", width=440)
        self._build_code_row()
        self._build_search_field()
        self._build_people_list()

        row = self.dialog.button_row()
        Button(row, "Done", kind="primary", command=self.dialog.close).pack(side="right")
        self.dialog.open(focus=self.search_field.entry)

        # Stop the timers and the listener when the dialog is closed.
        self.dialog.body.bind("<Destroy>", self._on_destroy)
        self.app.add_friends_listener(self.reload)
        self.reload()
        self._refresh_timer = self.dialog.body.after(self.REFRESH_MS, self._refresh_periodically)

    # ---- building the dialog --------------------------------------------------------------------
    def _build_code_row(self) -> None:
        row = tk.Frame(self.dialog.body, bg=theme.SUNKEN, padx=theme.px(12), pady=theme.px(8))
        row.pack(fill="x", pady=(theme.px(14), 0))
        tk.Label(row, text="Invite code", bg=theme.SUNKEN, fg=theme.TEXT_MUTED, font=theme.font(12)).pack(side="left")
        self.code_label = tk.Label(row, text=self.board.invite_code, font=(theme.MONOSPACE, -theme.px(16), "bold"),
                                   bg=theme.SUNKEN, fg=theme.TEXT)
        self.code_label.pack(side="left", padx=theme.px(12))
        self.new_code_button = Button(row, "New code", kind="ghost", height=30, size=12, command=self.new_code)
        self.new_code_button.pack(side="right")
        self.copy_button = Button(row, "Copy", kind="secondary", icon="copy", height=30, size=12, command=self.copy)
        self.copy_button.pack(side="right", padx=(0, theme.px(4)))
        self.note_label = tk.Label(self.dialog.body, text="", bg=theme.SURFACE, fg=theme.TEXT_MUTED,
                                   font=theme.font(12), justify="left", wraplength=theme.px(400), anchor="w")
        self.note_label.pack(fill="x")

    def _build_search_field(self) -> None:
        self.search_text = tk.StringVar()
        self.search_field = Field(self.dialog.body, self.search_text, "Find by username", width=400, height=38)
        self.search_field.pack(fill="x", pady=(theme.px(6), 0))
        self.search_text.trace_add("write", lambda *args: self._search_soon())

    def _build_people_list(self) -> None:
        # A frame of fixed height, so the dialog does not grow and shrink as the list changes.
        holder = tk.Frame(self.dialog.body, bg=theme.SURFACE, height=theme.px(self.PEOPLE_LIST_HEIGHT))
        holder.pack(fill="x", pady=(theme.px(4), 0))
        holder.pack_propagate(False)
        self.people_list = PeopleList(holder, theme.SURFACE)
        self.people_list.pack(fill="both", expand=True)

    # ---- the list of people ---------------------------------------------------------------------------
    def _search_soon(self) -> None:
        """Ask the server for the matching people shortly after the last key press."""
        if self._search_timer:
            self.dialog.body.after_cancel(self._search_timer)
        self._search_timer = self.dialog.body.after(self.SEARCH_DELAY_MS, self.reload)

    def _refresh_periodically(self) -> None:
        self.reload()
        self._refresh_timer = self.dialog.body.after(self.REFRESH_MS, self._refresh_periodically)

    def reload(self) -> None:
        def on_response(response):
            if not self.dialog.body.winfo_exists():  # the dialog was closed meanwhile
                return
            if response["ok"]:
                self._show_people(response["people"])
            else:
                self.people_list.show([], response["error"])

        self.app.network.request("list_people", on_response, search=self.search_text.get())

    def _show_people(self, people: list) -> None:
        """Split the people into the four groups, keeping the order the server chose."""
        groups = {"friends_online": [], "friends_offline": [], "others_online": [], "others_offline": []}
        for person in people:
            who = "friends" if person["is_friend"] else "others"
            status = "online" if person["online"] else "offline"
            groups[f"{who}_{status}"].append(self._make_row(person))
        sections = [
            {"title": "Friends · online", "rows": groups["friends_online"]},
            {"title": "Friends · offline", "rows": groups["friends_offline"]},
            {"title": "Everyone else · online", "rows": groups["others_online"]},
            {"title": "Everyone else · offline", "rows": groups["others_offline"]},
        ]
        searching = bool(self.search_text.get().strip())
        empty_text = "Nobody matches that name." if searching else "There is nobody else here yet."
        self.people_list.show(sections, empty_text)

    def _make_row(self, person: dict) -> dict:
        """The description of one person's row, in the format PeopleList expects."""
        name = person["username"]
        subtitle = "Online" if person["online"] else describe_last_seen(person["last_seen"])
        actions = []
        if person["is_member"]:
            subtitle = "On this board"
        elif person["is_invited"]:
            actions.append({"text": "Invited", "kind": "secondary", "icon": "check", "enabled": False,
                            "command": lambda: None})
        else:
            if not person["is_friend"]:
                if person["friend_request_sent"]:
                    subtitle += " · friend request sent"
                else:
                    actions.append({"text": "Add friend", "kind": "ghost",
                                    "command": lambda name=name: self.add_friend(name)})
            actions.append({"text": "Invite", "kind": "primary", "icon": "user_plus",
                            "command": lambda name=name: self.invite(name)})
        return {"name": name, "subtitle": subtitle, "online": person["online"],
                "dimmed": not person["online"], "actions": actions}

    # ---- things the owner can do --------------------------------------------------------------------------
    def invite(self, username: str) -> None:
        def on_response(response):
            if response["ok"]:
                self.app.notify(f"Invited {username}")
            else:
                self.app.show_error(response["error"])
            self.reload()

        self.app.network.request("invite_user", on_response, username=username)

    def add_friend(self, username: str) -> None:
        def on_response(response):
            if response["ok"]:
                self.app.notify(f"Friend request sent to {username}" if not response["became_friends"]
                                else f"You and {username} are now friends")
            else:
                self.app.show_error(response["error"])
            self.reload()

        self.app.network.request("add_friend", on_response, username=username)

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
            self.new_code_button.change(text="New code", kind="ghost")
            self.copy_button.change(text="Copy")
            self.note_label.config(text="New code created.")
            self.confirming_new_code = False

    def _on_destroy(self, event) -> None:
        if event.widget is self.dialog.body:  # <Destroy> also fires for every widget inside
            self.app.remove_friends_listener(self.reload)
            # Cancel through the same widget that scheduled the timers (dialog.body). Cancelling
            # through another widget makes Tk fail later when the dialog is destroyed, which left
            # a blank white box on the screen instead of closing the dialog.
            for timer in (self._search_timer, self._refresh_timer):
                if timer:
                    self.dialog.body.after_cancel(timer)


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
        batches = split_into_batches(objects, board.app.username)
    except (OSError, ValueError, KeyError, TypeError, ValidationError) as error:
        board.app.show_error(f"Not a valid board file: {error}")
        return
    _send_batches(board, batches)


def _send_batches(board, batches: list, imported_so_far: int = 0) -> None:
    """Send the first batch. When the server has answered, send the rest the same way."""

    def on_response(response):
        if not board.winfo_exists():  # the user left the board, so stop here
            return
        if not response["ok"]:
            board.app.show_error(f"Imported {imported_so_far} items, then: {response['error']}")
            return
        imported = imported_so_far + response["imported"]
        board.reload(response["objects"])
        if len(batches) > 1:
            _send_batches(board, batches[1:], imported)
            return
        board.fit()
        board.app.notify(f"Imported {imported} items")

    board.app.network.request("import_board", on_response, objects=batches[0])
