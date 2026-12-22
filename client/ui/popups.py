"""Things that appear on top of a screen: short messages ("toasts") and dialog boxes."""
from __future__ import annotations

import tkinter as tk

from client.ui import graphics, motion, theme
from client.ui.widgets import Button, Card


class Toasts:
    """A short message that rises from the bottom and disappears by itself.

    Only one is shown at a time. It can have one clickable word, such as "Undo".
    """

    DURATION_MS = 2800
    DURATION_WITH_ACTION_MS = 5000  # longer, so there is time to click

    def __init__(self, window: tk.Tk):
        self.window = window
        self.bottom_gap = 24  # distance from the bottom edge; screens raise it above their toolbars
        self._box = None
        self._remove_timer = None
        self._animation = None

    def show(self, text: str, action_label: str | None = None, on_action=None, is_error=False,
             duration_ms: int = DURATION_MS) -> None:
        """Show a small message that rises from the bottom, and remove it after `duration_ms`.

        `action_label` adds a clickable word (such as "Undo" or "Join") that calls `on_action`.
        Only one message is shown at a time: a new one replaces the old one.
        """
        self.clear()
        background = theme.DANGER if is_error else theme.TOAST
        box = tk.Frame(self.window, bg=background, padx=theme.px(14), pady=theme.px(8))
        tk.Label(box, text=text, bg=background, fg="#ffffff", font=theme.font(13), wraplength=theme.px(460),
                 justify="left").pack(side="left")

        if action_label:
            link = tk.Label(box, text=action_label, bg=background, fg="#a9bcff",
                            font=theme.font(13, "semibold"), cursor="hand2")
            link.pack(side="left", padx=(theme.px(14), 0))

            def click_action(_event):
                self.clear()
                on_action()
            link.bind("<ButtonRelease-1>", click_action)
            duration_ms = max(duration_ms, self.DURATION_WITH_ACTION_MS)

        box.update_idletasks()
        graphics.clip_to_rounded_corners(box, box.winfo_reqwidth(), box.winfo_reqheight(), theme.px(10))
        self._box = box
        final_y = -theme.px(self.bottom_gap)

        def rise(progress):
            still_to_go = round((1 - progress) * theme.px(24))
            box.place(relx=0.5, rely=1.0, y=final_y + still_to_go, anchor="s")  # s = bottom middle
            box.lift()

        self._animation = motion.Animation(box, 220, rise)
        self._remove_timer = self.window.after(duration_ms, self.clear)

    def clear(self) -> None:
        if self._remove_timer:
            self.window.after_cancel(self._remove_timer)
        if self._animation:
            self._animation.cancel()
        if self._box is not None:
            self._box.destroy()
        self._box = None
        self._remove_timer = None
        self._animation = None


class Dialog:
    """A box in the middle of the window that must be answered or closed (Esc or X).

    Usage:
        dialog = Dialog(app, "Title", "Explanation")
        ...add widgets to dialog.body, and buttons to dialog.button_row()...
        dialog.open()
    """

    current: "Dialog | None" = None  # only one dialog can be open

    def __init__(self, window: tk.Tk, title: str, message: str = "", width=340):
        if Dialog.current:
            Dialog.current.close()
        Dialog.current = self
        self.window = window
        self._widget_focused_before = window.focus_get()

        screen = getattr(window, "current_screen", None)
        color_behind = screen.cget("bg") if screen else theme.CANVAS
        self.card = Card(window, padding=20, width=width, shadow=0, radius=16)
        self.card.config(bg=color_behind)
        self.card.color_behind = color_behind
        self.body = self.card.body

        header = tk.Frame(self.body, bg=theme.SURFACE)
        header.pack(fill="x")
        tk.Label(header, text=title, bg=theme.SURFACE, fg=theme.TEXT,
                 font=theme.font(17, "semibold")).pack(side="left")
        Button(header, icon="close", kind="ghost", height=28, command=self.close).pack(side="right")
        if message:
            tk.Label(self.body, text=message, bg=theme.SURFACE, fg=theme.TEXT_MUTED, font=theme.font(13),
                     justify="left", wraplength=theme.px(width)).pack(anchor="w", pady=(theme.px(6), 0))

    def button_row(self) -> tk.Frame:
        row = tk.Frame(self.body, bg=theme.SURFACE)
        row.pack(fill="x", pady=(theme.px(18), 0))
        return row

    def open(self, focus: tk.Widget | None = None) -> None:
        """Show the dialog and put the keyboard cursor on `focus`."""
        self.card.fit_now()

        def settle(progress):  # slides up the last few pixels into place
            still_to_go = round((1 - progress) * theme.px(8))
            self.card.place(relx=0.5, rely=0.47, y=still_to_go, anchor="center")

        motion.Animation(self.card, 200, settle)
        tk.Misc.tkraise(self.card)  # bring to the front (Canvas uses "tkraise" for something else)
        self.card.bind_all("<Escape>", lambda event: self.close())
        (focus or self.card).focus_set()
        try:
            self.card.grab_set()  # clicks outside the dialog are ignored while it is open
        except tk.TclError:
            pass

    def close(self) -> None:
        if Dialog.current is self:
            Dialog.current = None
        try:
            self.card.unbind_all("<Escape>")
            self.card.grab_release()
            self.card.destroy()
            previous = self._widget_focused_before
            if previous is not None and previous.winfo_exists():
                previous.focus_set()
        except tk.TclError:  # the window is already closing
            pass
