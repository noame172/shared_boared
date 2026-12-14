"""The first screen: sign in, or create an account.

What happens when you press the button:
    submit -> connect to the server -> (create the account) -> log in -> app.logged_in
"""
from __future__ import annotations

import threading
import tkinter as tk

from client.ui import theme
from client.ui.widgets import Button, Card, Field
from security import validate_credentials

FIELD_WIDTH = 320


class LoginFrame(tk.Frame):
    def __init__(self, app):
        super().__init__(app, bg=theme.CANVAS)
        self.app = app
        self.mode = "login"  # "login" or "register"
        self.busy = False  # True while waiting for the server
        self.auto_register_tried = False
        # A StringVar holds the text of one input; reading it gives what was typed.
        self.host_text = tk.StringVar(value=app.host)
        self.port_text = tk.StringVar(value=str(app.port))
        self.username_text = tk.StringVar(value=app.auto_login.get("user") or "")
        self.password_text = tk.StringVar(value=app.auto_login.get("password") or "")

        self._build()
        self.set_mode("login")
        # Put the cursor in the first empty box once the screen is up.
        first_field = self.password_field if self.username_text.get() else self.username_field
        self.after(50, first_field.entry.focus_set)

    # ---- building the screen -----------------------------------------------------------
    def _build(self) -> None:
        card = Card(self, padding=28, width=FIELD_WIDTH, radius=18, shadow=20)
        card.place(relx=0.5, rely=0.48, anchor="center")
        body = card.body
        tk.Label(body, text="Shared Board", font=theme.font(26, "semibold"), bg=theme.SURFACE,
                 fg=theme.TEXT).pack(anchor="w")
        tk.Label(body, text="Think on one page, together.", font=theme.font(14), bg=theme.SURFACE,
                 fg=theme.TEXT_MUTED).pack(anchor="w", pady=(0, theme.px(20)))

        self._build_tabs(body)
        self.username_field = self._build_field(body, "Username", self.username_text, "3–20 letters, digits or _")
        self.password_field = self._build_field(body, "Password", self.password_text, "At least 8 characters",
                                                secret=True)
        self.message_label = tk.Label(body, text="", fg=theme.DANGER, bg=theme.SURFACE, font=theme.font(12),
                                      wraplength=theme.px(FIELD_WIDTH), justify="left", anchor="w")
        self.message_label.pack(fill="x", pady=(theme.px(8), theme.px(4)))
        self.submit_button = Button(body, "Sign in", kind="primary", height=42, size=14, command=self.submit)
        self.submit_button.pack(fill="x")
        self._build_server_settings(body)
        card.fit_now()

    def _build_tabs(self, parent) -> None:
        tabs = tk.Frame(parent, bg=theme.SURFACE)
        tabs.pack(fill="x", pady=(0, theme.px(16)))
        self.tab_buttons = {}
        for column, (mode, label) in enumerate((("login", "Sign in"), ("register", "Create account"))):
            tabs.columnconfigure(column, weight=1, uniform="tab")  # two equally wide columns
            # `chosen=mode` remembers this loop's value inside the function.
            button = Button(tabs, label, kind="ghost", command=lambda chosen=mode: self.set_mode(chosen))
            button.grid(row=0, column=column, sticky="ew", padx=theme.px(2))
            self.tab_buttons[mode] = button

    def _build_field(self, parent, label: str, variable: tk.StringVar, hint: str, secret=False) -> Field:
        header = tk.Frame(parent, bg=theme.SURFACE)
        header.pack(fill="x", pady=(0, theme.px(5)))
        tk.Label(header, text=label, bg=theme.SURFACE, fg=theme.TEXT,
                 font=theme.font(12, "semibold")).pack(side="left")
        field = Field(parent, variable, hint, width=FIELD_WIDTH, secret=secret, on_submit=self.submit)
        if secret:
            self._add_show_password_link(header, field)
        field.pack(fill="x", pady=(0, theme.px(12)))
        return field

    def _add_show_password_link(self, header, field: Field) -> None:
        link = tk.Label(header, text="Show", bg=theme.SURFACE, fg=theme.ACCENT, font=theme.font(12),
                        cursor="hand2")
        link.pack(side="right")

        def toggle(_event):
            now_hidden = field.toggle_secret()
            link.config(text="Show" if now_hidden else "Hide")

        link.bind("<Button-1>", toggle)

    def _build_server_settings(self, parent) -> None:
        """Server address and port. Hidden until asked for, since few people need them."""
        self.server_row = tk.Frame(parent, bg=theme.SURFACE)
        for label, variable, width, gap in (("Server", self.host_text, 220, 10), ("Port", self.port_text, 90, 0)):
            column = tk.Frame(self.server_row, bg=theme.SURFACE)
            column.pack(side="left", padx=(0, theme.px(gap)))
            tk.Label(column, text=label, bg=theme.SURFACE, fg=theme.TEXT_MUTED, font=theme.font(12)).pack(anchor="w")
            Field(column, variable, width=width, height=36, on_submit=self.submit).pack()
        Button(parent, "Server settings", kind="ghost", height=30, size=12,
               command=self.toggle_server_settings).pack(anchor="w", pady=(theme.px(12), 0))

    def toggle_server_settings(self) -> None:
        if self.server_row.winfo_manager():  # non-empty when it is currently shown
            self.server_row.pack_forget()
        else:
            self.server_row.pack(fill="x", pady=(theme.px(8), 0))

    # ---- state ----------------------------------------------------------------------------
    def _button_label(self) -> str:
        return "Sign in" if self.mode == "login" else "Create account"

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        for tab_mode, button in self.tab_buttons.items():
            button.change(selected=tab_mode == mode)
        self.submit_button.change(text=self._button_label())
        self.show_message("")

    def show_message(self, text: str, bad_field: Field | None = None) -> None:
        """Show a problem under the form and outline the field it is about."""
        self.message_label.config(text=text[:1].upper() + text[1:])
        for field in (self.username_field, self.password_field):
            field.set_invalid(field is bad_field)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        label = "Connecting…" if busy else self._button_label()
        self.submit_button.change(text=label, enabled=not busy)

    def _stop_with_error(self, text: str, bad_field: Field | None = None) -> None:
        self._set_busy(False)
        self.show_message(text, bad_field)

    # ---- signing in, step by step -----------------------------------------------------------
    def submit(self, automatic: bool = False) -> None:
        """`automatic` is True for the demo, which creates the account if it does not exist."""
        if self.busy:
            return
        username = self.username_text.get().strip()
        password = self.password_text.get()
        host = self.host_text.get().strip()

        if not self.port_text.get().strip().isdigit():
            return self.show_message("Port must be a number")
        port = int(self.port_text.get())
        if not username:
            return self.show_message("Enter a username", self.username_field)
        if not password:
            return self.show_message("Enter a password", self.password_field)
        if self.mode == "register":
            # The server checks this too; checking here just gives a faster answer.
            try:
                validate_credentials(username, password)
            except ValueError as error:
                bad_field = self.password_field if "password" in str(error) else self.username_field
                return self.show_message(str(error), bad_field)

        self.show_message("")
        self._set_busy(True)
        self.auto_register_tried = False
        action = self.mode

        def connect_in_background():
            # Connecting can take seconds, so it runs on its own thread to keep the window
            # responsive. Results go back to the main thread through app.inbox.
            try:
                if not self.app.network.connected:
                    self.app.network.connect(host, port)
            except Exception as error:
                problem = f"Can't reach {host}:{port}. Is the server running? ({error})"
                self.app.inbox.put(lambda: self._stop_with_error(problem))
                return
            self.app.inbox.put(lambda: self._after_connecting(action, username, password, automatic))

        threading.Thread(target=connect_in_background, daemon=True).start()

    def _after_connecting(self, action: str, username: str, password: str, automatic: bool) -> None:
        if action == "register":
            self._create_account(username, password)
        else:
            self._log_in(username, password, automatic)

    def _create_account(self, username: str, password: str) -> None:
        def on_response(response):
            if response["ok"]:
                self._log_in(username, password, automatic=False)
            else:
                self._stop_with_error(response["error"], self.username_field)

        self.app.network.request("register", on_response, username=username, password=password)

    def _log_in(self, username: str, password: str, automatic: bool) -> None:
        def on_response(response):
            if response["ok"]:
                self.app.logged_in(response["username"])
                return
            wrong_credentials = response.get("code") == "autherror"
            if automatic and wrong_credentials and not self.auto_register_tried:
                self.auto_register_tried = True  # only once, to avoid going round in circles
                self._create_account(username, password)
                return
            self._stop_with_error(response["error"], self.password_field)

        self.app.network.request("login", on_response, username=username, password=password)
