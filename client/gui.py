"""The application window. It shows one "screen" at a time:

    sign in  (ui/login.py)  ->  your boards  (ui/boards.py)  ->  one board  (ui/board/)

Threads, the one thing to know:
    Only the main thread may touch the window. Network messages arrive on another
    thread, so that thread puts a function in `inbox` (a queue), and the main thread
    takes it out and runs it a few milliseconds later (`_run_network_callbacks`).
"""
from __future__ import annotations

import queue
import tkinter as tk

from client.net import NetworkClient
from client.ui import graphics, theme
from client.ui.board import BoardFrame
from client.ui.boards import BoardsFrame
from client.ui.login import LoginFrame
from client.ui.popups import Dialog, Toasts
from client.ui.widgets import tooltips

INBOX_CHECK_MS = 25  # how often the main thread looks for new network messages


class App(tk.Tk):
    """The application window. It owns the network connection and shows one screen at a time
    (login, list of boards, or a board). Screens ask it to switch with `show`.
    """

    def __init__(self, host: str, port: int, certificate_file: str):
        theme.enable_dpi_awareness()  # must be before the window is created
        super().__init__()
        theme.init(self)
        graphics.clear_cache()  # images belong to one window
        self.title("Shared Board")

        width = min(theme.px(1180), self.winfo_screenwidth())
        height = min(theme.px(760), self.winfo_screenheight() - theme.px(80))  # leave room for the taskbar
        self.geometry(f"{width}x{height}")
        self.minsize(theme.px(880), theme.px(580))
        self.configure(bg=theme.CANVAS)

        self.host = host
        self.port = port
        self.certificate_file = certificate_file
        self.inbox: queue.Queue = queue.Queue()
        self.username = ""
        self.current_screen: tk.Frame | None = None
        self.board_screen: BoardFrame | None = None  # set only while a board is open
        self.toasts = Toasts(self)
        # Functions to call when the friends list may have changed (a friend came online, a
        # request arrived...). Panels add themselves here while they exist.
        self.friends_listeners: list = []

        self._create_network_client()
        self.show(LoginFrame(self))
        self.after(INBOX_CHECK_MS, self._run_network_callbacks)

    def _create_network_client(self) -> None:
        # dispatch=self.inbox.put: "don't run callbacks yourself, put them in my queue".
        self.network = NetworkClient(self.certificate_file, dispatch=self.inbox.put)
        self.network.on_push = self._on_push
        self.network.on_disconnect = self._on_disconnect

    def _run_network_callbacks(self) -> None:
        try:
            while not self.inbox.empty():
                callback = self.inbox.get_nowait()
                try:
                    callback()
                except tk.TclError:  # the screen that asked has been closed in the meantime
                    pass
        finally:
            self.after(INBOX_CHECK_MS, self._run_network_callbacks)  # check again shortly

    # ---- switching screens ------------------------------------------------------------
    def show(self, screen: tk.Frame) -> None:
        """Replace the current screen with another one."""
        tooltips.hide()
        if Dialog.current:
            Dialog.current.close()
        if self.current_screen is not None:
            self.current_screen.destroy()
        self.current_screen = screen
        self.board_screen = screen if isinstance(screen, BoardFrame) else None
        screen.pack(fill="both", expand=True)

    def logged_in(self, username: str) -> None:
        self.username = username
        boards_screen = BoardsFrame(self)
        self.show(boards_screen)

    def open_board(self, join_response: dict) -> None:
        self.show(BoardFrame(self, join_response))

    def open_boards(self) -> None:
        self.show(BoardsFrame(self))

    def log_out(self) -> None:
        self.network.close()  # the server forgets who we were
        self.username = ""
        self._create_network_client()
        self.show(LoginFrame(self))

    # ---- messages --------------------------------------------------------------------
    def notify(self, text: str, **options) -> None:
        """Show a short message. `options` are passed to Toasts.show."""
        self.toasts.show(text, **options)

    def show_error(self, text: str) -> None:
        capitalized = text[:1].upper() + text[1:]
        self.toasts.show(capitalized, is_error=True, duration_ms=3800)

    def add_friends_listener(self, callback) -> None:
        self.friends_listeners.append(callback)

    def remove_friends_listener(self, callback) -> None:
        if callback in self.friends_listeners:
            self.friends_listeners.remove(callback)

    def _on_push(self, message: dict) -> None:
        """The server told us something we did not ask for."""
        event = message.get("event")
        if event == "friends_changed":
            for callback in list(self.friends_listeners):  # a copy: listeners may remove themselves
                callback()
        elif event == "invited":
            self._show_invitation(message)
        elif self.board_screen is not None:
            self.board_screen.handle_push(message)

    # ---- invitations -------------------------------------------------------------------
    def _show_invitation(self, message: dict) -> None:
        """Someone invited us to a board. Show a pop-up that can accept it straight away."""
        board_id = message["board_id"]
        self.notify(f"{message['by']} invited you to {message['board_name']}", action_label="Join",
                    on_action=lambda: self.accept_invitation(board_id), duration_ms=15000)
        if isinstance(self.current_screen, BoardsFrame):
            self.current_screen.refresh_invitations()  # it also appears in the list on that screen

    def accept_invitation(self, board_id: int) -> None:
        """Accept an invitation and open the board."""
        def on_accepted(response):
            if not response["ok"]:
                self.show_error(response["error"])
                return
            self.network.request("join_board", on_joined, board_id=board_id)

        def on_joined(response):
            if response["ok"]:
                self.open_board(response)
            else:
                self.show_error(response["error"])

        self.network.request("accept_invitation", on_accepted, board_id=board_id)

    def _on_disconnect(self) -> None:
        self.show(LoginFrame(self))
        self.show_error("Lost the connection to the server. Sign in again to reconnect.")
