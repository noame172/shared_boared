"""Everything the mouse does on the board.

A drag has three moments, handled by `on_press`, `on_motion` and `on_release`.
`on_press` decides WHAT kind of drag it is and stores that in `self.drag`, as one of the
small classes below. The other two methods look at which class it is.
"""
from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass

from client.ui import theme
from client.ui.board import drawing
from client.ui.board.geometry import KINDS_WITHOUT_TEXT, bounding_box, object_at, resized, shape_at, stroke_at
from common.models import add_fill_mark
from client.ui.board.history import Changed
from client.ui.board.pen import MIN_POINT_GAP, PEN_WIDTHS, keep_if_far_enough, stroke_fields
from client.ui.widgets import tooltips

GEOMETRY_FIELDS = ("x", "y", "w", "h")  # the position and size of an object
DRAG_THRESHOLD = 4  # pixels the mouse must move before a click counts as a drag
SHAPE_DRAG_THRESHOLD = 8  # a shape drag shorter than this counts as a click (a default-size shape)
HANDLE_REACH = 8  # how close to a handle's centre still grabs it
NEW_SHAPE_SIZE = {"rect": (160.0, 100.0), "circle": (120.0, 120.0)}  # used for a plain click
SMALLEST_SHAPE = 24.0  # resizing cannot make a shape smaller than this (board units)
WHEEL_PAN_STEP = 60  # pixels the board moves per mouse wheel notch
WHEEL_ZOOM_FACTOR = 1.12  # zoom change per mouse wheel notch with Ctrl held
# Names of the mouse cursors. The diagonal ones exist only on Windows.
RESIZE_CURSORS = {"nw": "size_nw_se", "se": "size_nw_se", "ne": "size_ne_sw", "sw": "size_ne_sw",
                  "start": "crosshair", "end": "crosshair"}
SHIFT_KEY = 0x1  # bits of event.state that tell which keys are held
CONTROL_KEY = 0x4


@dataclass
class Panning:
    """Dragging the whole board."""
    last_x: int
    last_y: int


@dataclass
class Moving:
    """Dragging the selected objects."""
    start_board: tuple  # where the drag began, in board units
    start_screen: tuple
    original_positions: dict  # object id -> (x, y) before the drag
    has_moved: bool = False


@dataclass
class Resizing:
    """Dragging one round handle."""
    object_id: str
    handle: str
    start_board: tuple
    original: dict  # x, y, w, h before the drag


@dataclass
class Selecting:
    """Dragging a selection box over empty space."""
    start_screen: tuple
    already_selected: set  # kept when Shift is held


@dataclass
class DrawingShape:
    """Dragging out a new rectangle, circle or line."""
    start_screen: tuple


@dataclass
class DrawingStroke:
    """Drawing freehand with the pen."""
    points: list  # board positions the mouse has passed through so far


@dataclass
class Erasing:
    """Dragging the eraser over drawings."""
    erased_ids: set  # drawings touched so far; they are deleted when the button is released


class MouseController:
    """Turns mouse presses, drags and releases on the canvas into board actions.
    """

    def __init__(self, board):
        self.board = board
        self.drag = None  # one of the classes above while a button is held
        self._bind(board.canvas)

    def _bind(self, canvas: tk.Canvas) -> None:
        canvas.bind("<ButtonPress-1>", self.on_press)  # 1 = left button
        canvas.bind("<B1-Motion>", self.on_motion)  # moving while it is held
        canvas.bind("<ButtonRelease-1>", self.on_release)
        canvas.bind("<Double-Button-1>", self.on_double_click)
        canvas.bind("<Motion>", self.on_hover)  # moving with no button held
        for button in (2, 3):  # middle and right buttons drag the board, whatever the tool
            canvas.bind(f"<ButtonPress-{button}>", self._start_panning)
            canvas.bind(f"<B{button}-Motion>", self.on_motion)
            canvas.bind(f"<ButtonRelease-{button}>", self.on_release)
        canvas.bind("<MouseWheel>", self.on_wheel)  # Windows and macOS
        canvas.bind("<Button-4>", lambda event: self.board.pan(0, theme.px(WHEEL_PAN_STEP)))  # Linux
        canvas.bind("<Button-5>", lambda event: self.board.pan(0, -theme.px(WHEEL_PAN_STEP)))

    def is_dragging(self, object_id: str) -> bool:
        """Is the user holding this object right now?"""
        if isinstance(self.drag, Moving):
            return object_id in self.drag.original_positions
        if isinstance(self.drag, Resizing):
            return object_id == self.drag.object_id
        return False

    # ---- what is under the mouse -------------------------------------------------------
    def _object_under(self, screen_x, screen_y) -> str | None:
        camera = self.board.camera
        board_x, board_y = camera.to_board(screen_x, screen_y)
        tolerance = 3 * theme.UI_SCALE / camera.scale  # 3 pixels, expressed in board units
        return object_at(self.board.objects.values(), board_x, board_y, tolerance)

    def _handle_under(self, screen_x, screen_y) -> str | None:
        if len(self.board.selection) != 1:  # only a single selection has handles
            return None
        selected = self.board.objects[next(iter(self.board.selection))]
        reach = theme.px(HANDLE_REACH)
        for name, (handle_x, handle_y) in drawing.handle_positions(selected, self.board.camera).items():
            if abs(screen_x - handle_x) <= reach and abs(screen_y - handle_y) <= reach:
                return name
        return None

    def on_hover(self, event) -> None:
        """Change the cursor to show what a click would do."""
        if self.drag or self.board.tool != "select" or self.board.keyboard.space_held:
            return
        handle = self._handle_under(event.x, event.y)
        if handle:
            self.board.update_cursor(RESIZE_CURSORS[handle])
        elif self._object_under(event.x, event.y):
            self.board.update_cursor("fleur")  # the four-arrow "move" cursor
        else:
            self.board.update_cursor()

    # ---- pressing the button -----------------------------------------------------------
    def _start_panning(self, event) -> None:
        self.board.editor.commit()
        self.drag = Panning(event.x, event.y)
        self.board.canvas.config(cursor="fleur")

    def on_press(self, event) -> None:
        """The left button went down: what happens depends on the chosen tool."""
        was_typing = self.board.editor.is_open
        self.board.editor.commit()
        self.board.canvas.focus_set()
        tooltips.hide()

        tool = self.board.tool
        if tool == "hand" or self.board.keyboard.space_held:
            self._start_panning(event)
        elif tool == "select":
            self._press_with_select_tool(event)
        elif tool == "pen":
            self._start_stroke(event)
        elif tool == "eraser":
            self.drag = Erasing(set())
            self._erase_at(event)
        elif tool == "fill":
            self._fill_at(event)
        elif tool in ("text", "sticky"):
            if not was_typing:  # otherwise this click only finishes the previous note
                self._press_with_writing_tool(event, tool)
        else:  # rect, circle, line
            self.drag = DrawingShape((event.x, event.y))

    def _press_with_select_tool(self, event) -> None:
        board_point = self.board.camera.to_board(event.x, event.y)

        handle = self._handle_under(event.x, event.y)
        if handle:
            object_id = next(iter(self.board.selection))
            original = {name: self.board.objects[object_id][name] for name in GEOMETRY_FIELDS}
            self.drag = Resizing(object_id, handle, board_point, original)
            return

        object_id = self._object_under(event.x, event.y)
        shift_held = bool(event.state & SHIFT_KEY)
        if not object_id:  # empty space: start a selection box
            keep = set(self.board.selection) if shift_held else set()
            self.board.select(keep)
            self.drag = Selecting((event.x, event.y), keep)
            return

        if shift_held:
            self.board.select(self.board.selection ^ {object_id})  # ^ adds it, or removes it if there
        elif object_id not in self.board.selection:
            self.board.select({object_id})
        positions = {}
        for selected_id in self.board.selection:
            positions[selected_id] = (self.board.objects[selected_id]["x"], self.board.objects[selected_id]["y"])
        self.drag = Moving(board_point, (event.x, event.y), positions)

    def _press_with_writing_tool(self, event, tool: str) -> None:
        object_id = self._object_under(event.x, event.y)
        board_x, board_y = self.board.camera.to_board(event.x, event.y)
        self.board.select_tool("select")
        # after_idle: open the box once Tk has finished handling this click, or the click
        # would immediately take the cursor away from it.
        if object_id and self.board.objects[object_id]["kind"] not in KINDS_WITHOUT_TEXT:
            self.board.after_idle(lambda: self.board.editor.open_existing(object_id))
        else:
            self.board.after_idle(lambda: self.board.editor.open_new(tool, board_x, board_y))

    def on_double_click(self, event) -> None:
        """Edit what was double-clicked, or make a sticky note on empty space."""
        if self.board.tool != "select" or self.board.editor.is_open:
            return
        object_id = self._object_under(event.x, event.y)
        board_x, board_y = self.board.camera.to_board(event.x, event.y)
        self.drag = None  # the two clicks of a double click must not move anything
        if object_id is None:
            self.board.after_idle(lambda: self.board.editor.open_new("sticky", board_x, board_y))
        elif self.board.objects[object_id]["kind"] not in KINDS_WITHOUT_TEXT:
            self.board.after_idle(lambda: self.board.editor.open_existing(object_id))

    # ---- moving with the button held ----------------------------------------------------
    def on_motion(self, event) -> None:
        drag = self.drag
        if isinstance(drag, Panning):
            self.board.pan(event.x - drag.last_x, event.y - drag.last_y)
            drag.last_x, drag.last_y = event.x, event.y
        elif isinstance(drag, Moving):
            self._drag_objects(drag, event)
        elif isinstance(drag, Resizing):
            self._drag_handle(drag, event)
        elif isinstance(drag, Selecting):
            self._drag_selection_box(drag, event)
        elif isinstance(drag, DrawingShape):
            self._drag_new_shape(drag, event)
        elif isinstance(drag, DrawingStroke):
            self._extend_stroke(drag, event)
        elif isinstance(drag, Erasing):
            self._erase_at(event)

    def _drag_objects(self, drag: Moving, event) -> None:
        """Move the selected objects with the mouse (and tell the others while it happens)."""
        start_x, start_y = drag.start_screen
        threshold = theme.px(DRAG_THRESHOLD)
        if not drag.has_moved and abs(event.x - start_x) + abs(event.y - start_y) < threshold:
            return  # a slightly shaky click is not a drag
        drag.has_moved = True

        board_x, board_y = self.board.camera.to_board(event.x, event.y)
        moved_x, moved_y = board_x - drag.start_board[0], board_y - drag.start_board[1]
        scale = self.board.camera.scale
        for object_id, (original_x, original_y) in drag.original_positions.items():
            board_object = self.board.objects.get(object_id)
            if not board_object:
                continue
            new_x, new_y = original_x + moved_x, original_y + moved_y
            # Sliding the existing shapes is much faster than drawing them again.
            self.board.canvas.move(drawing.object_tag(object_id),
                                   (new_x - board_object["x"]) * scale, (new_y - board_object["y"]) * scale)
            board_object["x"], board_object["y"] = new_x, new_y
        self.board.draw_selection()
        self.board.actions.send_live_update(drag.original_positions, ("x", "y"))

    def _drag_handle(self, drag: Resizing, event) -> None:
        """Resize the object by dragging one of its round handles."""
        board_object = self.board.objects.get(drag.object_id)
        if not board_object:
            return
        board_x, board_y = self.board.camera.to_board(event.x, event.y)
        original = dict(board_object, **drag.original)  # the object as it was before the drag
        board_object.update(resized(original, drag.handle,
                                    board_x - drag.start_board[0], board_y - drag.start_board[1]))
        self.board.draw_object(drag.object_id)
        self.board.draw_selection()
        self.board.actions.send_live_update([drag.object_id], GEOMETRY_FIELDS)

    def _drag_selection_box(self, drag: Selecting, event) -> None:
        """Draw the blue selection box and select every object it touches."""
        start_x, start_y = drag.start_screen
        canvas = self.board.canvas
        canvas.delete(drawing.PREVIEW)
        # stipple makes the fill see-through by painting only some of its pixels
        canvas.create_rectangle(start_x, start_y, event.x, event.y, outline=theme.ACCENT, width=theme.px(1),
                                fill=theme.ACCENT, stipple="gray12", tags=(drawing.BOARD, drawing.PREVIEW))

        left, top = self.board.camera.to_board(min(start_x, event.x), min(start_y, event.y))
        right, bottom = self.board.camera.to_board(max(start_x, event.x), max(start_y, event.y))
        touched = set()
        for board_object in self.board.objects.values():
            object_left, object_top, object_right, object_bottom = bounding_box(board_object)
            overlaps = (object_left <= right and object_right >= left
                        and object_top <= bottom and object_bottom >= top)
            if overlaps:
                touched.add(board_object["id"])
        self.board.select(drag.already_selected | touched)  # | = both sets together

    def _drag_new_shape(self, drag: DrawingShape, event) -> None:
        """Show an outline of the rectangle, circle or line being dragged out."""
        start_x, start_y = drag.start_screen
        canvas = self.board.canvas
        canvas.delete(drawing.PREVIEW)
        tags = (drawing.BOARD, drawing.PREVIEW)
        if self.board.tool == "line":
            canvas.create_line(start_x, start_y, event.x, event.y, fill=theme.ACCENT, width=theme.px(2), tags=tags)
        elif self.board.tool == "circle":
            canvas.create_oval(start_x, start_y, event.x, event.y, outline=theme.ACCENT, width=theme.px(1.5),
                               tags=tags)
        else:
            drawing.rounded_box(canvas, min(start_x, event.x), min(start_y, event.y), max(start_x, event.x),
                                max(start_y, event.y), theme.px(8), fill="", outline=theme.ACCENT,
                                width=theme.px(1.5), tags=tags)

    # ---- the pen and the eraser -----------------------------------------------------------
    def _pen_width(self) -> float:
        return PEN_WIDTHS[self.board.pen_size_index]

    def _start_stroke(self, event) -> None:
        first_point = self.board.camera.to_board(event.x, event.y)
        self.drag = DrawingStroke([first_point])
        self._show_stroke_preview(self.drag)

    def _extend_stroke(self, drag: DrawingStroke, event) -> None:
        new_point = self.board.camera.to_board(event.x, event.y)
        # The gap is in board units, so zooming in lets us keep more detail.
        if keep_if_far_enough(drag.points, new_point, MIN_POINT_GAP / self.board.camera.zoom):
            self._show_stroke_preview(drag)

    def _show_stroke_preview(self, drag: DrawingStroke) -> None:
        """Show the line as it is so far. It is replaced by the real stroke on release."""
        camera = self.board.camera
        screen_points = [camera.to_screen(x, y) for x, y in drag.points]
        self.board.canvas.delete(drawing.PREVIEW)
        drawing.draw_pen_line(self.board.canvas, screen_points, self.board.pen_color, self._pen_width() * camera.scale,
                              (drawing.BOARD, drawing.PREVIEW))

    def _finish_stroke(self, drag: DrawingStroke) -> None:
        fields = stroke_fields(drag.points, self._pen_width(), self.board.pen_color)
        self.board.actions.create([("stroke", fields)])

    def _fill_at(self, event) -> None:
        """Paint the inside of the drawing under the click with the chosen pen colour.

        A drawing is filled by closing it (its end joins its start) and painting the inside,
        so the click must be inside the shape, not only on its line.
        """
        board_x, board_y = self.board.camera.to_board(event.x, event.y)
        stroke_id = shape_at(self.board.objects.values(), board_x, board_y)
        if stroke_id is None:
            self.board.app.notify("Click inside a drawing to fill it")
            return
        stroke = self.board.objects[stroke_id]
        before = {"content": stroke["content"], "color": stroke["color"]}
        after = {"content": add_fill_mark(stroke["content"]), "color": self.board.pen_color}
        if before != after:
            self.board.actions.change([Changed(stroke_id, before, after)])

    def _erase_at(self, event) -> None:
        """Hide the drawing under the eraser. It is really deleted when the button is released."""
        drag = self.drag
        board_x, board_y = self.board.camera.to_board(event.x, event.y)
        not_yet_erased = [item for item in self.board.objects.values() if item["id"] not in drag.erased_ids]
        tolerance = 4 / self.board.camera.zoom  # a few pixels of slack, whatever the zoom
        touched_id = stroke_at(not_yet_erased, board_x, board_y, tolerance)
        if touched_id:
            drag.erased_ids.add(touched_id)
            self.board.canvas.itemconfigure(drawing.object_tag(touched_id), state="hidden")
            self.board.draw_selection()

    # ---- releasing the button ------------------------------------------------------------
    def on_release(self, event) -> None:
        drag, self.drag = self.drag, None
        self.board.canvas.delete(drawing.PREVIEW)
        if isinstance(drag, Panning):
            self.board.update_cursor()
        elif isinstance(drag, Moving) and drag.has_moved:
            self._finish_moving(drag)
        elif isinstance(drag, Resizing):
            self._finish_resizing(drag)
        elif isinstance(drag, DrawingShape):
            self._finish_shape(drag, event)
        elif isinstance(drag, DrawingStroke):
            self._finish_stroke(drag)
        elif isinstance(drag, Erasing):
            self.board.actions.delete_many(list(drag.erased_ids))

    def _finish_moving(self, drag: Moving) -> None:
        changes = []
        for object_id, (original_x, original_y) in drag.original_positions.items():
            board_object = self.board.objects.get(object_id)
            if board_object:
                after = {"x": board_object["x"], "y": board_object["y"]}
                changes.append(Changed(object_id, {"x": original_x, "y": original_y}, after))
        self.board.actions.change(changes)

    def _finish_resizing(self, drag: Resizing) -> None:
        board_object = self.board.objects.get(drag.object_id)
        if not board_object:
            return
        after = {name: board_object[name] for name in GEOMETRY_FIELDS}
        if after != drag.original:
            self.board.actions.change([Changed(drag.object_id, drag.original, after)])

    def _finish_shape(self, drag: DrawingShape, event) -> None:
        kind = self.board.tool
        start_x, start_y = drag.start_screen
        x0, y0 = self.board.camera.to_board(start_x, start_y)
        x1, y1 = self.board.camera.to_board(event.x, event.y)
        threshold = theme.px(SHAPE_DRAG_THRESHOLD)
        dragged = abs(event.x - start_x) > threshold or abs(event.y - start_y) > threshold
        swatch = theme.SWATCHES[self.board.swatch_index]

        if kind == "line":
            if not dragged:
                return  # a line needs two different ends
            fields = {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "color": swatch.ink}
        elif dragged:
            fields = {"x": min(x0, x1), "y": min(y0, y1), "w": max(SMALLEST_SHAPE, abs(x1 - x0)),
                      "h": max(SMALLEST_SHAPE, abs(y1 - y0)), "color": swatch.fill}
        else:  # a plain click drops a default-sized shape centred on it
            width, height = NEW_SHAPE_SIZE[kind]
            fields = {"x": x0 - width / 2, "y": y0 - height / 2, "w": width, "h": height, "color": swatch.fill}

        self.board.select_tool("select")
        self.board.actions.create([(kind, fields)], select_them=True)

    # ---- the wheel ---------------------------------------------------------------------------
    def on_wheel(self, event) -> None:
        direction = 1 if event.delta > 0 else -1
        if event.state & CONTROL_KEY:  # Ctrl + wheel zooms around the mouse
            self.board.zoom_by(WHEEL_ZOOM_FACTOR ** direction, (event.x, event.y))
            return
        self.board.editor.commit()
        distance = direction * theme.px(WHEEL_PAN_STEP)
        if event.state & SHIFT_KEY:  # Shift + wheel goes sideways
            self.board.pan(distance, 0)
        else:
            self.board.pan(0, distance)
