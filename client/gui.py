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
    def __init__(self, host: str, port: int, certificate_file: str, auto_login: dict | None = None,
                 title_suffix=""):
        theme.enable_dpi_awareness()  # must be before the window is created
        super().__init__()
        theme.init(self)
        graphics.clear_cache()  # images belong to one window
        self.title("Shared Board" + title_suffix)

        width = min(theme.px(1180), self.winfo_screenwidth())
        height = min(theme.px(760), self.winfo_screenheight() - theme.px(80))  # leave room for the taskbar
        self.geometry(f"{width}x{height}")
        self.minsize(theme.px(880), theme.px(580))
        self.configure(bg=theme.CANVAS)

        self.host = host
        self.port = port
        self.certificate_file = certificate_file
        self.auto_login = auto_login or {}  # values given on the command line
        self.inbox: queue.Queue = queue.Queue()
        self.username = ""
        self.current_screen: tk.Frame | None = None
        self.board_screen: BoardFrame | None = None  # set only while a board is open
        self.toasts = Toasts(self)

        self._create_network_client()
        self.show(LoginFrame(self))
        self.after(INBOX_CHECK_MS, self._run_network_callbacks)
        if self.auto_login.get("user"):
            self.after(300, lambda: self.current_screen.submit(automatic=True))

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
        if self.auto_login.get("board"):  # used by the demo to jump straight into a board
            boards_screen.join_by_name(self.auto_login.pop("board"))

    def open_board(self, join_response: dict) -> None:
        self.show(BoardFrame(self, join_response))

    def open_boards(self) -> None:
        self.show(BoardsFrame(self))

    def log_out(self) -> None:
        self.network.close()  # the server forgets who we were
        self.username = ""
        self.auto_login = {}
        self._create_network_client()
        self.show(LoginFrame(self))

    # ---- messages --------------------------------------------------------------------
    def notify(self, text: str, **options) -> None:
        """Show a short message. `options` are passed to Toasts.show."""
        self.toasts.show(text, **options)

    def show_error(self, text: str) -> None:
        capitalized = text[:1].upper() + text[1:]
        self.toasts.show(capitalized, is_error=True, duration_ms=3800)

    def _on_push(self, message: dict) -> None:
        """The server told us something we did not ask for."""
        if self.board_screen is not None:
            self.board_screen.handle_push(message)

    def _on_disconnect(self) -> None:
        self.show(LoginFrame(self))
        self.show_error("Lost the connection to the server. Sign in again to reconnect.")
