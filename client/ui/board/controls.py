"""The panels floating over the board.

    top left:     back button and board name
    top right:    who is here, invite, assistant, export / import
    bottom:       tools, colours, undo, redo, duplicate, delete
    bottom right: zoom
"""
from __future__ import annotations

import tkinter as tk

from client.ui import graphics, theme
from client.ui.board import sharing
from client.ui.board.assistant import DRAWER_WIDTH
from client.ui.board.pen import PEN_WIDTHS
from client.ui.widgets import Button, Card, tooltips

# The toolbar, in order: (tool name, tooltip). The name is also the icon name.
TOOLS = [("select", "Select  (V)"), ("hand", "Pan  (H or hold Space)"), ("pen", "Pen  (P)"),
         ("eraser", "Eraser  (E)"), ("text", "Text  (T)"),
         ("sticky", "Sticky note  (N)"), ("rect", "Rectangle  (R)"), ("circle", "Ellipse  (O)"),
         ("line", "Line  (L)")]
SWATCH_SPACING = 26
PEN_SIZE_SPACING = 34  # distance between the three pen size choices
PEN_SIZE_DOTS = (6, 10, 16)  # how big each choice is drawn (the real pen widths are in pen.py)
MAX_AVATARS = 4  # more people than this are shown as "+2"
EDGE_MARGIN = 14  # distance of the panels from the window edges
ZOOM_STEP = 1.2


class FloatingControls:
    def __init__(self, board):
        self.board = board
        self.title_card = self._build_title_panel()
        self.share_card = self._build_share_panel()
        self.tool_card = self._build_toolbar()
        self.zoom_card = self._build_zoom_panel()
        self.pen_card = self._build_pen_sizes_panel()  # only shown while the pen is chosen

    @staticmethod
    def _floating_card(parent, padding: int, radius: int) -> Card:
        return Card(parent, padding=padding, radius=radius, shadow=0)

    # ---- building ----------------------------------------------------------------------
    def _build_title_panel(self) -> Card:
        card = self._floating_card(self.board, 4, 12)
        Button(card.body, icon="back", kind="ghost", tooltip="All boards", command=self.board.leave).pack(side="left")
        tk.Label(card.body, text=self.board.board_name, font=theme.font(15, "semibold"), bg=theme.SURFACE,
                 fg=theme.TEXT).pack(side="left", padx=(theme.px(6), theme.px(8)))
        owner = "you" if self.board.role == "owner" else self.board.owner_name
        tk.Label(card.body, text=f"by {owner}", font=theme.font(12), bg=theme.SURFACE,
                 fg=theme.TEXT_MUTED).pack(side="left", padx=(0, theme.px(8)))
        return card

    def _build_share_panel(self) -> Card:
        card = self._floating_card(self.board, 4, 12)
        # The round "avatars" of the people on the board.
        self.avatar_canvas = tk.Canvas(card.body, height=theme.px(36), width=1, bg=theme.SURFACE,
                                       highlightthickness=0)
        self.avatar_canvas.pack(side="left", padx=(theme.px(4), theme.px(6)))
        if self.board.invite_code:  # only the owner has one
            Button(card.body, "Invite", kind="ghost", icon="user_plus",
                   command=lambda: sharing.show_invite_dialog(self.board)).pack(side="left")
        Button(card.body, "Assistant", kind="ghost", icon="spark",
               command=lambda: self.board.assistant.toggle()).pack(side="left")
        self.more_button = Button(card.body, icon="more", kind="ghost", tooltip="Export / import",
                                  command=self._open_more_menu)
        self.more_button.pack(side="left")
        return card

    def _build_toolbar(self) -> Card:
        card = self._floating_card(self.board, 5, 14)
        body = card.body
        self.tool_buttons = {}
        for tool, tooltip in TOOLS:
            button = Button(body, icon=tool, kind="ghost", tooltip=tooltip,
                            command=lambda chosen=tool: self.board.select_tool(chosen))
            button.pack(side="left", padx=theme.px(1))
            self.tool_buttons[tool] = button

        self._add_divider(body)
        self.swatch_canvas = tk.Canvas(body, width=theme.px(SWATCH_SPACING * len(theme.SWATCHES)),
                                       height=theme.px(36), bg=theme.SURFACE, highlightthickness=0, cursor="hand2")
        self.swatch_canvas.pack(side="left")
        self.swatch_canvas.bind("<Button-1>", self._on_swatch_click)
        self._add_divider(body)

        actions = self.board.actions
        self.undo_button = Button(body, icon="undo", kind="ghost", tooltip="Undo  (Ctrl+Z)", command=actions.undo)
        self.redo_button = Button(body, icon="redo", kind="ghost", tooltip="Redo  (Ctrl+Y)", command=actions.redo)
        self.copy_button = Button(body, icon="copy", kind="ghost", tooltip="Duplicate  (Ctrl+D)",
                                  command=actions.duplicate_selected)
        self.delete_button = Button(body, icon="trash", kind="ghost", tooltip="Delete  (Del)",
                                    command=actions.delete_selected)
        for button in (self.undo_button, self.redo_button, self.copy_button, self.delete_button):
            button.pack(side="left", padx=theme.px(1))
        return card

    def _build_zoom_panel(self) -> Card:
        card = self._floating_card(self.board, 4, 12)
        body = card.body
        Button(body, icon="minus", kind="ghost", height=30, tooltip="Zoom out  (Ctrl+-)",
               command=lambda: self.board.zoom_by(1 / ZOOM_STEP)).pack(side="left")
        self.zoom_button = Button(body, "100%", kind="ghost", height=30, width=54, size=12, tooltip="Actual size",
                                  command=lambda: self.board.set_zoom(1.0))
        self.zoom_button.pack(side="left")
        Button(body, icon="plus", kind="ghost", height=30, tooltip="Zoom in  (Ctrl+=)",
               command=lambda: self.board.zoom_by(ZOOM_STEP)).pack(side="left")
        Button(body, icon="fit", kind="ghost", height=30, tooltip="Show everything  (Ctrl+0)",
               command=self.board.fit).pack(side="left")
        return card

    def _build_pen_sizes_panel(self) -> Card:
        """A small panel above the toolbar for choosing how thick the pen is."""
        card = self._floating_card(self.board, 6, 12)
        tk.Label(card.body, text="Pen size", font=theme.font(12), bg=theme.SURFACE,
                 fg=theme.TEXT_MUTED).pack(side="left", padx=(theme.px(8), theme.px(4)))
        self.pen_canvas = tk.Canvas(card.body, width=theme.px(PEN_SIZE_SPACING * len(PEN_WIDTHS)),
                                    height=theme.px(32), bg=theme.SURFACE, highlightthickness=0, cursor="hand2")
        self.pen_canvas.pack(side="left")
        self.pen_canvas.bind("<Button-1>", self._on_pen_size_click)
        return card

    @staticmethod
    def _add_divider(parent) -> None:
        tk.Frame(parent, bg=theme.BORDER, width=theme.px(1), height=theme.px(22)).pack(side="left", padx=theme.px(7))

    # ---- placing ------------------------------------------------------------------------
    def layout(self) -> None:
        """Position the panels for the current window size. Narrow windows stack them."""
        width, height = self.board.winfo_width(), self.board.winfo_height()
        if width < 2:  # not on screen yet
            return
        # The space left of the assistant drawer, if it is open.
        usable_width = width - (theme.px(DRAWER_WIDTH) if self.board.assistant.is_open else 0)
        margin = theme.px(EDGE_MARGIN)
        title_width, _ = self.title_card.fit_now()
        share_width, share_height = self.share_card.fit_now()
        tools_width, tools_height = self.tool_card.fit_now()
        zoom_width, _ = self.zoom_card.fit_now()

        self.title_card.place(x=margin, y=margin)
        top_row_fits = title_width + share_width + 2 * margin <= usable_width
        share_y = margin if top_row_fits else margin + share_height
        self.share_card.place(x=usable_width - margin, y=share_y, anchor="ne")  # ne = top-right corner

        tools_center = max(tools_width // 2, usable_width // 2)
        self.tool_card.place(x=tools_center, y=height - margin, anchor="s")
        zoom_fits_beside = tools_center + tools_width // 2 + zoom_width + margin <= usable_width
        zoom_lift = 0 if zoom_fits_beside else tools_height + theme.px(8)
        self.zoom_card.place(x=usable_width - margin, y=height - margin - zoom_lift, anchor="se")

        # Pop-up messages must appear above the toolbar (the value is in unscaled pixels).
        if self.board.tool == "pen":
            self.pen_card.place(x=tools_center, y=height - margin - tools_height - theme.px(8), anchor="s")
        else:
            self.pen_card.place_forget()

        self.board.app.toasts.bottom_gap = round((tools_height + margin) / theme.UI_SCALE) + 4
        for card in (self.title_card, self.share_card, self.tool_card, self.zoom_card, self.pen_card):
            tk.Misc.tkraise(card)

    # ---- keeping the panels up to date --------------------------------------------------
    def highlight_tool(self, tool: str) -> None:
        for name, button in self.tool_buttons.items():
            button.change(selected=name == tool)
        self.show_pen_sizes()
        self.layout()  # the pen size panel appears or disappears

    def update_buttons(self) -> None:
        """Grey out the buttons that would do nothing right now."""
        history = self.board.actions.history
        has_selection = bool(self.board.selection)
        self.undo_button.change(enabled=history.can_undo)
        self.redo_button.change(enabled=history.can_redo)
        self.copy_button.change(enabled=has_selection)
        self.delete_button.change(enabled=has_selection)

    def show_zoom(self, zoom: float) -> None:
        self.zoom_button.change(text=f"{round(zoom * 100)}%")

    def show_pen_sizes(self) -> None:
        """Draw the three pen size choices, with a ring around the chosen one."""
        canvas = self.pen_canvas
        canvas.delete("all")
        canvas.images = []  # keeps the images alive
        spacing, middle_y = theme.px(PEN_SIZE_SPACING), theme.px(16)
        ink = theme.SWATCHES[self.board.swatch_index].ink
        for index, diameter in enumerate(PEN_SIZE_DOTS):
            center_x = index * spacing + spacing // 2
            if index == self.board.pen_size_index:
                ring = graphics.rounded_rectangle(theme.px(28), theme.px(28), theme.px(14), theme.ACCENT_SOFT,
                                                  theme.SURFACE)
                canvas.create_image(center_x, middle_y, image=ring)
                canvas.images.append(ring)
            size = theme.px(diameter)
            dot = graphics.rounded_rectangle(size, size, size // 2, ink, theme.ACCENT_SOFT
                                             if index == self.board.pen_size_index else theme.SURFACE)
            canvas.create_image(center_x, middle_y, image=dot)
            canvas.images.append(dot)

    def _on_pen_size_click(self, event) -> None:
        index = event.x // theme.px(PEN_SIZE_SPACING)
        self.board.set_pen_size(min(len(PEN_WIDTHS) - 1, index))

    def paint_swatches(self) -> None:
        canvas = self.swatch_canvas
        canvas.delete("all")
        canvas.images = []  # keeps the images alive
        spacing, middle_y = theme.px(SWATCH_SPACING), theme.px(18)
        for index, swatch in enumerate(theme.SWATCHES):
            center_x = index * spacing + spacing // 2
            if index == self.board.swatch_index:  # a ring around the chosen one
                ring = graphics.rounded_rectangle(theme.px(26), theme.px(26), theme.px(13), theme.ACCENT, theme.SURFACE)
                gap = graphics.rounded_rectangle(theme.px(22), theme.px(22), theme.px(11), theme.SURFACE, theme.ACCENT)
                canvas.create_image(center_x, middle_y, image=ring)
                canvas.create_image(center_x, middle_y, image=gap)
                canvas.images += [ring, gap]
            dot = graphics.rounded_rectangle(theme.px(18), theme.px(18), theme.px(9), swatch.fill, theme.SURFACE,
                                             theme.mix(swatch.fill, "#000000", 0.25))
            canvas.create_image(center_x, middle_y, image=dot)
            canvas.images.append(dot)

    def _on_swatch_click(self, event) -> None:
        index = event.x // theme.px(SWATCH_SPACING)
        self.board.pick_color(min(len(theme.SWATCHES) - 1, index))
        self.show_pen_sizes()  # the pen sizes are drawn in the chosen colour

    def show_users(self, names: list) -> None:
        """Draw one overlapping circle per person, yourself first."""
        canvas = self.avatar_canvas
        canvas.delete("all")
        canvas.images = []
        my_name = self.board.app.username
        ordered = sorted(names, key=lambda name: name != my_name)  # False sorts first, so you lead

        avatars = [(name[0].upper(), theme.person_color(name)) for name in ordered[:MAX_AVATARS]]
        hidden_count = len(ordered) - len(avatars)
        if hidden_count:
            avatars.append((f"+{hidden_count}", theme.TEXT_MUTED))

        size, step = theme.px(28), theme.px(22)  # step < size, so the circles overlap
        canvas.config(width=max(1, size + step * (len(avatars) - 1)))
        for position, (letter, color) in enumerate(avatars):
            x = position * step
            circle = graphics.rounded_rectangle(size, size, size // 2, color, theme.SURFACE, theme.SURFACE)
            canvas.create_image(x, theme.px(4), anchor="nw", image=circle)
            canvas.create_text(x + size // 2, theme.px(18), text=letter, fill="#ffffff",
                               font=theme.font(12, "semibold"))
            canvas.images.append(circle)

        canvas.bind("<Enter>", lambda event: tooltips.show_later(canvas, "Here now: " + ", ".join(ordered)))
        canvas.bind("<Leave>", lambda event: tooltips.hide())

    def _open_more_menu(self) -> None:
        menu = tk.Menu(self.board, tearoff=0, font=theme.font(13), bg=theme.SURFACE, fg=theme.TEXT, bd=0,
                       activebackground=theme.ACCENT_SOFT, activeforeground=theme.TEXT)
        menu.add_command(label="Export board…", command=lambda: sharing.export_board(self.board))
        menu.add_command(label="Import from file…", command=lambda: sharing.import_board(self.board))
        button = self.more_button
        menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height() + theme.px(4))
