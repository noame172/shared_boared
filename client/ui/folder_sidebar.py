"""The list on the left of the "Your boards" screen: All boards, Unfiled, and your folders.

It only shows rows and reports clicks. boards.py decides what a click means.

Every row has a "key" that says what it stands for:
    "all"       every board
    "unfiled"   boards that are in no folder
    a number    the id of one of your folders
"""
from __future__ import annotations

import tkinter as tk

from client.ui import graphics, theme
from client.ui.widgets import Button

ALL_BOARDS = "all"
UNFILED = "unfiled"
SIDEBAR_WIDTH = 224  # pixels, before display scaling
ROW_HEIGHT = 36
ICON_SIZE = 18
HELP_TEXT = "Folders keep your boards tidy. Make one with the + button."


class SidebarRow(tk.Frame):
    """One clickable row: a small picture, a name, and how many boards it holds."""

    def __init__(self, parent, key, name: str, count: int, icon_name: str | None = None,
                 dot_color: str | None = None, on_click=None, on_menu=None):
        super().__init__(parent, bg=theme.CANVAS, height=theme.px(ROW_HEIGHT), cursor="hand2")
        self.pack_propagate(False)  # keep the fixed height whatever is inside
        self.key = key
        self.selected = False
        self.hovered = False
        self.is_drop_target = False  # True while a board is being dragged over this row
        self._on_menu = on_menu

        self._icon_name = icon_name  # None for a folder, which has a coloured dot instead
        self._icon_images: dict = {}  # keeps the icon images alive (Tk forgets images nobody refers to)

        self._picture = tk.Label(self, bg=theme.CANVAS)
        if icon_name is None:
            self._picture.config(text="●", fg=dot_color or theme.TEXT_MUTED, font=theme.font(13))
        self._name = tk.Label(self, text=name, anchor="w", font=theme.font(13))
        self._count = tk.Label(self, text=str(count), font=theme.font(12))
        self._more = tk.Label(self, text="⋯", font=theme.font(14, "semibold"), fg=theme.TEXT_MUTED)

        self._picture.pack(side="left", padx=(theme.px(10), theme.px(8)))
        self._name.pack(side="left", fill="x", expand=True)
        self._count.pack(side="right", padx=(0, theme.px(12)))
        self._parts = [self, self._picture, self._name, self._count, self._more]

        for part in self._parts:
            part.bind("<Enter>", lambda event: self._set_hovered(True))
            part.bind("<Leave>", lambda event: self.after_idle(self._check_pointer_left))
            if on_click:
                part.bind("<ButtonRelease-1>", lambda event: on_click(self.key))
            if on_menu:
                part.bind("<Button-3>", lambda event: on_menu(self.key, event.x_root, event.y_root))
        self._more.bind("<ButtonRelease-1>", lambda event: on_menu(self.key, event.x_root, event.y_root)
                        if on_menu else None)
        self.paint()

    def _check_pointer_left(self) -> None:
        """<Leave> also fires when the mouse moves from the row onto one of its own labels,
        so look at where the mouse really is before deciding it has left."""
        if not self.winfo_exists():
            return
        widget_under_mouse = self.winfo_containing(*self.winfo_pointerxy())
        if widget_under_mouse not in self._parts:
            self._set_hovered(False)

    def _set_hovered(self, hovered: bool) -> None:
        if hovered != self.hovered:
            self.hovered = hovered
            self.paint()

    def set_selected(self, selected: bool) -> None:
        self.selected = selected
        self.paint()

    def set_drop_target(self, is_target: bool) -> None:
        self.is_drop_target = is_target
        self.paint()

    def paint(self) -> None:
        """Choose the colours from the row's state."""
        if self.is_drop_target or self.selected:
            background, text_color = theme.ACCENT_SOFT, theme.ACCENT_HOVER
        elif self.hovered:
            background, text_color = theme.HOVER, theme.TEXT
        else:
            background, text_color = theme.CANVAS, theme.TEXT
        weight = "semibold" if self.selected or self.is_drop_target else "normal"
        self.config(bg=background)
        self._name.config(bg=background, fg=text_color, font=theme.font(13, weight))
        self._count.config(bg=background, fg=theme.ACCENT_HOVER if self.selected else theme.TEXT_MUTED)
        self._more.config(bg=background)
        self._picture.config(bg=background)
        if self._icon_name:
            icon_color = theme.ACCENT_HOVER if self.selected or self.is_drop_target else theme.TEXT_MUTED
            image = graphics.icon(self._icon_name, theme.px(ICON_SIZE), icon_color, background)
            self._icon_images[(icon_color, background)] = image
            self._picture.config(image=image)
        # The "..." menu button appears only while the mouse is over a folder row.
        if self._on_menu and self.hovered:
            # Packed after the count, so it appears just to the left of it.
            self._more.pack(side="right", padx=(0, theme.px(4)))
        else:
            self._more.pack_forget()


class FolderSidebar(tk.Frame):
    def __init__(self, parent, on_select, on_new_folder, on_folder_menu):
        """`on_select(key)`, `on_new_folder()` and `on_folder_menu(folder_id, x, y)` are
        functions provided by boards.py."""
        super().__init__(parent, bg=theme.CANVAS, width=theme.px(SIDEBAR_WIDTH))
        self.pack_propagate(False)
        self._on_select = on_select
        self._on_new_folder = on_new_folder
        self._on_folder_menu = on_folder_menu
        self._rows: list = []

    def show(self, folders: list, counts: dict, selected_key) -> None:
        """Rebuild all the rows. `counts` maps each key to its number of boards."""
        for child in self.winfo_children():
            child.destroy()
        self._rows = []

        self._add_row(ALL_BOARDS, "All boards", counts.get(ALL_BOARDS, 0), icon_name="grid")
        self._add_row(UNFILED, "Unfiled", counts.get(UNFILED, 0), icon_name="inbox")

        header = tk.Frame(self, bg=theme.CANVAS)
        header.pack(fill="x", pady=(theme.px(18), theme.px(2)))
        tk.Label(header, text="FOLDERS", bg=theme.CANVAS, fg=theme.TEXT_MUTED,
                 font=theme.font(11, "semibold")).pack(side="left", padx=(theme.px(10), 0))
        Button(header, icon="plus", kind="ghost", height=26, tooltip="New folder",
               command=self._on_new_folder).pack(side="right")

        for folder in folders:
            self._add_row(folder["id"], folder["name"], counts.get(folder["id"], 0),
                          dot_color=folder["color"], on_menu=self._on_folder_menu)
        if not folders:
            tk.Label(self, text=HELP_TEXT, bg=theme.CANVAS, fg=theme.TEXT_FAINT, font=theme.font(12),
                     justify="left", wraplength=theme.px(SIDEBAR_WIDTH - 24)).pack(anchor="w", padx=theme.px(10),
                                                                                    pady=theme.px(4))
        self.select(selected_key)

    def _add_row(self, key, name, count, **options) -> None:
        row = SidebarRow(self, key, name, count, on_click=self._on_select, **options)
        row.pack(fill="x", pady=theme.px(1))
        self._rows.append(row)

    def select(self, key) -> None:
        for row in self._rows:
            row.set_selected(row.key == key)

    # ---- drag and drop ---------------------------------------------------------------------
    def key_at(self, screen_x: int, screen_y: int):
        """The key of the row at this position on the SCREEN, or None if no row is there."""
        widget = self.winfo_containing(screen_x, screen_y)
        while widget is not None and widget is not self:
            if isinstance(widget, SidebarRow):
                return widget.key
            widget = widget.master  # move up to the widget that contains this one
        return None

    def highlight_drop_target(self, key) -> None:
        """Outline the row a dragged board would land in. None removes the outline."""
        for row in self._rows:
            row.set_drop_target(key is not None and row.key == key and key != ALL_BOARDS)
