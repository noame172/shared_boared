"""The small windows for making, renaming and deleting a folder."""
from __future__ import annotations

import tkinter as tk

from client.ui import graphics, theme
from client.ui.popups import Dialog
from client.ui.widgets import Button, Field

MAX_NAME_LENGTH = 24
# The colours a folder can have: the "ink" of each of the board colours, which are strong.
FOLDER_COLORS = ["#3158e0", "#6f3aa8", "#2c7a3f", "#a8620a", "#c4372f", "#0d7280"]
COLOR_DOT_SPACING = 34


def show_folder_dialog(app, title: str, button_text: str, name: str, color: str, on_save) -> None:
    """Ask for a folder name and colour, then call `on_save(name, color, when_answered)`.

    `on_save` must call `when_answered(None)` once the server accepted the folder, or
    `when_answered("the error text")` if it was refused. The dialog closes in the first
    case and shows the error in the second.
    """
    dialog = Dialog(app, title)
    name_text = tk.StringVar(value=name)
    chosen = {"color": color}  # a dictionary, so the functions below can change it
    message = tk.Label(dialog.body, text="", bg=theme.SURFACE, fg=theme.DANGER, font=theme.font(12), anchor="w")

    field = Field(dialog.body, name_text, "Folder name", width=340, on_submit=lambda: save())
    field.pack(fill="x", pady=(theme.px(14), 0))
    message.pack(fill="x", pady=(theme.px(4), 0))

    dots = tk.Canvas(dialog.body, width=theme.px(COLOR_DOT_SPACING * len(FOLDER_COLORS)), height=theme.px(34),
                     bg=theme.SURFACE, highlightthickness=0, cursor="hand2")
    dots.pack(anchor="w", pady=(theme.px(6), 0))

    def paint_dots() -> None:
        dots.delete("all")
        dots.images = []  # keeps the images alive
        for index, dot_color in enumerate(FOLDER_COLORS):
            center_x, center_y = index * theme.px(COLOR_DOT_SPACING) + theme.px(17), theme.px(17)
            if dot_color == chosen["color"]:  # a ring around the chosen colour
                ring = graphics.rounded_rectangle(theme.px(30), theme.px(30), theme.px(15), theme.ACCENT_SOFT,
                                                  theme.SURFACE)
                dots.create_image(center_x, center_y, image=ring)
                dots.images.append(ring)
            size = theme.px(18)
            dot = graphics.rounded_rectangle(size, size, size // 2, dot_color,
                                             theme.ACCENT_SOFT if dot_color == chosen["color"] else theme.SURFACE)
            dots.create_image(center_x, center_y, image=dot)
            dots.images.append(dot)

    def choose_color(event) -> None:
        index = min(len(FOLDER_COLORS) - 1, event.x // theme.px(COLOR_DOT_SPACING))
        chosen["color"] = FOLDER_COLORS[index]
        paint_dots()

    dots.bind("<Button-1>", choose_color)
    paint_dots()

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

        on_save(clean_name, chosen["color"], when_answered)

    buttons = dialog.button_row()
    Button(buttons, button_text, kind="primary", command=save).pack(side="right")
    Button(buttons, "Cancel", command=dialog.close).pack(side="right", padx=theme.px(8))
    dialog.open(focus=field.entry)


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
