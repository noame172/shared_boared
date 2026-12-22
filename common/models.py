"""The things that can be put on a board: text, sticky notes, shapes and freehand drawings.

Class family:

    BoardObject        the shared parts (position, size, text, color, who made it)
      TextObject       plain text
      StickyNote       a coloured note
      ShapeObject      a rectangle, circle or line
      StrokeObject     a freehand drawing made with the pen

Every value is checked when an object is created or changed, because the values arrive
from the network and cannot be trusted. A bad value raises `ValidationError`.

Position and size:
    x, y  - the top-left corner, in board units (1 unit = 1 pixel at 100% zoom)
    w, h  - width and height. For a LINE, x,y is where it starts and w,h is how far
            it goes to reach its end, so they may be negative.
"""
from __future__ import annotations

import re
import time
import uuid
from abc import ABC, abstractmethod

# An object id is 32 characters, each a digit or a letter a-f.
ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
# A color is written like #ffcc00.
COLOR_PATTERN = re.compile(r"^#[0-9a-fA-F]{6}$")

POSITION_LIMIT = 10_000  # x and y must be between -10000 and 10000
SIZE_LIMIT = 5_000  # largest width or height of an object (board units)
MAX_IMAGE_BYTES = 150_000  # one picture; it is sent as text (a third bigger) and a message is limited to 256 KB
IMAGE_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")  # a picture is referred to by a random id
MAX_CONTENT_LENGTH = 500  # characters of text in one object
MAX_USERNAME_LENGTH = 32
LATEST_TIMESTAMP = 4e9  # times are "seconds since 1970"; this is roughly the year 2096

# A freehand stroke is a list of points, saved as text inside the object's `content`.
MAX_STROKE_POINTS = 400
MAX_STROKE_CONTENT_LENGTH = 8_000  # a full stroke is about 400 points x 11 characters
MIN_PEN_WIDTH = 1  # thinnest and thickest pen line (board units)
MAX_PEN_WIDTH = 40

# The only values a client is allowed to choose. Id, creator and times are set by the server.
EDITABLE_FIELDS = ("x", "y", "w", "h", "content", "color")


class ValidationError(ValueError):
    """The data sent by a client is not acceptable."""


def _require_number(name: str, value, lowest: float, highest: float) -> float:
    # In Python True and False count as numbers, so they are rejected explicitly.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(f"{name} must be a number")
    is_not_a_number = value != value  # only the special value NaN is not equal to itself
    if is_not_a_number or not lowest <= value <= highest:
        raise ValidationError(f"{name} out of range [{lowest}, {highest}]")
    return float(value)


# A filled drawing has this letter after the pen width ("4f|..."). The shape is closed
# (the last point joins the first) and the inside is painted with the drawing's colour.
FILLED_MARK = "f"


def stroke_is_filled(content: str) -> bool:
    """Is this stroke a filled shape? Works on the saved text, without checking the rest."""
    return isinstance(content, str) and content.partition("|")[0].endswith(FILLED_MARK)


def add_fill_mark(content: str) -> str:
    """The same stroke text, but marked as filled. Already filled text is returned unchanged."""
    if stroke_is_filled(content):
        return content
    width_text, separator, point_text = content.partition("|")
    return f"{width_text}{FILLED_MARK}{separator}{point_text}"


def format_stroke(pen_width: float, points: list, filled: bool = False) -> str:
    """Turn a pen width and a list of (dx, dy) points into the text saved in `content`.

    Example: format_stroke(4, [(0, 0), (3, 5), (8, 6)]) gives "4|0,0;3,5;8,6".
    The width comes first, then "|", then the points separated by ";".
    Each point is measured from the object's x, y (its top-left corner), so moving the
    object moves the whole drawing without having to change the points.
    """
    point_text = ";".join(f"{round(dx)},{round(dy)}" for dx, dy in points)
    return f"{round(pen_width)}{FILLED_MARK if filled else ''}|{point_text}"


def parse_stroke(content: str) -> tuple[float, list]:
    """The opposite of `format_stroke`. Returns (pen width, [(dx, dy), ...]).

    Raises ValidationError if the text is not a well-formed stroke. The text comes from
    the network, so every part of it is checked.
    """
    if not isinstance(content, str) or len(content) > MAX_STROKE_CONTENT_LENGTH:
        raise ValidationError("stroke data is too long")
    width_text, separator, point_text = content.partition("|")  # split at the first "|"
    if not separator:
        raise ValidationError("stroke data must look like 4|0,0;3,5")

    if width_text.endswith(FILLED_MARK):
        width_text = width_text[:-1]  # drop the "f"; whether it is filled is read by stroke_is_filled
    try:
        pen_width = float(width_text)
    except ValueError:
        raise ValidationError("pen width must be a number") from None
    _require_number("pen width", pen_width, MIN_PEN_WIDTH, MAX_PEN_WIDTH)

    points = []
    for pair_text in point_text.split(";"):
        try:
            dx_text, dy_text = pair_text.split(",")
            dx, dy = float(dx_text), float(dy_text)
        except ValueError:  # wrong number of parts, or a part that is not a number
            raise ValidationError("stroke points must look like 3,5") from None
        _require_number("stroke x", dx, -SIZE_LIMIT, SIZE_LIMIT)
        _require_number("stroke y", dy, -SIZE_LIMIT, SIZE_LIMIT)
        points.append((dx, dy))
    if len(points) > MAX_STROKE_POINTS:
        raise ValidationError(f"a stroke can have at most {MAX_STROKE_POINTS} points")
    return pen_width, points


class BoardObject(ABC):
    """Base class of everything on a board. You cannot create one directly.

    Attributes starting with "_" are private: change them only through `update`,
    which checks the new values first.
    """

    DEFAULT_COLOR = "#ffffff"
    DEFAULT_SIZE = (120.0, 80.0)
    # Maps a kind name such as "sticky" to the class that handles it.
    # Filled in by the @register_kinds lines further down.
    _classes_by_kind: dict[str, type] = {}

    def __init__(self, x, y, w, h, content="", color=None, creator="",
                 object_id=None, created=None, modified=None):
        if object_id is not None and (not isinstance(object_id, str) or not ID_PATTERN.match(object_id)):
            raise ValidationError("invalid object id")
        self._id = object_id or uuid.uuid4().hex  # a new random id unless one was given

        self._x = _require_number("x", x, -POSITION_LIMIT, POSITION_LIMIT)
        self._y = _require_number("y", y, -POSITION_LIMIT, POSITION_LIMIT)
        self._w, self._h = self._check_size(w, h)
        self._content = self._check_content(content)
        self._color = self._check_color(self.DEFAULT_COLOR if color is None else color)

        if not isinstance(creator, str) or len(creator) > MAX_USERNAME_LENGTH:
            raise ValidationError("invalid creator")
        self._creator = creator

        now = time.time()
        self._created = now
        if created is not None:
            self._created = _require_number("created", created, 0, LATEST_TIMESTAMP)
        self._modified = now
        if modified is not None:
            self._modified = _require_number("modified", modified, 0, LATEST_TIMESTAMP)

    # ---- every subclass must provide these three --------------------------------------
    @property
    @abstractmethod
    def kind(self) -> str:
        """The name of this type of object, e.g. "sticky"."""

    @abstractmethod
    def describe(self) -> str:
        """A short sentence about the object. The AI assistant reads these."""

    @abstractmethod
    def _check_size(self, w, h) -> tuple[float, float]:
        """Check w and h. The rules differ between lines and everything else."""

    # ---- checks shared by the subclasses ----------------------------------------------
    @staticmethod
    def _check_content(content) -> str:
        if not isinstance(content, str) or len(content) > MAX_CONTENT_LENGTH:
            raise ValidationError(f"content must be a string up to {MAX_CONTENT_LENGTH} chars")
        return content

    @staticmethod
    def _check_color(color) -> str:
        if not isinstance(color, str) or not COLOR_PATTERN.match(color):
            raise ValidationError("color must look like #rrggbb")
        return color

    @staticmethod
    def _check_positive_size(w, h) -> tuple[float, float]:
        width = _require_number("w", w, 1, SIZE_LIMIT)
        height = _require_number("h", h, 1, SIZE_LIMIT)
        return width, height

    # ---- read-only values -------------------------------------------------------------
    # @property lets other code write `note.x` but not `note.x = 5`.
    @property
    def id(self) -> str:
        return self._id

    @property
    def x(self) -> float:
        return self._x

    @property
    def y(self) -> float:
        return self._y

    @property
    def w(self) -> float:
        return self._w

    @property
    def h(self) -> float:
        return self._h

    @property
    def content(self) -> str:
        return self._content

    @property
    def color(self) -> str:
        return self._color

    @property
    def creator(self) -> str:
        return self._creator

    @property
    def created(self) -> float:
        return self._created

    @property
    def modified(self) -> float:
        return self._modified

    # ---- changing an object -----------------------------------------------------------
    def update(self, fields: dict) -> None:
        """Change some of the values. If any one of them is bad, nothing changes."""
        if not isinstance(fields, dict) or not fields:
            raise ValidationError("fields must be a non-empty object")
        unknown_fields = set(fields) - set(EDITABLE_FIELDS)
        if unknown_fields:
            raise ValidationError(f"fields not editable: {sorted(unknown_fields)}")

        # Build a temporary object with the new values. Building it runs every check,
        # so we only copy the values over once we know all of them are good.
        new_values = self.to_dict()
        new_values.update(fields)
        checked = BoardObject.from_dict(new_values)

        self._x = checked.x
        self._y = checked.y
        self._w = checked.w
        self._h = checked.h
        self._content = checked.content
        self._color = checked.color
        self._modified = time.time()

    # ---- converting to and from plain dictionaries (for the network and the database) --
    def to_dict(self) -> dict:
        return {
            "id": self._id,
            "kind": self.kind,
            "x": self._x,
            "y": self._y,
            "w": self._w,
            "h": self._h,
            "content": self._content,
            "color": self._color,
            "creator": self._creator,
            "created": self._created,
            "modified": self._modified,
        }

    @staticmethod
    def from_dict(data: dict) -> "BoardObject":
        """Rebuild an existing object, e.g. one loaded from the database."""
        if not isinstance(data, dict):
            raise ValidationError("object must be a JSON object")
        object_class = BoardObject._class_for(data.get("kind"))
        return object_class._build(data["kind"], data)

    @staticmethod
    def create(kind: str, fields: dict, creator: str) -> "BoardObject":
        """Make a brand new object from what a client asked for."""
        object_class = BoardObject._class_for(kind)
        if not isinstance(fields, dict):
            raise ValidationError("fields must be an object")
        unknown_fields = set(fields) - set(EDITABLE_FIELDS)
        if unknown_fields:  # e.g. a client trying to choose its own id or creator
            raise ValidationError(f"unknown fields: {sorted(unknown_fields)}")

        data = {"w": object_class.DEFAULT_SIZE[0], "h": object_class.DEFAULT_SIZE[1]}
        data.update(fields)
        data["creator"] = creator
        return object_class._build(kind, data)

    @staticmethod
    def _class_for(kind) -> type:
        object_class = BoardObject._classes_by_kind.get(kind) if isinstance(kind, str) else None
        if object_class is None:
            raise ValidationError(f"unknown object kind: {kind!r}")
        return object_class

    @classmethod
    def _build(cls, kind: str, data: dict) -> "BoardObject":
        """Create an instance of this class from a dictionary."""
        return cls(**cls._constructor_arguments(data))

    @classmethod
    def _constructor_arguments(cls, data: dict) -> dict:
        return {
            "x": data.get("x"),
            "y": data.get("y"),
            "w": data.get("w"),
            "h": data.get("h"),
            "content": data.get("content", ""),
            "color": data.get("color"),
            "creator": data.get("creator", ""),
            "object_id": data.get("id"),
            "created": data.get("created"),
            "modified": data.get("modified"),
        }


def register_kinds(*kinds: str):
    """Written above a class as `@register_kinds("text")` to say which kinds it handles."""
    def decorator(object_class):
        for kind in kinds:
            BoardObject._classes_by_kind[kind] = object_class
        return object_class
    return decorator


@register_kinds("text")
class TextObject(BoardObject):
    DEFAULT_COLOR = "#222222"
    DEFAULT_SIZE = (220.0, 40.0)

    @property
    def kind(self) -> str:
        return "text"

    def _check_size(self, w, h):
        return self._check_positive_size(w, h)

    def describe(self) -> str:
        return f'text label "{self.content}"'


@register_kinds("sticky")
class StickyNote(BoardObject):
    DEFAULT_COLOR = "#fff176"
    DEFAULT_SIZE = (170.0, 130.0)

    @property
    def kind(self) -> str:
        return "sticky"

    def _check_size(self, w, h):
        return self._check_positive_size(w, h)

    def describe(self) -> str:
        return f'sticky note "{self.content}"'


@register_kinds("rect", "circle", "line")
class ShapeObject(BoardObject):
    """One class for all three shapes; `_shape` remembers which one this is."""

    DEFAULT_COLOR = "#bbdefb"
    DEFAULT_LINE_COLOR = "#37474f"  # lines are dark so that they can be seen
    DEFAULT_SIZE = (140.0, 90.0)

    def __init__(self, shape: str, **values):
        if shape not in ("rect", "circle", "line"):
            raise ValidationError("invalid shape")
        # Must be set before the parent's __init__, which calls _check_size, which reads it.
        self._shape = shape
        if shape == "line" and values.get("color") is None:
            values["color"] = self.DEFAULT_LINE_COLOR
        super().__init__(**values)

    @property
    def kind(self) -> str:
        return self._shape

    @classmethod
    def _build(cls, kind, data):
        # Unlike the other classes, this one also needs to be told which shape to be.
        return cls(kind, **cls._constructor_arguments(data))

    def _check_size(self, w, h):
        if self._shape == "line":
            # For a line, w and h point to its end, so negative values are allowed.
            width = _require_number("w", w, -SIZE_LIMIT, SIZE_LIMIT)
            height = _require_number("h", h, -SIZE_LIMIT, SIZE_LIMIT)
            return width, height
        return self._check_positive_size(w, h)

    def describe(self) -> str:
        if self.content:
            return f'{self._shape} shape labelled "{self.content}"'
        return f"{self._shape} shape"


@register_kinds("image")
class ImageObject(BoardObject):
    """A picture pasted on the board. The picture itself is too big to send with every board
    update, so `content` is only the picture's id: the PNG file is stored by the server
    (see the `images` table) and downloaded separately by clients that need to show it."""

    DEFAULT_COLOR = "#ffffff"  # not used, every object has a colour
    DEFAULT_SIZE = (320.0, 200.0)

    @property
    def kind(self) -> str:
        return "image"

    @staticmethod
    def _check_content(content) -> str:
        if not isinstance(content, str) or not IMAGE_ID_PATTERN.match(content):
            raise ValidationError("a picture needs the id of an uploaded image")
        return content

    def _check_size(self, w, h):
        return self._check_positive_size(w, h)

    def describe(self) -> str:
        return "a pasted picture"


@register_kinds("stroke")
class StrokeObject(BoardObject):
    """A freehand drawing. `content` holds the pen width and points (see `format_stroke`);
    x, y, w, h are the box around the drawing, which is what gets selected and moved."""

    DEFAULT_COLOR = "#2a52c9"
    DEFAULT_SIZE = (1.0, 1.0)

    @property
    def kind(self) -> str:
        return "stroke"

    @staticmethod
    def _check_content(content) -> str:
        parse_stroke(content)  # raises ValidationError if the stroke is bad
        return content

    def _check_size(self, w, h):
        return self._check_positive_size(w, h)

    def describe(self) -> str:
        return "freehand drawing"
