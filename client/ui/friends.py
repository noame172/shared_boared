"""The friends panel: a drawer that slides in from the right of the "Your boards" screen.

It has two tabs. "Friends" lists your friends, online ones first. "Requests" lists the
people who asked to be your friend (you can accept or decline) and the people you asked.
A friend request has to be accepted by the other person, so nobody can add you on their own.
"""
from __future__ import annotations

import tkinter as tk

from client.ui import motion, theme
from client.ui.people_list import PeopleList, describe_last_seen
from client.ui.widgets import Button, Field

PANEL_WIDTH = 340  # pixels, before display scaling
OPEN_MS, CLOSE_MS = 260, 180  # closing is quicker: the user has already decided
FRIENDS_TAB, REQUESTS_TAB = "friends", "requests"


class FriendsPanel(tk.Frame):
    """The friends drawer that slides in over the "Your boards" screen.
    """

    def __init__(self, parent, app, on_request_count_changed):
        """`on_request_count_changed(count)` is called with the number of requests waiting
        for an answer, so the screen can show it as a badge."""
        super().__init__(parent, bg=theme.SURFACE)
        self.app = app
        self._on_request_count_changed = on_request_count_changed
        self.is_open = False
        self.visible_part = 0.0  # 0 = hidden, 1 = fully out; in between while sliding
        self.tab = FRIENDS_TAB
        self.data = {"friends": [], "incoming": [], "outgoing": []}
        self._animation = None
        self._build()
        app.add_friends_listener(self._on_friends_changed)
        self.bind("<Destroy>", self._on_destroy)

    def _on_destroy(self, event) -> None:
        if event.widget is self:  # <Destroy> also fires for every widget inside
            self.app.remove_friends_listener(self._on_friends_changed)

    # ---- building -------------------------------------------------------------------------
    def _build(self) -> None:
        tk.Frame(self, bg=theme.BORDER, width=theme.px(1)).pack(side="left", fill="y")  # the left edge line
        main = tk.Frame(self, bg=theme.SURFACE)
        main.pack(side="left", fill="both", expand=True, padx=theme.px(18), pady=theme.px(16))

        header = tk.Frame(main, bg=theme.SURFACE)
        header.pack(fill="x")
        tk.Label(header, text="Friends", font=theme.font(17, "semibold"), bg=theme.SURFACE,
                 fg=theme.TEXT).pack(side="left")
        Button(header, icon="close", kind="ghost", height=30, command=self.close).pack(side="right")

        tabs = tk.Frame(main, bg=theme.SURFACE)
        tabs.pack(fill="x", pady=(theme.px(12), 0))
        self.friends_tab_button = Button(tabs, "Friends", kind="ghost", height=32, command=lambda: self._choose_tab(FRIENDS_TAB))
        self.friends_tab_button.pack(side="left")
        self.requests_tab_button = Button(tabs, "Requests", kind="ghost", height=32,
                                          command=lambda: self._choose_tab(REQUESTS_TAB))
        self.requests_tab_button.pack(side="left", padx=(theme.px(4), 0))

        add_row = tk.Frame(main, bg=theme.SURFACE)
        add_row.pack(fill="x", pady=(theme.px(12), 0))
        self.username_text = tk.StringVar()
        self.username_field = Field(add_row, self.username_text, "Add by username", width=210, height=36,
                                    on_submit=self.send_request)
        self.username_field.pack(side="left")
        Button(add_row, "Add", kind="primary", height=36, command=self.send_request).pack(side="left",
                                                                                          padx=(theme.px(8), 0))
        self.message_label = tk.Label(main, text="", bg=theme.SURFACE, fg=theme.DANGER, font=theme.font(12),
                                      anchor="w", justify="left", wraplength=theme.px(PANEL_WIDTH - 40))
        self.message_label.pack(fill="x", pady=(theme.px(4), 0))

        self.people = PeopleList(main, theme.SURFACE)
        self.people.pack(fill="both", expand=True, pady=(theme.px(4), 0))
        self._paint_tabs()

    # ---- opening and closing ---------------------------------------------------------------
    def toggle(self) -> None:
        if self.is_open:
            self.close()
        else:
            self.open()

    def open(self) -> None:
        self.is_open = True
        self.refresh()
        self._slide_to(1.0, OPEN_MS)

    def close(self) -> None:
        self.is_open = False
        self._slide_to(0.0, CLOSE_MS)

    def _slide_to(self, target: float, duration_ms: int) -> None:
        if self._animation:
            self._animation.cancel()
        start = self.visible_part  # continue from where it is, even half way

        def step(progress):
            self.visible_part = start + (target - start) * progress
            self._place_on_screen()

        self._animation = motion.Animation(self, duration_ms, step, motion.EASE_DRAWER)

    def _place_on_screen(self) -> None:
        if self.visible_part <= 0.001:
            self.place_forget()
            return
        width = theme.px(PANEL_WIDTH)
        # relx=1.0 is the right edge; a negative x pulls the panel into view.
        self.place(relx=1.0, x=-round(width * self.visible_part), y=0, width=width, relheight=1.0)
        self.tkraise()

    # ---- the data ------------------------------------------------------------------------------
    def refresh(self) -> None:
        def on_response(response):
            if not self.winfo_exists() or not response.get("ok"):
                return
            self.data = response
            self._on_request_count_changed(len(response["incoming"]))
            self._render()

        self.app.network.request("list_friends", on_response)

    def refresh_request_count(self) -> None:
        """Update only the badge on the Friends button (the panel itself may be closed)."""
        if not self.is_open:
            self.refresh()

    def _on_friends_changed(self) -> None:
        """A friend came online or went offline, or someone sent or answered a request."""
        self.refresh()

    def _choose_tab(self, tab: str) -> None:
        self.tab = tab
        self.message_label.config(text="")
        self._paint_tabs()
        self._render()

    def _paint_tabs(self) -> None:
        self.friends_tab_button.change(selected=self.tab == FRIENDS_TAB)
        request_count = len(self.data["incoming"])
        self.requests_tab_button.change(text=f"Requests ({request_count})" if request_count else "Requests",
                                        selected=self.tab == REQUESTS_TAB)

    # ---- drawing the lists -------------------------------------------------------------------------
    def _render(self) -> None:
        self._paint_tabs()
        if self.tab == FRIENDS_TAB:
            self._render_friends()
        else:
            self._render_requests()

    def _render_friends(self) -> None:
        online_rows, offline_rows = [], []
        for friend in self.data["friends"]:
            row = {
                "name": friend["username"],
                "subtitle": "Online" if friend["online"] else describe_last_seen(friend["last_seen"]),
                "online": friend["online"],
                "dimmed": not friend["online"],
                "actions": [{"text": "Remove", "kind": "ghost",
                             "command": lambda name=friend["username"]: self._remove(name, "removed from your friends")}],
            }
            (online_rows if friend["online"] else offline_rows).append(row)
        sections = [{"title": "Online", "rows": online_rows}, {"title": "Offline", "rows": offline_rows}]
        self.people.show(sections, "No friends yet. Type a username above and press Add.")

    def _render_requests(self) -> None:
        incoming = [{
            "name": name, "subtitle": "Wants to be your friend", "online": None,
            "actions": [{"text": "Accept", "kind": "primary", "command": lambda name=name: self._answer(name, True)},
                        {"text": "Decline", "kind": "ghost", "command": lambda name=name: self._answer(name, False)}],
        } for name in self.data["incoming"]]
        outgoing = [{
            "name": name, "subtitle": "Waiting for an answer", "online": None, "dimmed": True,
            "actions": [{"text": "Cancel", "kind": "ghost",
                         "command": lambda name=name: self._remove(name, "request cancelled")}],
        } for name in self.data["outgoing"]]
        sections = [{"title": "Asked you", "rows": incoming}, {"title": "You asked", "rows": outgoing}]
        self.people.show(sections, "No requests. When someone adds you, it shows up here.")

    # ---- things the user does -----------------------------------------------------------------------
    def send_request(self) -> None:
        username = self.username_text.get().strip()
        if not username:
            self.message_label.config(text="Type the username of the person you want to add.")
            return

        def on_response(response):
            if not self.winfo_exists():
                return
            if not response["ok"]:
                error = response["error"]
                self.message_label.config(text=error[:1].upper() + error[1:])
                return
            self.message_label.config(text="")
            self.username_text.set("")
            if response["became_friends"]:
                self.app.notify(f"You and {response['username']} are now friends")
            else:
                self.app.notify(f"Request sent to {response['username']}")
            self.refresh()

        self.app.network.request("add_friend", on_response, username=username)

    def _answer(self, username: str, accept: bool) -> None:
        def on_response(response):
            if response["ok"]:
                self.app.notify(f"You and {username} are now friends" if accept else f"Declined {username}'s request")
            else:
                self.app.show_error(response["error"])
            if self.winfo_exists():
                self.refresh()

        self.app.network.request("answer_friend", on_response, username=username, accept=accept)

    def _remove(self, username: str, result_text: str) -> None:
        def on_response(response):
            if response["ok"]:
                self.app.notify(f"{username} {result_text}")
            else:
                self.app.show_error(response["error"])
            if self.winfo_exists():
                self.refresh()

        self.app.network.request("remove_friend", on_response, username=username)
