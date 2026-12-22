"""A scrollable list of people, grouped under headings. Used by the friends panel and by
the invite dialog, so both look the same.

What to show is described with plain dictionaries, so the code that uses this list never
has to build any widgets itself:

    sections = [
        {"title": "Friends · online", "rows": [row, row, ...]},
        {"title": "Friends · offline", "rows": [...]},
    ]

    row = {
        "name": "Dana",
        "subtitle": "Online",          # the small grey line under the name
        "online": True,                # True = green dot, False = grey dot
        "dimmed": False,               # True = shown in lighter text (used for offline people)
        "actions": [                   # buttons at the right of the row
            {"text": "Invite", "kind": "primary", "icon": None, "enabled": True, "command": some_function},
        ],
    }
"""
from __future__ import annotations

import time
import tkinter as tk

from client.ui import graphics, theme
from client.ui.widgets import Button

AVATAR_SIZE = 38  # pixels, the coloured circle with the first letter
STATUS_DOT_SIZE = 11  # pixels, the green or grey online dot
SECONDS_PER_MINUTE, SECONDS_PER_HOUR, SECONDS_PER_DAY = 60, 3600, 86400


def describe_last_seen(last_seen: float | None, now: float | None = None) -> str:
    """Words for when someone was last here. `last_seen` is seconds since 1970 (or None)."""
    if not last_seen:
        return "Offline"
    seconds_ago = (now if now is not None else time.time()) - last_seen
    if seconds_ago < SECONDS_PER_MINUTE:
        return "Last seen just now"
    if seconds_ago < SECONDS_PER_HOUR:
        return f"Last seen {int(seconds_ago // SECONDS_PER_MINUTE)} min ago"
    if seconds_ago < SECONDS_PER_DAY:
        return f"Last seen {int(seconds_ago // SECONDS_PER_HOUR)} h ago"
    return f"Last seen {int(seconds_ago // SECONDS_PER_DAY)} d ago"


class PeopleList(tk.Frame):
    def __init__(self, parent, background: str):
        super().__init__(parent, bg=background)
        self._background = background
        # Tk cannot scroll a Frame, so the rows live in a Frame placed inside a Canvas, which can scroll.
        self._canvas = tk.Canvas(self, bg=background, highlightthickness=0, width=1)
        self._canvas.pack(fill="both", expand=True)
        self._content = tk.Frame(self._canvas, bg=background)
        self._content_window = self._canvas.create_window(0, 0, anchor="nw", window=self._content)
        self._canvas.bind("<Configure>", lambda event: self._canvas.itemconfigure(self._content_window,
                                                                                   width=event.width))
        self._content.bind("<Configure>", lambda event: self._canvas.configure(
            scrollregion=(0, 0, 0, event.height)))
        self._scroll_with_wheel(self._canvas)
        self._scroll_with_wheel(self._content)

    # ---- showing people ---------------------------------------------------------------------
    def show(self, sections: list, empty_text: str) -> None:
        """Replace everything in the list. `empty_text` appears when there are no rows at all."""
        for child in self._content.winfo_children():
            child.destroy()
        self._canvas.yview_moveto(0)

        if not any(section["rows"] for section in sections):
            label = tk.Label(self._content, text=empty_text, bg=self._background, fg=theme.TEXT_MUTED,
                             font=theme.font(13), justify="left", wraplength=theme.px(300))
            label.pack(anchor="w", pady=theme.px(14))
            self._scroll_with_wheel(label)
            return

        for section in sections:
            if section["rows"]:
                self._add_heading(section["title"], len(section["rows"]))
                for row in section["rows"]:
                    self._add_row(row)

    def _add_heading(self, title: str, count: int) -> None:
        heading = tk.Frame(self._content, bg=self._background)
        heading.pack(fill="x", pady=(theme.px(12), theme.px(2)))
        tk.Label(heading, text=title.upper(), bg=self._background, fg=theme.TEXT_MUTED,
                 font=theme.font(11, "semibold")).pack(side="left")
        tk.Label(heading, text=str(count), bg=self._background, fg=theme.TEXT_FAINT,
                 font=theme.font(11)).pack(side="right")
        self._scroll_with_wheel(heading)

    def _add_row(self, row: dict) -> None:
        frame = tk.Frame(self._content, bg=self._background)
        frame.pack(fill="x", pady=theme.px(4))
        frame.columnconfigure(1, weight=1)  # the name column takes the free space

        avatar = self._make_avatar(frame, row["name"], row["online"])
        avatar.grid(row=0, column=0, rowspan=2, padx=(0, theme.px(10)))

        text_color = theme.TEXT_MUTED if row.get("dimmed") else theme.TEXT
        name_label = tk.Label(frame, text=row["name"], bg=self._background, fg=text_color,
                              font=theme.font(14, "semibold"), anchor="w")
        name_label.grid(row=0, column=1, sticky="sw")
        subtitle_label = tk.Label(frame, text=row.get("subtitle", ""), bg=self._background, fg=theme.TEXT_MUTED,
                                  font=theme.font(12), anchor="w")
        subtitle_label.grid(row=1, column=1, sticky="nw")

        buttons = tk.Frame(frame, bg=self._background)
        buttons.grid(row=0, column=2, rowspan=2, padx=(theme.px(8), 0))
        for action in row.get("actions", []):
            button = Button(buttons, action["text"], command=action["command"], kind=action.get("kind", "secondary"),
                            icon=action.get("icon"), height=30, size=12, radius=8)
            if not action.get("enabled", True):
                button.change(enabled=False)
            button.pack(side="left", padx=(theme.px(4), 0))

        for part in (frame, avatar, name_label, subtitle_label, buttons):
            self._scroll_with_wheel(part)

    def _make_avatar(self, parent, name: str, online: bool | None) -> tk.Canvas:
        """A coloured circle with the person's first letter, and a dot for online or offline."""
        size = theme.px(AVATAR_SIZE)
        canvas = tk.Canvas(parent, width=size, height=size, bg=self._background, highlightthickness=0)
        circle = graphics.rounded_rectangle(size, size, size // 2, theme.person_color(name), self._background)
        canvas.image = circle  # keeps the image alive
        canvas.create_image(0, 0, anchor="nw", image=circle)
        canvas.create_text(size / 2, size / 2, text=name[:1].upper(), fill="#ffffff", font=theme.font(14, "semibold"))
        if online is not None:
            dot = theme.px(STATUS_DOT_SIZE)
            canvas.create_oval(size - dot, size - dot, size, size, fill=theme.SUCCESS if online else theme.TEXT_FAINT,
                               outline=self._background, width=theme.px(2))
        return canvas

    # ---- scrolling -----------------------------------------------------------------------------
    def _scroll_with_wheel(self, widget: tk.Misc) -> None:
        def on_wheel(event):
            if self._content.winfo_height() > self._canvas.winfo_height():  # only when there is more to see
                self._canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

        widget.bind("<MouseWheel>", on_wheel)
