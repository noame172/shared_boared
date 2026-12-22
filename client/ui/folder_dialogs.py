"""The small windows for making, renaming and deleting a folder."""
from __future__ import annotations

import tkinter as tk

from client.ui import graphics, theme
from client.ui.popups import Dialog
from client.ui.widgets import Button, Field

MAX_NAME_LENGTH = 24  # characters in a folder name (the server enforces the same)
# The colours a folder can have: the "ink" of each of the board colours, which are strong.
FOLDER_COLORS = ["#3158e0", "#6f3aa8", "#2c7a3f", "#a8620a", "#c4372f", "#0d7280"]
COLOR_DOT_SPACING = 34  # pixels between the colour choices


def show_folder_dialog(app, title: str, button_text: str, name: str, color: str, on_save) -> None:
    """Ask for a folder name and colour, then call `on_save(name, color, when_answered)`.

    `on_save` must call `when_answered(None)` once the server accepted the folder, or
    `when_answered("the error text")` if it was refused. The dialog closes in the first
    case and shows the error in the second.
    """
    dialog = Dialog(app, title)
    name_text = tk.StringVar(value=name)
    message = tk.Label(dialog.body, text="", bg=theme.SURFACE, fg=theme.DANGER, font=theme.font(12), anchor="w")

    def save() -> None:
        clean_name = name_text.get().strip()
        if not 1 <= len(clean_name) <= MAX_NAME_LENGTH:
            message.config(text=f"Use a name between 1 and {MAX_NAME_LENGTH} characters.")
            return

        def when_answered(error_text) -> None:
            if error_text is None:
                dialog.close()
            elif message.winfo_exists():
                message.config(text=error_text[:1].upper() + error_text[1:])

        on_save(clean_name, color_dots.chosen_color, when_answered)

    field = Field(dialog.body, name_text, "Folder name", width=340, on_submit=save)
    field.pack(fill="x", pady=(theme.px(14), 0))
    message.pack(fill="x", pady=(theme.px(4), 0))
    color_dots = _ColorDots(dialog.body, color)
    color_dots.pack(anchor="w", pady=(theme.px(6), 0))

    buttons = dialog.button_row()
    Button(buttons, button_text, kind="primary", command=save).pack(side="right")
    Button(buttons, "Cancel", command=dialog.close).pack(side="right", padx=theme.px(8))
    dialog.open(focus=field.entry)


class _ColorDots(tk.Canvas):
    """A row of coloured dots; click one to choose it. The chosen one gets a ring."""

    def __init__(self, parent, chosen_color: str):
        super().__init__(parent, width=theme.px(COLOR_DOT_SPACING * len(FOLDER_COLORS)), height=theme.px(34),
                         bg=theme.SURFACE, highlightthickness=0, cursor="hand2")
        self.chosen_color = chosen_color
        self._images: list = []  # keeps the pictures alive (Tk forgets pictures nobody refers to)
        self.bind("<Button-1>", self._choose)
        self._paint()

    def _choose(self, event) -> None:
        index = min(len(FOLDER_COLORS) - 1, event.x // theme.px(COLOR_DOT_SPACING))
        self.chosen_color = FOLDER_COLORS[index]
        self._paint()

    def _paint(self) -> None:
        self.delete("all")
        self._images = []
        for index, dot_color in enumerate(FOLDER_COLORS):
            center_x, center_y = index * theme.px(COLOR_DOT_SPACING) + theme.px(17), theme.px(17)
            is_chosen = dot_color == self.chosen_color
            if is_chosen:  # a ring around the chosen colour
                ring = graphics.rounded_rectangle(theme.px(30), theme.px(30), theme.px(15), theme.ACCENT_SOFT,
                                                  theme.SURFACE)
                self.create_image(center_x, center_y, image=ring)
                self._images.append(ring)
            size = theme.px(18)
            dot = graphics.rounded_rectangle(size, size, size // 2, dot_color,
                                             theme.ACCENT_SOFT if is_chosen else theme.SURFACE)
            self.create_image(center_x, center_y, image=dot)
            self._images.append(dot)


def show_delete_folder_dialog(app, folder_name: str, on_confirm) -> None:
    dialog = Dialog(app, "Delete folder", f"“{folder_name}” will be removed. Its boards are not deleted: "
                                          "they move back to Unfiled.")

    def confirm() -> None:
        dialog.close()
        on_confirm()

    buttons = dialog.button_row()
    Button(buttons, "Delete folder", kind="danger", command=confirm).pack(side="right")
    Button(buttons, "Cancel", command=dialog.close).pack(side="right", padx=theme.px(8))
    dialog.open()
