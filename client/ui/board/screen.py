"""The board screen.

`BoardFrame` holds what is on the board and draws it. The rest is split into helpers,
each with one job. All of them receive the BoardFrame, so they can reach each other:

    self.actions    actions.py    add / change / delete, undo and redo (talks to the server)
    self.editor     editor.py     typing text on the board
    self.mouse      mouse.py      clicking, dragging, the wheel
    self.keyboard   keyboard.py   shortcuts
    self.controls   controls.py   the floating toolbars
    self.assistant  assistant.py  the AI side panel
    self.camera     camera.py     pan and zoom

Other files here: drawing.py (how objects look), geometry.py (shape maths),
history.py (what can be undone), sharing.py (invite, export, import).

`self.objects` is our copy of the board: object id -> dictionary, as sent by the server.
"""
from __future__ import annotations

import tkinter as tk

from client.ui import graphics, theme
from client.ui.board import drawing
from client.ui.board.actions import BoardActions
from client.ui.board.assistant import DRAWER_WIDTH, AssistantDrawer
from client.ui.board.camera import Camera
from client.ui.board.controls import FloatingControls
from client.ui.board.editor import TextEditor
from client.ui.board.history import Changed
from client.ui.board.keyboard import KeyboardShortcuts
from client.ui.board.mouse import MouseController
from client.ui.board.pen import DEFAULT_PEN_COLOR
from client.ui.board.pictures import PictureCache

GRID_SPACING = 24  # distance between the background dots, in board units
MIN_GRID_SPACING = 14  # in pixels; closer than this when zoomed out looks noisy
FLASH_MS = 1600  # how long a teammate's change stays outlined


class BoardFrame(tk.Frame):
    """The board screen: the canvas with every object on it, plus the floating panels.

    It keeps the local copy of the board (`objects`) and redraws it when something changes. The
    helper classes it creates in `__init__` each handle one area (mouse, keyboard, undo...).
    """

    def __init__(self, app, join_response: dict):
        """`join_response` is the server's answer to "join_board"."""
        super().__init__(app, bg=theme.CANVAS)
        self.app = app
        board_info = join_response["board"]
        self.board_id = board_info["id"]
        self.board_name = board_info["name"]
        self.owner_name = board_info["owner"]
        self.role = join_response["role"]
        self.invite_code = join_response.get("invite_code", "")  # only the owner receives it

        self.objects: dict = {item["id"]: item for item in join_response["objects"]}
        self.selection: set = set()  # ids of the selected objects
        self.users: list = []  # names of the people here
        self.tool = "select"
        self.swatch_index = 0  # which colour in theme.SWATCHES is chosen
        self.pen_size_index = 1  # which width in pen.PEN_WIDTHS the pen draws with (1 = medium)
        self.pen_color = DEFAULT_PEN_COLOR  # the pen has its own colour plate, apart from the toolbar dots
        self.camera = Camera(theme.UI_SCALE)
        self._grid_image = None
        self._grid_made_for = None  # (width, height, spacing) of the current image
        self._first_layout_done = False

        self.canvas = tk.Canvas(self, bg=theme.CANVAS, highlightthickness=0, takefocus=1)
        self.canvas.pack(fill="both", expand=True)

        # The order matters: later helpers use earlier ones.
        self.pictures = PictureCache(self)  # pasted pictures this screen has downloaded
        self.actions = BoardActions(self)
        self.editor = TextEditor(self)
        self.controls = FloatingControls(self)
        self.assistant = AssistantDrawer(self)
        self.mouse = MouseController(self)
        self.keyboard = KeyboardShortcuts(self)

        self.canvas.bind("<Configure>", self._on_resize)
        self.bind("<Destroy>", self._on_destroy)
        self.controls.paint_swatches()
        self.controls.update_buttons()
        self.set_users(join_response["users"])
        self.select_tool("select")

    def _on_resize(self, _event=None) -> None:
        if not self._first_layout_done and self.canvas.winfo_width() > 1:
            self._first_layout_done = True
            self.fit()  # now that we know the window size, centre the content
        else:
            self.draw_grid()
            self.draw_empty_hint()
        self.layout()

    def _on_destroy(self, event) -> None:
        if event.widget is self:  # <Destroy> also fires for every widget inside
            self.keyboard.unbind()
            self.app.toasts.bottom_gap = 24
            self.app.toasts.clear()

    def layout(self) -> None:
        self.controls.layout()
        self.assistant.place_on_screen()

    def leave(self) -> None:
        self.editor.commit()
        self.app.network.request("leave_board", lambda response: None)
        self.app.open_boards()

    # =============================================================== pan and zoom
    def fit(self, object_ids=None) -> None:
        """Show these objects, or everything on the board."""
        self.editor.commit()
        if object_ids:
            targets = [self.objects[object_id] for object_id in object_ids if object_id in self.objects]
        else:
            targets = list(self.objects.values())
        width = self.canvas.winfo_width()
        if self.assistant.is_open:
            width -= theme.px(DRAWER_WIDTH)  # do not hide content behind the panel
        self.camera.show(targets, width, self.canvas.winfo_height())
        self.redraw_all()

    def set_zoom(self, zoom: float, around: tuple | None = None) -> None:
        """`around` is the screen point that stays still; by default the middle."""
        self.editor.commit()
        x, y = around or (self.canvas.winfo_width() / 2, self.canvas.winfo_height() / 2)
        self.camera.zoom_at(zoom, x, y)
        self.redraw_all()

    def zoom_by(self, factor: float, around: tuple | None = None) -> None:
        self.set_zoom(self.camera.zoom * factor, around)

    def pan(self, screen_dx: float, screen_dy: float) -> None:
        self.camera.pan(screen_dx, screen_dy)
        self.canvas.move(drawing.BOARD, screen_dx, screen_dy)  # slide what is drawn; no redraw
        self.draw_grid()

    # =============================================================== drawing
    def draw_grid(self) -> None:
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        spacing = max(theme.px(MIN_GRID_SPACING), int(round(GRID_SPACING * self.camera.scale)))
        needed = (width, height, spacing)
        if needed != self._grid_made_for:  # only make a new image when size or zoom changed
            self._grid_made_for = needed
            self._grid_image = graphics.dot_grid(width, height, spacing)
            self.canvas.delete(drawing.GRID)
            self.canvas.create_image(0, 0, anchor="nw", image=self._grid_image, tags=drawing.GRID)
            self.canvas.tag_lower(drawing.GRID)  # behind everything
        # % is the remainder: the image only ever shifts by less than one spacing.
        self.canvas.coords(drawing.GRID, self.camera.offset_x % spacing - spacing,
                           self.camera.offset_y % spacing - spacing)

    def draw_empty_hint(self) -> None:
        self.canvas.delete(drawing.EMPTY_HINT)
        if self.objects or self.editor.is_open:
            return
        x, y = self.canvas.winfo_width() / 2, self.canvas.winfo_height() / 2
        self.canvas.create_text(x, y - theme.px(14), text="This board is empty",
                                font=theme.font(20, "semibold"), fill=theme.TEXT, tags=drawing.EMPTY_HINT)
        self.canvas.create_text(x, y + theme.px(16),
                                text="Double-click anywhere to add a sticky note, or press T to write.",
                                font=theme.font(13), fill=theme.TEXT_MUTED, tags=drawing.EMPTY_HINT)

    def objects_oldest_first(self) -> list:
        return sorted(self.objects.values(), key=lambda item: item.get("created", 0))

    def draw_object(self, object_id: str) -> None:
        """Draw (or redraw) one object, keeping newer objects on top of older ones."""
        tag = drawing.object_tag(object_id)
        self.canvas.delete(tag)
        board_object = self.objects.get(object_id)
        if board_object is None:
            return
        drawing.draw_object(self.canvas, board_object, self.camera, self.pictures)  # lands on top of everything
        self._restore_stacking_order(board_object, tag)
        if self.editor.editing_id == object_id:  # its text box is covering it
            self.canvas.itemconfigure(tag, state="hidden")

    def _restore_stacking_order(self, board_object: dict, tag: str) -> None:
        created = board_object.get("created", 0)
        for other in self.objects_oldest_first():
            is_newer = other.get("created", 0) > created
            if is_newer and self.canvas.find_withtag(drawing.object_tag(other["id"])):
                self.canvas.tag_lower(tag, drawing.object_tag(other["id"]))  # go just below it
                return
        # It is the newest object. The selection marks etc. must still be above it.
        for overlay in (drawing.HIGHLIGHT, drawing.FLASH, drawing.SELECTION, drawing.PREVIEW):
            if self.canvas.find_withtag(overlay):
                self.canvas.tag_raise(overlay)

    def redraw_all(self) -> None:
        self.canvas.delete(drawing.BOARD)
        self.draw_grid()
        for board_object in self.objects_oldest_first():
            drawing.draw_object(self.canvas, board_object, self.camera, self.pictures)
        self.draw_selection()
        self.draw_empty_hint()
        self.controls.show_zoom(self.camera.zoom)

    # =============================================================== selection
    def select(self, object_ids) -> None:
        self.selection = set(object_ids)
        self.draw_selection()

    def draw_selection(self) -> None:
        self.selection &= set(self.objects)  # forget ids that no longer exist
        editing = self.editor.editing_id  # the object being typed in gets no frame
        selected = [self.objects[object_id] for object_id in self.selection if object_id != editing]
        drawing.draw_selection(self.canvas, selected, self.camera)
        self.controls.update_buttons()

    def highlight(self, object_ids: list, color: str) -> None:
        """Outline a group of objects. An empty list removes the outlines."""
        self.canvas.delete(drawing.HIGHLIGHT)
        for object_id in object_ids:
            if object_id in self.objects:
                drawing.draw_highlight(self.canvas, self.objects[object_id], self.camera, color)

    def show_group(self, object_ids: list) -> None:
        self.fit(object_ids)
        self.select(object_ids)

    def flash(self, object_id: str, username: str) -> None:
        board_object = self.objects.get(object_id)
        if not board_object:
            return
        tag = drawing.draw_flash(self.canvas, board_object, username, self.camera)
        items = self.canvas.find_withtag(tag)
        # Delete exactly these shapes later, so a newer flash on the same object survives.
        self.after(FLASH_MS, lambda: self.canvas.delete(*items) if items else None)

    # =============================================================== tools and colours
    def select_tool(self, tool: str) -> None:
        self.editor.commit()
        self.tool = tool
        self.controls.highlight_tool(tool)
        self.update_cursor()

    def update_cursor(self, over_object: str | None = None) -> None:
        """`over_object` is the cursor to show because of what is under the mouse."""
        if self.keyboard.space_held or self.tool == "hand":
            cursor = "fleur"  # four arrows
        elif self.tool == "select":
            cursor = over_object or "arrow"
        elif self.tool == "text":
            cursor = "xterm"  # the I-shaped text cursor
        elif self.tool == "pen":
            cursor = "pencil"
        elif self.tool == "eraser":
            cursor = "circle"
        elif self.tool == "fill":
            cursor = "spraycan"
        else:
            cursor = "crosshair"
        try:
            self.canvas.config(cursor=cursor)
        except tk.TclError:  # the diagonal resize cursors exist only on Windows
            self.canvas.config(cursor="sizing")

    def set_pen_size(self, index: int) -> None:
        self.pen_size_index = index
        self.controls.show_pen_options()
        self.controls.close_pen_panel()  # it covers the bottom of the board, so hide it once chosen

    def set_pen_color(self, color: str) -> None:
        self.pen_color = color
        self.controls.show_pen_options()
        self.controls.close_pen_panel()

    def pick_color(self, index: int) -> None:
        """Choose a colour for new objects, and recolour the selected ones."""
        self.editor.commit()
        self.swatch_index = index
        self.controls.paint_swatches()
        swatch = theme.SWATCHES[index]
        changes = []
        for object_id in self.selection:
            board_object = self.objects[object_id]
            if board_object["kind"] == "image":
                continue  # a picture has no colour to change
            color = swatch.ink if board_object["kind"] in ("text", "line", "stroke") else swatch.fill
            if board_object["color"] != color:
                changes.append(Changed(object_id, {"color": board_object["color"]}, {"color": color}))
        self.actions.change(changes)

    # =============================================================== keeping our copy up to date
    def put_object(self, board_object: dict) -> None:
        """Add or replace one object and draw it."""
        self.objects[board_object["id"]] = board_object
        self.draw_object(board_object["id"])
        self.draw_empty_hint()

    def remove_object(self, object_id: str):
        """Take an object off the board. Returns it, or None if it was not there."""
        board_object = self.objects.pop(object_id, None)
        self.canvas.delete(drawing.object_tag(object_id), drawing.flash_tag(object_id))
        self.selection.discard(object_id)
        self.draw_selection()
        self.draw_empty_hint()
        return board_object

    def reload(self, objects: list) -> None:
        """Replace everything, e.g. after someone imported a file."""
        self.objects = {item["id"]: item for item in objects}
        self.redraw_all()

    def set_users(self, names: list) -> None:
        me = self.app.username
        if self.users:  # no message for the people already here when we arrived
            joined = [name for name in names if name not in self.users and name != me]
            left = [name for name in self.users if name not in names and name != me]
            if joined:
                self.app.notify(f"{', '.join(joined)} joined")
            elif left:
                self.app.notify(f"{', '.join(left)} left")
        self.users = list(names)
        self.controls.show_users(names)
        self.after_idle(self.layout)  # the top right panel may have changed width

    # =============================================================== messages from the server
    def handle_push(self, message: dict) -> None:
        """Something a teammate did."""
        event = message.get("event")
        if event in ("obj_added", "obj_updated"):
            board_object = message["object"]
            if self.mouse.is_dragging(board_object["id"]):
                return  # do not pull it out of the user's hand
            self.put_object(board_object)
            self.draw_selection()
            self.flash(board_object["id"], message["by"])
        elif event == "obj_deleted":
            self._on_teammate_deleted(message["id"], message["by"])
        elif event == "presence":
            self.set_users(message["users"])
        elif event == "board_state":
            self.reload(message["objects"])

    def _on_teammate_deleted(self, object_id: str, username: str) -> None:
        if self.editor.editing_id == object_id:
            self.editor.discard()  # there is nothing left to save into
        if object_id in self.objects:
            self.remove_object(object_id)
            self.app.notify(f"{username} deleted an item")
