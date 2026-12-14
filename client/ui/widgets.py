"""The building blocks of the screens: buttons, text fields, cards and tooltips.

Tkinter's own widgets cannot have rounded corners, so these are drawn on a `Canvas`
(a blank area you can draw on) and react to the mouse and keyboard themselves.
"""
from __future__ import annotations

import time
import tkinter as tk
from tkinter import font as tkfont
from typing import NamedTuple

from client.ui import graphics, theme


class ButtonStyle(NamedTuple):
    fill: str | None  # None = see-through: use the colour behind the button
    hover: str  # fill while the mouse is over it
    text: str
    border: str | None


BUTTON_STYLES = {
    "primary": ButtonStyle(theme.ACCENT, theme.ACCENT_HOVER, "#ffffff", None),  # the main action
    "secondary": ButtonStyle(theme.SURFACE, theme.SUNKEN, theme.TEXT, theme.BORDER),
    "ghost": ButtonStyle(None, theme.HOVER, theme.TEXT, None),  # no background until hovered
    "danger": ButtonStyle(theme.DANGER, "#a82e27", "#ffffff", None),
}


class Button(tk.Canvas):
    """A rounded button. It works with the mouse, and with Tab + Enter or Space."""

    def __init__(self, parent, text="", command=None, kind="secondary", icon=None, width=None,
                 height=36, radius=8, tooltip=None, size=13):
        self.color_behind = parent.cget("bg")
        self.text = text
        self.command = command  # the function called on click
        self.kind = kind  # a key of BUTTON_STYLES
        self.icon_name = icon
        self.text_font = theme.font(size, "normal" if kind == "ghost" else "semibold")
        self.pixel_height = theme.px(height)
        self.radius = theme.px(radius)
        self.fixed_width = width
        super().__init__(parent, height=self.pixel_height, width=self._width_needed(), bg=self.color_behind,
                         highlightthickness=0, bd=0, takefocus=1, cursor="hand2")
        self.hovered = False
        self.pressed = False
        self.focused = False  # reached with the Tab key
        self.selected = False  # e.g. the tool currently in use
        self.enabled = True
        self.tooltip_text = tooltip

        self.bind("<Enter>", self._on_mouse_enter)  # <Enter> = the mouse moved onto it
        self.bind("<Leave>", self._on_mouse_leave)
        self.bind("<ButtonPress-1>", self._on_mouse_down)  # button 1 = left
        self.bind("<ButtonRelease-1>", self._on_mouse_up)
        self.bind("<FocusIn>", lambda event: self._set_focused(True))
        self.bind("<FocusOut>", lambda event: self._set_focused(False))
        self.bind("<Return>", self._on_key)  # <Return> = the Enter key
        self.bind("<space>", self._on_key)
        self.bind("<Configure>", lambda event: self.paint())  # redraw when resized

    def _text_width(self) -> int:
        return tkfont.Font(font=self.text_font).measure(self.text)

    def _width_needed(self) -> int:
        if self.fixed_width:
            return theme.px(self.fixed_width)
        width = self._text_width() if self.text else 0
        if self.icon_name:
            width += theme.px(18)
            if self.text:
                width += theme.px(7)  # gap between icon and text
        padding = theme.px(28 if self.text else 14)
        return max(self.pixel_height, width + padding)  # never narrower than it is tall

    def change(self, text=None, enabled=None, selected=None, kind=None) -> None:
        """Change how the button looks. Arguments left as None stay as they are."""
        if kind is not None:
            self.kind = kind
        if text is not None and text != self.text:
            self.text = text
            self.config(width=self._width_needed())
        if enabled is not None:
            self.enabled = enabled
            self.config(cursor="hand2" if enabled else "arrow")
        if selected is not None:
            self.selected = selected
        self.paint()

    def paint(self) -> None:
        """Draw the button from scratch according to its current state."""
        # Before the window is shown, Tk reports a width of 1; use the requested width then.
        width = self.winfo_width() if self.winfo_width() > 1 else int(self.cget("width"))
        height = self.pixel_height
        fill, text_color, border = self._colors()

        # While pressed, draw it 1 pixel smaller on each side: it looks pushed in.
        inset = theme.px(1) if self.pressed and self.enabled else 0
        self.delete("all")
        # Images must be stored on self, or Python throws them away and they disappear.
        self._background_image = graphics.rounded_rectangle(
            width - 2 * inset, height - 2 * inset, self.radius, fill, self.color_behind, border)
        self.create_image(inset, inset, anchor="nw", image=self._background_image)  # nw = top-left

        center_x, center_y = width / 2, height / 2
        if not self.icon_name:
            if self.text:
                self.create_text(center_x, center_y, text=self.text, fill=text_color, font=self.text_font)
            return

        icon_size = theme.px(18)
        self._icon_image = graphics.icon(self.icon_name, icon_size, text_color, fill)
        if not self.text:
            self.create_image(center_x, center_y, image=self._icon_image)
            return
        gap = theme.px(7)
        left = (width - (icon_size + gap + self._text_width())) / 2  # centre icon and text together
        self.create_image(left, center_y, anchor="w", image=self._icon_image)  # w = left middle
        self.create_text(left + icon_size + gap, center_y, anchor="w", text=self.text, fill=text_color,
                         font=self.text_font)

    def _colors(self) -> tuple:
        """(fill, text colour, border) for the current state."""
        style = BUTTON_STYLES[self.kind]
        fill = style.fill or self.color_behind
        hover = style.hover
        text_color = style.text
        border = style.border
        if self.selected:
            fill, hover, text_color = theme.ACCENT_SOFT, theme.ACCENT_SOFT, theme.ACCENT
        if self.enabled and (self.hovered or self.pressed):
            fill = hover
        if not self.enabled:
            text_color = theme.mix(text_color, fill, 0.6)  # faded
        if self.focused:  # a visible ring for keyboard users
            border = "#0f1f5c" if self.kind == "primary" else theme.ACCENT
        return fill, text_color, border

    def _set_focused(self, focused: bool) -> None:
        self.focused = focused
        self.paint()

    def _on_mouse_enter(self, _event) -> None:
        self.hovered = True
        self.paint()
        if self.tooltip_text:
            tooltips.show_later(self, self.tooltip_text)

    def _on_mouse_leave(self, _event) -> None:
        self.hovered = False
        self.pressed = False
        self.paint()
        tooltips.hide()

    def _on_mouse_down(self, _event) -> None:
        tooltips.hide()
        if self.enabled:
            self.pressed = True
            self.paint()

    def _on_mouse_up(self, event) -> None:
        was_pressed = self.pressed
        self.pressed = False
        self.paint()
        released_over_button = 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.pixel_height
        if was_pressed and released_over_button:  # dragging away before releasing cancels the click
            self.invoke()

    def _on_key(self, _event) -> str:
        self.invoke()
        return "break"  # tells Tk that nobody else should handle this key press

    def invoke(self) -> None:
        """Do what clicking the button does."""
        if self.enabled and self.command:
            self.command()


class Tooltips:
    """The small label that appears when the mouse rests on a button.

    The first one waits a moment, so it does not flash while you just pass over. Moving
    along a toolbar right after that shows the next ones immediately.
    """

    DELAY_MS = 450
    INSTANT_WINDOW_SECONDS = 0.6  # "right after" means within this time

    def __init__(self):
        self._label = None  # the tooltip on screen
        self._pending = None  # Tk's id of a tooltip waiting to appear
        self._owner = None  # the widget it belongs to
        self._last_hidden_at = 0.0

    def show_later(self, widget, text: str) -> None:
        self.hide()
        recently_shown = time.time() - self._last_hidden_at < self.INSTANT_WINDOW_SECONDS
        delay = 0 if recently_shown else self.DELAY_MS
        self._owner = widget
        self._pending = widget.after(delay, lambda: self._show(widget, text))

    def _show(self, widget, text: str) -> None:
        self._pending = None
        if not widget.winfo_exists():
            return
        window = widget.winfo_toplevel()
        label = tk.Label(window, text=text, bg=theme.TOAST, fg="#ffffff", font=theme.font(12),
                         padx=theme.px(9), pady=theme.px(4))
        label.update_idletasks()  # makes Tk work out the label's size now
        width, height = label.winfo_reqwidth(), label.winfo_reqheight()
        gap, edge = theme.px(8), theme.px(8)

        # Centred above the widget. "root" positions are on the screen, so subtract the window's.
        x = widget.winfo_rootx() - window.winfo_rootx() + widget.winfo_width() // 2 - width // 2
        y = widget.winfo_rooty() - window.winfo_rooty() - height - gap
        if y < edge:  # no room above, so go below
            y = widget.winfo_rooty() - window.winfo_rooty() + widget.winfo_height() + gap
        x = max(edge, min(x, window.winfo_width() - width - edge))  # keep it inside the window

        label.place(x=x, y=y)
        label.lift()
        self._label = label

    def hide(self) -> None:
        if self._pending and self._owner is not None:
            try:
                self._owner.after_cancel(self._pending)
            except tk.TclError:
                pass
        self._pending = None
        if self._label is not None:
            self._last_hidden_at = time.time()
            try:
                self._label.destroy()
            except tk.TclError:
                pass
            self._label = None


tooltips = Tooltips()  # one shared by the whole app


class Field(tk.Canvas):
    """A rounded one-line text input with a grey hint while it is empty."""

    def __init__(self, parent, variable: tk.StringVar, placeholder="", width=280, height=40, secret=False,
                 on_submit=None):
        """`variable` always holds the typed text. `secret` shows dots, for passwords."""
        self.color_behind = parent.cget("bg")
        super().__init__(parent, width=theme.px(width), height=theme.px(height), bg=self.color_behind,
                         highlightthickness=0, bd=0)
        self.variable = variable
        self.secret = secret
        self.invalid = False
        self.focused = False
        self.entry = tk.Entry(self, textvariable=variable, bd=0, relief="flat", bg=theme.SURFACE, fg=theme.TEXT,
                              insertbackground=theme.TEXT, font=theme.font(14), highlightthickness=0,
                              show="•" if secret else "", selectbackground=theme.ACCENT_SOFT,
                              selectforeground=theme.TEXT)
        self.hint = tk.Label(self, text=placeholder, bg=theme.SURFACE, fg=theme.TEXT_FAINT, font=theme.font(14),
                             bd=0, cursor="xterm")  # xterm = the I-shaped text cursor

        self.bind("<Configure>", lambda event: self._draw())
        self.bind("<Button-1>", lambda event: self.entry.focus_set())
        self.hint.bind("<Button-1>", lambda event: self.entry.focus_set())
        self.entry.bind("<FocusIn>", lambda event: self._set_focused(True))
        self.entry.bind("<FocusOut>", lambda event: self._set_focused(False))
        if on_submit:
            self.entry.bind("<Return>", lambda event: on_submit())

        # Show or hide the hint whenever the text changes.
        self._trace_id = variable.trace_add("write", lambda *args: self._update_hint())
        self.bind("<Destroy>", self._on_destroy)

    def _on_destroy(self, event) -> None:
        if event.widget is self:  # not one of the widgets inside
            self.variable.trace_remove("write", self._trace_id)

    def _set_focused(self, focused: bool) -> None:
        self.focused = focused
        self._draw()

    def set_invalid(self, invalid: bool) -> None:
        """A red border, to point at the field with the problem."""
        self.invalid = invalid
        self._draw()

    def toggle_secret(self) -> bool:
        """Switch between dots and real characters. Returns True if now hidden."""
        self.secret = not self.secret
        self.entry.config(show="•" if self.secret else "")
        return self.secret

    def _draw(self) -> None:
        width, height = self.winfo_width(), self.winfo_height()
        if width < 2:  # not on screen yet
            return
        if self.invalid:
            border = theme.DANGER
        elif self.focused:
            border = theme.ACCENT
        else:
            border = theme.BORDER
        self.delete("all")
        self._background_image = graphics.rounded_rectangle(
            width, height, theme.px(8), theme.SURFACE, self.color_behind, border)
        self.create_image(0, 0, anchor="nw", image=self._background_image)
        self.create_window(theme.px(12), height // 2, anchor="w", window=self.entry,
                           width=width - theme.px(24))
        self._update_hint()

    def _update_hint(self) -> None:
        if self.variable.get():
            self.hint.place_forget()
        else:
            self.hint.place(x=theme.px(14), rely=0.5, anchor="w")  # rely=0.5 = half way down


class Card(tk.Canvas):
    """A rounded box with a border. Put your widgets inside `card.body`.

    The card resizes itself to fit whatever is in the body.

    shadow - size of the soft shadow. 0 is for cards floating over the board: they get
             truly rounded corners instead, so nothing is hidden around them.
    """

    def __init__(self, parent, padding=16, radius=14, shadow=12, fill=theme.SURFACE, width=None):
        self.color_behind = parent.cget("bg")
        super().__init__(parent, bg=self.color_behind, highlightthickness=0, bd=0, width=1, height=1)
        self.padding = theme.px(padding)
        self.radius = theme.px(radius)
        self.shadow = theme.px(shadow)
        self.fill = fill
        self.fixed_width = theme.px(width) if width else None
        self.body = tk.Frame(self, bg=fill)
        inner = self.shadow + self.padding
        self.create_window(inner, inner, anchor="nw", window=self.body, tags="body")
        if self.fixed_width:
            self.itemconfigure("body", width=self.fixed_width)
        self.body.bind("<Configure>", lambda event: self._fit_around(event.width, event.height))
        self._current_size = None

    def fit_now(self) -> tuple:
        """Size the card immediately (Tk would otherwise do it later). Returns (width, height)."""
        self.body.update_idletasks()
        self._fit_around(self.fixed_width or self.body.winfo_reqwidth(), self.body.winfo_reqheight())
        return self._current_size

    def _fit_around(self, body_width: int, body_height: int) -> None:
        extra = 2 * (self.padding + self.shadow)  # both sides
        size = (body_width + extra, body_height + extra)
        if size == self._current_size:
            return
        self._current_size = size
        width, height = size
        self.config(width=width, height=height)
        self.delete("background")
        border = theme.BORDER if self.shadow else theme.EDGE
        self._background_image = graphics.rounded_rectangle(
            width, height, self.radius, self.fill, self.color_behind, border, self.shadow)
        self.create_image(0, 0, anchor="nw", image=self._background_image, tags="background")
        self.tag_lower("background")  # behind the body
        if not self.shadow:
            graphics.clip_to_rounded_corners(self, width, height, self.radius)
