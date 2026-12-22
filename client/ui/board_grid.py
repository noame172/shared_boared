"""The grid of board cards on the "Your boards" screen: drawing, mouse and keyboard.

It only shows boards. When one is chosen it calls `on_open(board)`, and boards.py decides
what to do. Dragging a card and right-clicking one are reported the same way.
"""
from __future__ import annotations

import tkinter as tk

from client.ui import graphics, motion, theme

CARD_WIDTH, CARD_HEIGHT = 264, 148
HALF_GAP = 8  # space around each card (two neighbours make a 16 pixel gap)
MAX_ANIMATED_CARDS = 12  # with more cards than this, they appear at once (animating all would be slow)
MAX_NAME_LENGTH = 26  # longer names are cut with "…"
DRAG_START_DISTANCE = 8  # pixels the mouse must move with the button held before a click becomes a drag


class BoardGrid(tk.Canvas):
    """The grid of board cards on the "Your boards" screen (drawn on one canvas, with hover and drag).
    """

    def __init__(self, parent, my_username: str, on_open, on_drag_move=None, on_drag_end=None,
                 on_context_menu=None):
        """The `on_...` values are functions provided by boards.py:
        on_open(board), on_drag_move(board, screen_x, screen_y), on_drag_end(board, screen_x, screen_y),
        on_context_menu(board, screen_x, screen_y). The last three may be left out."""
        super().__init__(parent, bg=theme.CANVAS, highlightthickness=0, takefocus=1)
        self.my_username = my_username
        self.on_open = on_open
        self.on_drag_move = on_drag_move
        self.on_drag_end = on_drag_end
        self.on_context_menu = on_context_menu
        self._press_origin = (0, 0)  # where on the screen the mouse button went down
        self.dragged: int | None = None  # the card being dragged, once the mouse has moved far enough
        self.boards: list = []  # the boards being shown, in order
        self.empty_title = ""
        self.empty_hint = ""
        self.hovered: int | None = None  # position in self.boards of the card under the mouse
        self.pressed: int | None = None
        self.focused: int | None = None  # the card chosen with the arrow keys
        self._entrance_done = False
        self._images: dict = {}  # keeps the card images alive

        self.bind("<Configure>", lambda event: self.render())
        self.bind("<Motion>", self._on_mouse_move)
        self.bind("<Leave>", lambda event: self._set_hovered(None))
        self.bind("<ButtonPress-1>", self._on_mouse_down)
        self.bind("<B1-Motion>", self._on_mouse_drag)  # moving with the left button held
        self.bind("<ButtonRelease-1>", self._on_mouse_up)
        self.bind("<Button-3>", self._on_right_click)
        self.bind("<MouseWheel>", self._on_wheel)  # Windows and macOS
        self.bind("<Button-4>", lambda event: self.yview_scroll(-1, "units"))  # Linux wheel up
        self.bind("<Button-5>", lambda event: self.yview_scroll(1, "units"))  # Linux wheel down
        self.bind("<Left>", lambda event: self._move_focus(-1))
        self.bind("<Right>", lambda event: self._move_focus(1))
        self.bind("<Up>", lambda event: self._move_focus(-self._column_count()))
        self.bind("<Down>", lambda event: self._move_focus(self._column_count()))
        self.bind("<Return>", self._on_enter_key)

    def show_boards(self, boards: list, empty_title: str, empty_hint: str) -> None:
        """Replace what is shown. The two texts appear when `boards` is empty."""
        self.boards = boards
        self.empty_title = empty_title
        self.empty_hint = empty_hint
        if self.focused is not None and self.focused >= len(boards):
            self.focused = None
        self.render()

    # ---- layout ---------------------------------------------------------------------------
    def _column_count(self) -> int:
        card_with_gap = theme.px(CARD_WIDTH + HALF_GAP * 2)
        return max(1, self.winfo_width() // card_with_gap)

    def _cell(self, index: int) -> tuple:
        """(left, top, width, height) of the space belonging to card number `index`."""
        columns = self._column_count()
        width = self.winfo_width() // columns
        height = theme.px(CARD_HEIGHT + HALF_GAP * 2)
        column = index % columns
        row = index // columns
        return column * width, row * height, width, height

    def _card_at(self, event) -> int | None:
        x, y = self.canvasx(event.x), self.canvasy(event.y)  # allows for scrolling
        gap = theme.px(HALF_GAP)
        for index in range(len(self.boards)):
            left, top, width, height = self._cell(index)
            if left + gap <= x <= left + width - gap and top + gap <= y <= top + height - gap:
                return index
        return None

    # ---- drawing ---------------------------------------------------------------------------
    def render(self) -> None:
        if self.winfo_width() < 2:  # not on screen yet
            return
        self.delete("all")
        if not self.boards:
            center_x = self.winfo_width() / 2
            self.create_text(center_x, theme.px(90), text=self.empty_title, font=theme.font(18, "semibold"),
                             fill=theme.TEXT)
            self.create_text(center_x, theme.px(118), text=self.empty_hint, font=theme.font(13),
                             fill=theme.TEXT_MUTED)
        for index in range(len(self.boards)):
            self._draw_card(index)

        columns = self._column_count()
        rows = (len(self.boards) + columns - 1) // columns  # divide, rounding up
        total_height = rows * theme.px(CARD_HEIGHT + HALF_GAP * 2)
        # The scroll region is the full size of the content.
        self.configure(scrollregion=(0, 0, self.winfo_width(), max(self.winfo_height(), total_height)))

        if not self._entrance_done and self.boards:
            self._play_entrance()

    def _draw_card(self, index: int) -> None:
        board = self.boards[index]
        cell_left, cell_top, cell_width, cell_height = self._cell(index)
        tag = f"card{index}"  # a label shared by all the shapes of one card
        self.delete(tag)
        gap = theme.px(HALF_GAP)

        # The card background; 2 pixels smaller while pressed.
        inset = theme.px(2) if self.pressed == index else 0
        if self.focused == index:
            outline = theme.ACCENT
        elif self.hovered == index:
            outline = theme.TEXT_FAINT
        else:
            outline = theme.BORDER
        background = graphics.rounded_rectangle(
            cell_width - inset * 2, cell_height - inset * 2, theme.px(14), theme.SURFACE, theme.CANVAS,
            outline, max(2, gap - inset))
        self._images[tag] = background
        self.create_image(cell_left + inset, cell_top + inset, anchor="nw", image=background, tags=tag)

        left = cell_left + gap + theme.px(18)
        top = cell_top + gap + theme.px(18)
        right = cell_left + cell_width - gap - theme.px(18)
        self._draw_card_content(board, tag, left, top, right)

    def _draw_card_content(self, board: dict, tag: str, left: int, top: int, right: int) -> None:
        # A coloured square with the first letter of the board's name.
        swatch = theme.SWATCHES[sum(ord(char) for char in board["name"]) % 5]  # the 5 non-grey colours
        badge = graphics.rounded_rectangle(theme.px(36), theme.px(36), theme.px(10), swatch.fill, theme.SURFACE)
        self._images[tag + "badge"] = badge
        self.create_image(left, top, anchor="nw", image=badge, tags=tag)
        self.create_text(left + theme.px(18), top + theme.px(18), text=board["name"][:1].upper(),
                         font=theme.font(16, "semibold"), fill=swatch.ink, tags=tag)

        name = board["name"]
        if len(name) > MAX_NAME_LENGTH:
            name = name[:MAX_NAME_LENGTH - 1] + "…"
        self.create_text(left, top + theme.px(50), anchor="nw", text=name, font=theme.font(15, "semibold"),
                         fill=theme.TEXT, tags=tag)
        owner = "you" if board["owner"] == self.my_username else board["owner"]
        self.create_text(left, top + theme.px(78), anchor="nw", text=f"Owned by {owner}", font=theme.font(12),
                         fill=theme.TEXT_MUTED, tags=tag)
        if board.get("folder_name"):  # shown when looking at "All boards", so you see where it is filed
            self.create_text(left + theme.px(14), top + theme.px(104), anchor="nw", text=board["folder_name"],
                             font=theme.font(12), fill=theme.TEXT_MUTED, tags=tag)
            self.create_oval(left, top + theme.px(108), left + theme.px(8), top + theme.px(116),
                             fill=board["folder_color"], outline="", tags=tag)

        if board["online"]:
            label = self.create_text(right, top + theme.px(18), anchor="e", text=f"{board['online']} online",
                                     font=theme.font(12, "semibold"), fill=theme.SUCCESS, tags=tag)
            dot_x = self.bbox(label)[0] - theme.px(9)  # bbox = (left, top, right, bottom) of the text
            self.create_oval(dot_x - theme.px(3), top + theme.px(15), dot_x + theme.px(3), top + theme.px(21),
                             fill=theme.SUCCESS, outline="", tags=tag)

    def _play_entrance(self) -> None:
        """Cards slide up one after another, once per visit to the screen."""
        self._entrance_done = True
        for index in range(min(len(self.boards), MAX_ANIMATED_CARDS)):
            tag = f"card{index}"
            self.move(tag, 0, theme.px(10))  # start a little lower
            self.itemconfigure(tag, state="hidden")
            self.after(index * 35, lambda index=index: self._slide_in(index))

    def _slide_in(self, index: int) -> None:
        tag = f"card{index}"
        self.itemconfigure(tag, state="normal")
        moved_so_far = 0

        def rise(progress):
            nonlocal moved_so_far  # change the variable of the outer function
            target = round(progress * theme.px(10))
            self.move(tag, 0, moved_so_far - target)  # negative = upwards
            moved_so_far = target

        motion.Animation(self, 260, rise)

    # ---- mouse and keyboard ------------------------------------------------------------------
    def _redraw_cards(self, *indexes) -> None:
        for index in set(indexes):
            if index is not None and index < len(self.boards):
                self._draw_card(index)

    def _set_hovered(self, index: int | None) -> None:
        if index == self.hovered:
            return
        previous, self.hovered = self.hovered, index
        self.config(cursor="hand2" if index is not None else "")
        self._redraw_cards(previous, index)

    def _on_mouse_move(self, event) -> None:
        self._set_hovered(self._card_at(event))

    def _on_mouse_down(self, event) -> None:
        self.focus_set()
        self.pressed = self._card_at(event)
        self.dragged = None
        self._press_origin = (event.x_root, event.y_root)
        self._redraw_cards(self.pressed)

    def _on_mouse_drag(self, event) -> None:
        """A press that moves far enough stops being a click and becomes a drag."""
        if self.pressed is None or not self.on_drag_move:
            return
        moved_x = event.x_root - self._press_origin[0]
        moved_y = event.y_root - self._press_origin[1]
        if self.dragged is None and abs(moved_x) + abs(moved_y) >= theme.px(DRAG_START_DISTANCE):
            self.dragged = self.pressed
            self.config(cursor="fleur")
        if self.dragged is not None:
            self.on_drag_move(self.boards[self.dragged], event.x_root, event.y_root)

    def _on_mouse_up(self, event) -> None:
        pressed, dragged = self.pressed, self.dragged
        self.pressed = None
        self.dragged = None
        self._redraw_cards(pressed)
        if dragged is not None:  # the user was carrying the card, so do not open it
            self.config(cursor="")
            if self.on_drag_end:
                self.on_drag_end(self.boards[dragged], event.x_root, event.y_root)
        elif pressed is not None and self._card_at(event) == pressed:
            self.on_open(self.boards[pressed])

    def _on_right_click(self, event) -> None:
        index = self._card_at(event)
        if index is not None and self.on_context_menu:
            self.on_context_menu(self.boards[index], event.x_root, event.y_root)

    def _on_wheel(self, event) -> None:
        everything_visible = self.yview() == (0.0, 1.0)
        if not everything_visible:
            self.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def _move_focus(self, step: int) -> None:  # keyboard navigation is never animated
        if not self.boards:
            return
        if self.focused is None:
            new_focus = 0
        else:
            new_focus = self.focused + step
            if not 0 <= new_focus < len(self.boards):
                return
        previous, self.focused = self.focused, new_focus
        self._redraw_cards(previous, new_focus)

    def _on_enter_key(self, _event) -> None:
        if self.focused is not None:
            self.on_open(self.boards[self.focused])
