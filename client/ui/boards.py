"""The "Your boards" screen: search, folders, create a board, and join one.

The cards are drawn by board_grid.py and the folder list by folder_sidebar.py.
Folders are private: each user sorts the boards in their own way.
"""
from __future__ import annotations

import tkinter as tk

from client.ui import theme
from client.ui.board_grid import BoardGrid, HALF_GAP
from client.ui.folder_dialogs import FOLDER_COLORS, show_delete_folder_dialog, show_folder_dialog
from client.ui.folder_sidebar import ALL_BOARDS, UNFILED, FolderSidebar
from client.ui.friends import FriendsPanel
from client.ui.popups import Dialog
from client.ui.widgets import Button, Field

REFRESH_MS = 4000  # how often the list is fetched again, to update who is online
MAX_NAME_LENGTH = 40  # characters in a board name (the server enforces the same)
DIALOG_FIELD_WIDTH = 340  # pixels


class BoardsFrame(tk.Frame):
    """The "Your boards" screen: folders on the left, board cards in the middle, friends panel on the right.
    """

    def __init__(self, app):
        super().__init__(app, bg=theme.CANVAS)
        self.app = app
        self.boards: list = []  # every board on the server
        self.folders: list = []  # this user's folders: {"id", "name", "color"}
        self.invitations: list = []  # boards people invited this user to: {"board_id", "board_name", "invited_by"}
        self.loaded = False  # False until the first list arrives
        self.selected_key = ALL_BOARDS  # what the sidebar shows: ALL_BOARDS, UNFILED or a folder id
        self.search_text = tk.StringVar()
        self._drag_ghost: tk.Label | None = None  # the small label that follows the mouse while a card is dragged

        self._build_header()
        self._build_toolbar()
        self._build_grid()
        self.friends_panel = FriendsPanel(self, app, self._show_request_count)  # hidden until opened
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
        self.friends_button = Button(header, "Friends", icon="users", command=lambda: self.friends_panel.toggle())
        self.friends_button.pack(side="right", padx=(0, theme.px(8)))

    def _show_request_count(self, count: int) -> None:
        """Make the Friends button stand out while friend requests are waiting for an answer."""
        if count:
            self.friends_button.change(text=f"Friends · {count}", kind="primary")
        else:
            self.friends_button.change(text="Friends", kind="secondary")

    def _build_toolbar(self) -> None:
        toolbar = tk.Frame(self, bg=theme.CANVAS)
        toolbar.pack(fill="x", padx=theme.px(40))
        Field(toolbar, self.search_text, "Search boards", width=260).pack(side="left")
        Button(toolbar, "New board", kind="primary", icon="plus", height=40,
               command=self.show_new_board_dialog).pack(side="right")

    def _build_grid(self) -> None:
        body = tk.Frame(self, bg=theme.CANVAS)
        body.pack(fill="both", expand=True, padx=(theme.px(32), theme.px(20)), pady=(theme.px(16), theme.px(16)))

        self.sidebar = FolderSidebar(body, on_select=self._select_folder, on_new_folder=self.show_new_folder_dialog,
                                     on_folder_menu=self._show_folder_menu)
        self.sidebar.pack(side="left", fill="y", padx=(0, theme.px(12)))

        area = tk.Frame(body, bg=theme.CANVAS)
        area.pack(side="left", fill="both", expand=True)
        self.invitation_strip = tk.Frame(area, bg=theme.CANVAS)  # rows appear here when someone invites you
        self.invitation_strip.pack(fill="x", padx=theme.px(HALF_GAP))
        self.section_title = tk.Label(area, text="", font=theme.font(16, "semibold"), bg=theme.CANVAS,
                                      fg=theme.TEXT, anchor="w")
        self.section_title.pack(fill="x", padx=theme.px(HALF_GAP + 4), pady=(0, theme.px(4)))
        self.grid_view = BoardGrid(area, self.app.username, on_open=self.join, on_drag_move=self._on_card_drag,
                                   on_drag_end=self._on_card_drop, on_context_menu=self._show_card_menu)
        self.grid_view.pack(fill="both", expand=True)
        self.grid_view.focus_set()

    def _on_destroy(self, event) -> None:
        if event.widget is self:  # <Destroy> also fires for every widget inside
            self.after_cancel(self._refresh_timer)
            self._hide_drag_ghost()

    # ---- the list of boards ----------------------------------------------------------------
    def _refresh_periodically(self) -> None:
        self.refresh()
        self._refresh_timer = self.after(REFRESH_MS, self._refresh_periodically)

    def refresh(self) -> None:
        """Fetch the folders, then the boards, and redraw if anything is different."""
        def on_folders(response):
            if not self.winfo_exists() or not response.get("ok"):
                return
            self.app.network.request("list_boards", lambda boards_response: on_boards(response, boards_response))

        def on_boards(folders_response, boards_response):
            if not self.winfo_exists() or not boards_response.get("ok"):
                return
            changed = (boards_response["boards"] != self.boards or folders_response["folders"] != self.folders)
            first_time = not self.loaded
            self.boards = boards_response["boards"]
            self.folders = folders_response["folders"]
            self.loaded = True
            if changed or first_time:  # redrawing only when needed avoids flicker
                self._update_grid()
            self.refresh_invitations()
            self.friends_panel.refresh_request_count()

        self.app.network.request("list_folders", on_folders)

    # ---- invitations ---------------------------------------------------------------------------
    def refresh_invitations(self) -> None:
        def on_response(response):
            if not self.winfo_exists() or not response.get("ok"):
                return
            if response["invitations"] != self.invitations:  # redraw only when something changed
                self.invitations = response["invitations"]
                self._draw_invitations()

        self.app.network.request("list_invitations", on_response)

    def _draw_invitations(self) -> None:
        for child in self.invitation_strip.winfo_children():
            child.destroy()
        for invitation in self.invitations:
            row = tk.Frame(self.invitation_strip, bg=theme.ACCENT_SOFT, padx=theme.px(14), pady=theme.px(8))
            row.pack(fill="x", pady=(0, theme.px(6)))
            tk.Label(row, text=f"{invitation['invited_by']} invited you to ", bg=theme.ACCENT_SOFT, fg=theme.TEXT,
                     font=theme.font(13)).pack(side="left")
            tk.Label(row, text=invitation["board_name"], bg=theme.ACCENT_SOFT, fg=theme.TEXT,
                     font=theme.font(13, "semibold")).pack(side="left")
            board_id = invitation["board_id"]
            Button(row, "Decline", kind="ghost", height=30, size=12,
                   command=lambda board_id=board_id: self._decline_invitation(board_id)).pack(side="right")
            Button(row, "Join", kind="primary", height=30, size=12,
                   command=lambda board_id=board_id: self.app.accept_invitation(board_id)).pack(side="right",
                                                                                              padx=(0, theme.px(6)))

    def _decline_invitation(self, board_id: int) -> None:
        def on_response(response):
            if self.winfo_exists():
                self.refresh_invitations()

        self.app.network.request("decline_invitation", on_response, board_id=board_id)

    def _folder_named(self, folder_id) -> dict | None:
        return next((folder for folder in self.folders if folder["id"] == folder_id), None)

    def _boards_in_selection(self) -> list:
        """The boards that belong to the chosen sidebar row."""
        if self.selected_key == ALL_BOARDS:
            return self.boards
        if self.selected_key == UNFILED:
            return [board for board in self.boards if board.get("folder_id") is None]
        return [board for board in self.boards if board.get("folder_id") == self.selected_key]

    def _count_boards(self) -> dict:
        """How many boards each sidebar row holds, for the numbers shown beside them."""
        counts = {ALL_BOARDS: len(self.boards), UNFILED: 0}
        for folder in self.folders:
            counts[folder["id"]] = 0
        for board in self.boards:
            key = board.get("folder_id")
            counts[UNFILED if key is None else key] = counts.get(UNFILED if key is None else key, 0) + 1
        return counts

    def _update_grid(self) -> None:
        if self.selected_key not in (ALL_BOARDS, UNFILED) and self._folder_named(self.selected_key) is None:
            self.selected_key = ALL_BOARDS  # the chosen folder was deleted
        self.sidebar.show(self.folders, self._count_boards(), self.selected_key)

        query = self.search_text.get().strip().lower()
        candidates = self._boards_in_selection()
        matches = [board for board in candidates
                   if query in board["name"].lower() or query in board["owner"].lower()]
        # Copy each board before adding the folder to show on its card (the original stays as the server sent it).
        shown = [self._with_folder_label(board) for board in matches]

        self.section_title.config(text=self._selection_title() + f"  ·  {len(candidates)}")
        title, hint = self._empty_message(has_candidates=bool(candidates))
        self.grid_view.show_boards(shown, title, hint)

    def _with_folder_label(self, board: dict) -> dict:
        labelled = dict(board)
        folder = self._folder_named(board.get("folder_id"))
        if folder and self.selected_key == ALL_BOARDS:  # in a folder's own view the label would repeat itself
            labelled["folder_name"] = folder["name"]
            labelled["folder_color"] = folder["color"]
        return labelled

    def _selection_title(self) -> str:
        if self.selected_key == ALL_BOARDS:
            return "All boards"
        if self.selected_key == UNFILED:
            return "Unfiled"
        return self._folder_named(self.selected_key)["name"]

    def _empty_message(self, has_candidates: bool) -> tuple:
        """The title and hint shown when no board can be displayed."""
        if has_candidates:  # there are boards, so the search hid them all
            return "No boards match your search", "Try a different word."
        if self.selected_key == ALL_BOARDS:
            return "No boards yet", "Create the first one with “New board”."
        if self.selected_key == UNFILED:
            return "Nothing is unfiled", "Every board is in a folder."
        return "This folder is empty", "Drag a board onto it, or right-click a board and choose Move to."

    def _select_folder(self, key) -> None:
        self.selected_key = key
        self._update_grid()

    # ---- folders ---------------------------------------------------------------------------------
    def show_new_folder_dialog(self) -> None:
        def save(name, color, when_answered):
            def on_response(response):
                if response["ok"]:
                    self.selected_key = response["folder_id"]  # open the new folder
                    self.refresh()
                    when_answered(None)
                else:
                    when_answered(response["error"])
            self.app.network.request("create_folder", on_response, name=name, color=color)

        first_unused_color = FOLDER_COLORS[len(self.folders) % len(FOLDER_COLORS)]
        show_folder_dialog(self.app, "New folder", "Create folder", "", first_unused_color, save)

    def _show_folder_menu(self, folder_id: int, screen_x: int, screen_y: int) -> None:
        folder = self._folder_named(folder_id)
        menu = self._make_menu()
        menu.add_command(label="Rename…", command=lambda: self._show_rename_dialog(folder))
        menu.add_command(label="Delete…", command=lambda: self._show_delete_dialog(folder))
        menu.tk_popup(screen_x, screen_y)

    def _show_rename_dialog(self, folder: dict) -> None:
        def save(name, color, when_answered):
            def on_response(response):
                if response["ok"]:
                    self.refresh()
                    when_answered(None)
                else:
                    when_answered(response["error"])
            self.app.network.request("rename_folder", on_response, folder_id=folder["id"], name=name)

        show_folder_dialog(self.app, "Rename folder", "Save", folder["name"], folder["color"], save)

    def _show_delete_dialog(self, folder: dict) -> None:
        def delete():
            def on_response(response):
                if not response["ok"]:
                    self.app.show_error(response["error"])
                self.refresh()
            self.app.network.request("delete_folder", on_response, folder_id=folder["id"])

        show_delete_folder_dialog(self.app, folder["name"], delete)

    @staticmethod
    def _make_menu_style() -> dict:
        return dict(tearoff=0, font=theme.font(13), bg=theme.SURFACE, fg=theme.TEXT, bd=0,
                    activebackground=theme.ACCENT_SOFT, activeforeground=theme.TEXT)

    def _make_menu(self, parent=None) -> tk.Menu:
        return tk.Menu(parent or self, **self._make_menu_style())

    # ---- moving a board into a folder -------------------------------------------------------------
    def move_board(self, board: dict, folder_id: int | None) -> None:
        """`folder_id` None means "Unfiled"."""
        def on_response(response):
            if not response["ok"]:
                self.app.show_error(response["error"])
            self.refresh()

        self.app.network.request("move_board", on_response, board_id=board["id"], folder_id=folder_id)

    def _show_card_menu(self, board: dict, screen_x: int, screen_y: int) -> None:
        """Right-click on a card: open it, or choose a folder for it."""
        menu = self._make_menu()
        menu.add_command(label="Open", command=lambda: self.join(board))
        move_menu = self._make_menu(menu)
        current_folder = board.get("folder_id")
        move_menu.add_command(label=("✓  " if current_folder is None else "      ") + "Unfiled",
                              command=lambda: self.move_board(board, None))
        for folder in self.folders:
            tick = "✓  " if folder["id"] == current_folder else "      "
            move_menu.add_command(label=tick + folder["name"],
                                  command=lambda folder=folder: self.move_board(board, folder["id"]))
        move_menu.add_separator()
        move_menu.add_command(label="New folder…", command=self.show_new_folder_dialog)
        menu.add_cascade(label="Move to", menu=move_menu)
        menu.tk_popup(screen_x, screen_y)

    def _on_card_drag(self, board: dict, screen_x: int, screen_y: int) -> None:
        """While a card is carried: show a label under the mouse and outline the folder it is over."""
        if self._drag_ghost is None:
            self._drag_ghost = tk.Label(self.app, text="  " + board["name"] + "  ", bg=theme.TEXT, fg="#ffffff",
                                        font=theme.font(13, "semibold"), pady=theme.px(5))
        x = screen_x - self.app.winfo_rootx() + theme.px(14)
        y = screen_y - self.app.winfo_rooty() + theme.px(14)
        self._drag_ghost.place(x=x, y=y)
        tk.Misc.tkraise(self._drag_ghost)
        self.sidebar.highlight_drop_target(self.sidebar.key_at(screen_x, screen_y))

    def _on_card_drop(self, board: dict, screen_x: int, screen_y: int) -> None:
        self._hide_drag_ghost()
        self.sidebar.highlight_drop_target(None)
        target = self.sidebar.key_at(screen_x, screen_y)
        if target == UNFILED:
            self.move_board(board, None)
        elif target not in (None, ALL_BOARDS):  # a folder id
            self.move_board(board, target)

    def _hide_drag_ghost(self) -> None:
        if self._drag_ghost is not None:
            self._drag_ghost.destroy()
            self._drag_ghost = None

    def _on_search_changed(self) -> None:
        if self.winfo_exists() and self.loaded:
            self._update_grid()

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
