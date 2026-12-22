"""The server's copy of the boards, and the rules about who may do what with them.

The server's copy is the "real" one. A client only ever ASKS for a change; the change
happens here, is saved to the database, and is then sent to everyone on the board.
"""
from __future__ import annotations

import base64
import hmac
import struct
import threading
import uuid

from common.models import EDITABLE_FIELDS, MAX_IMAGE_BYTES, BoardObject, ValidationError
from security import LoginThrottle
from server.database import DatabaseManager

MAX_OBJECTS_PER_BOARD = 1000  # drawings can add many small objects
MAX_OBJECTS_PER_IMPORT = 200  # objects in one imported file
MAX_IMAGES_PER_BOARD = 40
MAX_IMAGE_PIXELS = 4096  # width or height
PNG_START = b"\x89PNG\r\n\x1a\n"  # every PNG file begins with these 8 bytes
MAX_BOARD_NAME_LENGTH = 40
MAX_INVITE_INPUT_LENGTH = 32  # a typed invite code longer than this is rejected without checking it
ROLES_THAT_MAY_EDIT = ("owner", "editor")  # the third role, "viewer", can only look


class PermissionDenied(Exception):
    """The user is not allowed to do this."""


class NotFound(Exception):
    """There is no such board or object."""


class LimitExceeded(Exception):
    """A board would end up with too many objects."""


class InviteRequired(Exception):
    """Joining a board you are not a member of needs its invite code."""


class User:
    """A logged-in user."""

    def __init__(self, user_id: int, username: str):
        self._id = user_id
        self._username = username

    @property
    def id(self) -> int:
        return self._id

    @property
    def username(self) -> str:
        return self._username


class Board:
    """One board and its objects, held in memory while the server runs.

    Several client threads may use the same board at the same moment, so anything that
    reads or changes the objects must hold `lock` first.
    """

    def __init__(self, board_id: int, name: str, owner: str):
        self.id = board_id
        self.name = name
        self.owner = owner
        self.lock = threading.RLock()
        self._objects: dict[str, BoardObject] = {}  # object id -> object

    def get(self, object_id: str) -> BoardObject:
        if not isinstance(object_id, str):
            raise ValidationError("object id must be a string")
        if object_id not in self._objects:
            raise NotFound("no such object")
        return self._objects[object_id]

    def put(self, board_object: BoardObject) -> None:
        self._objects[board_object.id] = board_object

    def remove(self, object_id: str) -> None:
        self.get(object_id)  # raises NotFound if it is not there
        del self._objects[object_id]

    def __len__(self) -> int:
        """Lets us write len(board)."""
        return len(self._objects)

    def snapshot(self) -> list[dict]:
        """All objects as dictionaries, oldest first (so newer ones are drawn on top)."""
        with self.lock:
            oldest_first = sorted(self._objects.values(), key=lambda board_object: board_object.created)
            return [board_object.to_dict() for board_object in oldest_first]

    def objects(self) -> list[BoardObject]:
        with self.lock:
            return list(self._objects.values())  # a copy, safe to use after releasing the lock


class BoardManager:
    """Every action on a board goes through here, so permissions are checked in one place."""

    def __init__(self, database: DatabaseManager):
        self._database = database
        self._loaded_boards: dict[int, Board] = {}  # boards already read from the database
        self._lock = threading.Lock()  # protects _loaded_boards
        self._invite_throttle = LoginThrottle()  # stops people from guessing invite codes

    # ---- boards -----------------------------------------------------------------------
    def get_board(self, board_id: int) -> Board:
        """Return the board, reading it from the database the first time it is used."""
        with self._lock:  # without this, two threads could load two copies of one board
            if board_id not in self._loaded_boards:
                self._loaded_boards[board_id] = self._load_from_database(board_id)
            return self._loaded_boards[board_id]

    def _load_from_database(self, board_id: int) -> Board:
        row = self._database.get_board(board_id)
        if row is None:
            raise NotFound("no such board")
        board = Board(row["id"], row["name"], row["owner"])
        for saved_object in self._database.load_objects(board_id):
            board.put(BoardObject.from_dict(saved_object))
        return board

    def create_board(self, user: User, name: str) -> int:
        """Returns the id of the new board."""
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= MAX_BOARD_NAME_LENGTH:
            raise ValidationError(f"board name must be 1-{MAX_BOARD_NAME_LENGTH} characters")
        return self._database.create_board(name.strip(), user.id)

    def list_boards(self) -> list[dict]:
        return [dict(row) for row in self._database.list_boards()]

    def join(self, user: User, board_id: int, invite_code=None) -> tuple[Board, str]:
        """Returns (board, the user's role on it)."""
        board = self.get_board(board_id)
        role = self._database.get_role(user.id, board_id)
        if role is None:  # first visit: a correct invite code makes them an editor
            self._check_invite_code(user, board_id, invite_code)
            self._database.set_role(user.id, board_id, "editor")
            role = "editor"
        return board, role

    def _check_invite_code(self, user: User, board_id: int, invite_code) -> None:
        """Raise an error unless `invite_code` is this board's code."""
        throttle_key = f"{user.id}:{board_id}"
        if self._invite_throttle.blocked(throttle_key):
            raise PermissionDenied("too many wrong invite codes, try again in 30 seconds")
        if invite_code is None or invite_code == "":
            raise InviteRequired("this board needs an invite code")
        if not isinstance(invite_code, str) or len(invite_code) > MAX_INVITE_INPUT_LENGTH:
            raise ValidationError("invalid invite code")

        typed = invite_code.strip().upper().encode()  # capitals do not matter
        correct = (self._database.get_invite_code(board_id) or "").encode()
        if not hmac.compare_digest(typed, correct):  # safe comparison, see security.py
            self._invite_throttle.failed(throttle_key)
            raise PermissionDenied("wrong invite code")
        self._invite_throttle.succeeded(throttle_key)

    def invite_code(self, user: User, board_id: int) -> str:
        if self._database.get_role(user.id, board_id) != "owner":
            raise PermissionDenied("only the board owner can see the invite code")
        return self._database.get_invite_code(board_id)

    def reset_invite_code(self, user: User, board_id: int) -> str:
        self.invite_code(user, board_id)  # called only for its "are you the owner?" check
        return self._database.reset_invite_code(board_id)

    def _get_editable_board(self, user: User, board_id: int) -> tuple[Board, str]:
        """Like `join`, but for changes: refuses users who may only look."""
        board = self.get_board(board_id)
        role = self._database.get_role(user.id, board_id)
        if role not in ROLES_THAT_MAY_EDIT:
            raise PermissionDenied("you have read-only access to this board")
        return board, role

    # ---- objects ----------------------------------------------------------------------
    def add_object(self, user: User, board_id: int, kind: str, fields: dict) -> dict:
        board, _role = self._get_editable_board(user, board_id)
        new_object = BoardObject.create(kind, fields, user.username)  # checks the values first
        self._check_picture_exists(board_id, new_object)
        with board.lock:
            if len(board) >= MAX_OBJECTS_PER_BOARD:
                raise LimitExceeded(f"board is full ({MAX_OBJECTS_PER_BOARD} objects)")
            board.put(new_object)
            self._database.save_object(board_id, new_object.to_dict())
            return new_object.to_dict()

    # ---- pictures -------------------------------------------------------------------------
    def add_image(self, user: User, board_id: int, base64_text) -> str:
        """Store a pasted picture (a PNG, sent as base64 text). Returns the id to put in the object."""
        self._get_editable_board(user, board_id)
        try:
            data = base64.b64decode(base64_text, validate=True) if isinstance(base64_text, str) else b""
        except ValueError:
            raise ValidationError("the picture is not valid base64") from None
        if not data.startswith(PNG_START) or len(data) < 33:
            raise ValidationError("the picture must be a PNG file")
        if len(data) > MAX_IMAGE_BYTES:
            raise ValidationError(f"the picture is too big (limit {MAX_IMAGE_BYTES // 1000} KB)")
        # In a PNG, bytes 16-24 hold the width and height as two 4-byte numbers.
        width, height = struct.unpack(">II", data[16:24])
        if not (1 <= width <= MAX_IMAGE_PIXELS and 1 <= height <= MAX_IMAGE_PIXELS):
            raise ValidationError("the picture's width or height is out of range")
        if self._database.count_images(board_id) >= MAX_IMAGES_PER_BOARD:
            raise LimitExceeded(f"a board can hold at most {MAX_IMAGES_PER_BOARD} pictures")
        image_id = uuid.uuid4().hex
        self._database.save_image(board_id, image_id, data)
        return image_id

    def get_image(self, user: User, board_id: int, image_id) -> str:
        """The picture as base64 text. Anyone who is a member of the board may look at it."""
        if self._database.get_role(user.id, board_id) is None:
            raise PermissionDenied("you are not a member of this board")
        data = self._database.get_image(board_id, image_id) if isinstance(image_id, str) else None
        if data is None:
            raise NotFound("picture not found")
        return base64.b64encode(data).decode("ascii")

    def _check_picture_exists(self, board_id: int, new_object: BoardObject) -> None:
        """A picture object must point to a picture that was uploaded to THIS board."""
        if new_object.kind == "image" and self._database.get_image(board_id, new_object.content) is None:
            raise ValidationError("upload the picture first")

    def update_object(self, user: User, board_id: int, object_id: str, fields: dict) -> dict:
        board, _role = self._get_editable_board(user, board_id)
        with board.lock:
            board_object = board.get(object_id)
            board_object.update(fields)
            self._database.save_object(board_id, board_object.to_dict())
            return board_object.to_dict()

    def delete_object(self, user: User, board_id: int, object_id: str) -> None:
        board, role = self._get_editable_board(user, board_id)
        with board.lock:
            board_object = board.get(object_id)
            if role != "owner" and board_object.creator != user.username:
                raise PermissionDenied("only the board owner can delete other users' objects")
            board.remove(object_id)
            self._database.delete_object(board_id, object_id)

    # ---- export and import -------------------------------------------------------------
    def export_board(self, board_id: int) -> dict:
        board = self.get_board(board_id)
        # Pictures are left out: their files live on the server, so they would be broken in another board.
        objects = [item for item in board.snapshot() if item["kind"] != "image"]
        return {"format": "shared-board/1", "board": board.name, "objects": objects}

    def import_objects(self, user: User, board_id: int, items: list) -> int:
        """Add the objects from an exported file. Returns how many were added."""
        board, _role = self._get_editable_board(user, board_id)
        if not isinstance(items, list) or len(items) > MAX_OBJECTS_PER_IMPORT:
            raise ValidationError(f"objects must be a list of at most {MAX_OBJECTS_PER_IMPORT}")

        # Check every item before adding any, so a bad file changes nothing.
        new_objects = [self._object_from_import(user, item) for item in items]
        for new_object in new_objects:
            self._check_picture_exists(board_id, new_object)

        with board.lock:
            if len(board) + len(new_objects) > MAX_OBJECTS_PER_BOARD:
                raise LimitExceeded(f"import would exceed {MAX_OBJECTS_PER_BOARD} objects")
            for new_object in new_objects:
                board.put(new_object)
                self._database.save_object(board_id, new_object.to_dict())
        return len(new_objects)

    @staticmethod
    def _object_from_import(user: User, item) -> BoardObject:
        if not isinstance(item, dict):
            raise ValidationError("object must be a JSON object")
        # Take only the editable values: imported objects get new ids and belong to the importer.
        fields = {name: item[name] for name in EDITABLE_FIELDS if name in item}
        return BoardObject.create(item.get("kind"), fields, user.username)
