"""Everything that is saved to disk, in an SQLite database (a database kept in one file).

Important safety rule: values are NEVER pasted into the SQL text. The SQL has "?" marks
and the values are passed separately. That is what prevents "SQL injection", where a
user types SQL into a text box to make the database do something else.
"""
from __future__ import annotations

import secrets
import sqlite3
import threading
import time
from pathlib import Path

# The tables. "IF NOT EXISTS" means running this on an existing database changes nothing.
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,   -- "Dan" and "dan" are the same user
    salt BLOB NOT NULL,                             -- see security.py
    pw_hash BLOB NOT NULL,
    created REAL NOT NULL DEFAULT (strftime('%s','now')),
    last_seen REAL                                  -- when the user last disconnected (NULL = never)
);
CREATE TABLE IF NOT EXISTS boards(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,  -- deleting a user deletes their boards
    invite_code TEXT,
    created REAL NOT NULL DEFAULT (strftime('%s','now'))
);
CREATE TABLE IF NOT EXISTS board_objects(
    id TEXT PRIMARY KEY,
    board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    x REAL NOT NULL, y REAL NOT NULL, w REAL NOT NULL, h REAL NOT NULL,
    content TEXT NOT NULL, color TEXT NOT NULL, creator TEXT NOT NULL,
    created REAL NOT NULL, modified REAL NOT NULL
);
-- Pasted pictures. A picture object on a board only holds the id; the PNG file itself is here.
CREATE TABLE IF NOT EXISTS images(
    id TEXT PRIMARY KEY,
    board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
    data BLOB NOT NULL,
    created REAL NOT NULL
);
-- who is a member of which board, and what they may do there
CREATE TABLE IF NOT EXISTS permissions(
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK(role IN ('owner','editor','viewer')),
    PRIMARY KEY(user_id, board_id)
);
-- A folder is private to the user who made it: it is only a way to sort their own board list.
CREATE TABLE IF NOT EXISTS folders(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL COLLATE NOCASE,
    color TEXT NOT NULL,
    UNIQUE(owner_id, name)
);
-- Which folder a user put a board in. No row means "Unfiled". Deleting a folder deletes its
-- rows here (ON DELETE CASCADE), which moves its boards back to "Unfiled".
CREATE TABLE IF NOT EXISTS board_folders(
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
    folder_id INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
    PRIMARY KEY(user_id, board_id)
);
-- One row per friendship. 'pending' = the requester asked and the other person has not
-- answered yet; 'accepted' = they are friends (in both directions).
CREATE TABLE IF NOT EXISTS friendships(
    requester_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    addressee_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK(status IN ('pending','accepted')),
    PRIMARY KEY(requester_id, addressee_id)
);
-- A board owner asked a person to join. Removed when the person accepts or declines.
CREATE TABLE IF NOT EXISTS invitations(
    board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
    from_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    to_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY(board_id, to_user_id)
);
"""

# The characters invite codes are made of. 0, O, 1 and I are left out because they look alike.
INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
INVITE_LENGTH = 8  # characters in a board invite code

# The columns of a board object, in the same names the rest of the program uses.
OBJECT_COLUMNS = ("id", "kind", "x", "y", "w", "h", "content", "color", "creator", "created", "modified")


def new_invite_code() -> str:
    # `secrets` (not `random`) gives values that cannot be predicted.
    return "".join(secrets.choice(INVITE_ALPHABET) for _ in range(INVITE_LENGTH))


class DuplicateError(Exception):
    """The username or board name is already taken."""


class DatabaseManager:
    """The only class that talks to the database.

    There is one connection shared by all client threads, so every method takes the
    lock: only one thread uses the connection at a time.
    """

    def __init__(self, path):
        if str(path) != ":memory:":  # ":memory:" is SQLite's name for "do not use a file"
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        # check_same_thread=False lets other threads use the connection (we lock it ourselves).
        self._connection = sqlite3.connect(str(path), check_same_thread=False)
        self._connection.row_factory = sqlite3.Row  # so we can write row["name"]
        self._lock = threading.RLock()  # RLock: the same thread may take it twice without freezing
        with self._lock:
            self._connection.execute("PRAGMA foreign_keys=ON")  # makes the ON DELETE CASCADE rules work
            self._connection.executescript(SCHEMA)
            self._upgrade_old_database()

    def _upgrade_old_database(self) -> None:
        """Databases made by older versions of the app need the newer columns added."""
        user_columns = {row["name"] for row in self._connection.execute("PRAGMA table_info(users)")}
        if "last_seen" not in user_columns:
            self._connection.execute("ALTER TABLE users ADD COLUMN last_seen REAL")

        columns = {row["name"] for row in self._connection.execute("PRAGMA table_info(boards)")}
        if "invite_code" not in columns:
            self._connection.execute("ALTER TABLE boards ADD COLUMN invite_code TEXT")

        boards_without_code = self._connection.execute(
            "SELECT id FROM boards WHERE invite_code IS NULL").fetchall()
        for row in boards_without_code:
            self._connection.execute("UPDATE boards SET invite_code=? WHERE id=?",
                                     (new_invite_code(), row["id"]))
        self._connection.commit()  # "commit" makes the changes permanent

    # ---- small helpers used by all the methods below ------------------------------------
    def _write(self, sql: str, values: tuple = ()):
        """Run a statement that changes data."""
        with self._lock:
            cursor = self._connection.execute(sql, values)
            self._connection.commit()
            return cursor

    def _read_all(self, sql: str, values: tuple = ()):
        with self._lock:
            return self._connection.execute(sql, values).fetchall()

    def _read_one(self, sql: str, values: tuple = ()):
        """The first matching row, or None."""
        with self._lock:
            return self._connection.execute(sql, values).fetchone()

    # ---- users ----------------------------------------------------------------------------
    def create_user(self, username: str, salt: bytes, password_hash: bytes) -> int:
        try:
            cursor = self._write("INSERT INTO users(username, salt, pw_hash) VALUES(?,?,?)",
                                 (username, salt, password_hash))
        except sqlite3.IntegrityError as error:  # the UNIQUE rule was broken
            raise DuplicateError("username already taken") from error
        return cursor.lastrowid  # the id the database gave the new row

    def get_user_by_name(self, username: str):
        return self._read_one("SELECT * FROM users WHERE username = ?", (username,))

    # ---- boards ----------------------------------------------------------------------------
    def create_board(self, name: str, owner_id: int) -> int:
        """Add the board AND make the creator its owner. Both happen, or neither does."""
        with self._lock:
            try:
                cursor = self._connection.execute(
                    "INSERT INTO boards(name, owner_id, invite_code) VALUES(?,?,?)",
                    (name, owner_id, new_invite_code()))
                board_id = cursor.lastrowid
                self._connection.execute(
                    "INSERT INTO permissions(user_id, board_id, role) VALUES(?,?,'owner')",
                    (owner_id, board_id))
                self._connection.commit()
            except sqlite3.IntegrityError as error:
                self._connection.rollback()  # undo the half-finished work
                raise DuplicateError("a board with that name already exists") from error
        return board_id

    def get_board(self, board_id: int):
        # JOIN adds the owner's username, which lives in the users table.
        return self._read_one("SELECT b.*, u.username AS owner FROM boards b "
                              "JOIN users u ON u.id=b.owner_id WHERE b.id = ?", (board_id,))

    def list_boards(self):
        return self._read_all("SELECT b.id, b.name, u.username AS owner FROM boards b "
                              "JOIN users u ON u.id=b.owner_id ORDER BY b.name")

    def get_invite_code(self, board_id: int) -> str | None:
        row = self._read_one("SELECT invite_code FROM boards WHERE id=?", (board_id,))
        return row["invite_code"] if row else None

    def reset_invite_code(self, board_id: int) -> str:
        code = new_invite_code()
        self._write("UPDATE boards SET invite_code=? WHERE id=?", (code, board_id))
        return code

    # ---- permissions ------------------------------------------------------------------------
    def set_role(self, user_id: int, board_id: int, role: str) -> None:
        # "ON CONFLICT ... UPDATE": if the user already has a role on this board, replace it.
        self._write("INSERT INTO permissions(user_id, board_id, role) VALUES(?,?,?) "
                    "ON CONFLICT(user_id, board_id) DO UPDATE SET role=excluded.role",
                    (user_id, board_id, role))

    def get_role(self, user_id: int, board_id: int) -> str | None:
        """"owner", "editor", "viewer", or None if the user is not a member."""
        row = self._read_one("SELECT role FROM permissions WHERE user_id=? AND board_id=?",
                             (user_id, board_id))
        return row["role"] if row else None

    # ---- board objects ------------------------------------------------------------------------
    def save_object(self, board_id: int, board_object: dict) -> None:
        """Insert a new object, or update it if an object with this id is already saved."""
        sql = ("INSERT INTO board_objects(id, board_id, kind, x, y, w, h, content, color, creator,"
               " created, modified) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) "
               "ON CONFLICT(id) DO UPDATE SET x=excluded.x, y=excluded.y, w=excluded.w, h=excluded.h,"
               " content=excluded.content, color=excluded.color, modified=excluded.modified")
        # The order here must match the order of the column names above.
        values = (board_object["id"], board_id, board_object["kind"],
                  board_object["x"], board_object["y"], board_object["w"], board_object["h"],
                  board_object["content"], board_object["color"], board_object["creator"],
                  board_object["created"], board_object["modified"])
        self._write(sql, values)

    def load_objects(self, board_id: int) -> list[dict]:
        # The column names come from our own constant above, never from a user.
        column_list = ", ".join(OBJECT_COLUMNS)
        rows = self._read_all(f"SELECT {column_list} FROM board_objects WHERE board_id=? ORDER BY created",
                              (board_id,))
        return [dict(row) for row in rows]

    def delete_object(self, board_id: int, object_id: str) -> None:
        self._write("DELETE FROM board_objects WHERE id=? AND board_id=?", (object_id, board_id))

    # ---- pictures ------------------------------------------------------------------------------
    def save_image(self, board_id: int, image_id: str, data: bytes) -> None:
        self._write("INSERT INTO images(id, board_id, data, created) VALUES(?,?,?,?)",
                    (image_id, board_id, data, time.time()))

    def get_image(self, board_id: int, image_id: str) -> bytes | None:
        """The PNG file, or None if this board has no picture with that id."""
        row = self._read_one("SELECT data FROM images WHERE id=? AND board_id=?", (image_id, board_id))
        return bytes(row["data"]) if row else None

    def count_images(self, board_id: int) -> int:
        return self._read_one("SELECT COUNT(*) AS total FROM images WHERE board_id=?", (board_id,))["total"]

    # ---- folders -----------------------------------------------------------------------------
    def create_folder(self, owner_id: int, name: str, color: str) -> int:
        try:
            cursor = self._write("INSERT INTO folders(owner_id, name, color) VALUES(?,?,?)",
                                 (owner_id, name, color))
        except sqlite3.IntegrityError as error:  # the user already has a folder with this name
            raise DuplicateError("you already have a folder with that name") from error
        return cursor.lastrowid

    def list_folders(self, owner_id: int):
        return self._read_all("SELECT id, name, color FROM folders WHERE owner_id=? ORDER BY name",
                              (owner_id,))

    def get_folder(self, folder_id: int):
        return self._read_one("SELECT id, owner_id, name, color FROM folders WHERE id=?", (folder_id,))

    def count_folders(self, owner_id: int) -> int:
        return self._read_one("SELECT COUNT(*) AS total FROM folders WHERE owner_id=?", (owner_id,))["total"]

    def rename_folder(self, folder_id: int, name: str) -> None:
        try:
            self._write("UPDATE folders SET name=? WHERE id=?", (name, folder_id))
        except sqlite3.IntegrityError as error:
            raise DuplicateError("you already have a folder with that name") from error

    def delete_folder(self, folder_id: int) -> None:
        self._write("DELETE FROM folders WHERE id=?", (folder_id,))

    def set_board_folder(self, user_id: int, board_id: int, folder_id: int | None) -> None:
        """Put a board in a folder for this user. `folder_id` None means "Unfiled"."""
        if folder_id is None:
            self._write("DELETE FROM board_folders WHERE user_id=? AND board_id=?", (user_id, board_id))
            return
        self._write("INSERT INTO board_folders(user_id, board_id, folder_id) VALUES(?,?,?) "
                    "ON CONFLICT(user_id, board_id) DO UPDATE SET folder_id=excluded.folder_id",
                    (user_id, board_id, folder_id))

    def folder_of_each_board(self, user_id: int) -> dict:
        """Returns {board id: folder id} for the boards this user has filed."""
        rows = self._read_all("SELECT board_id, folder_id FROM board_folders WHERE user_id=?", (user_id,))
        return {row["board_id"]: row["folder_id"] for row in rows}

    # ---- people -------------------------------------------------------------------------------
    def find_users(self, name_part: str, except_user_id: int, limit: int):
        """Users whose name contains `name_part` (an empty text matches everyone)."""
        # In a LIKE pattern "%" and "_" are wildcards, so a typed "%" must be escaped to
        # mean a plain percent sign. ESCAPE tells SQLite which character does the escaping.
        escaped = name_part.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return self._read_all("SELECT id, username, last_seen FROM users "
                              "WHERE id != ? AND username LIKE ? ESCAPE '\\' ORDER BY username LIMIT ?",
                              (except_user_id, f"%{escaped}%", limit))

    def get_username(self, user_id: int) -> str | None:
        row = self._read_one("SELECT username FROM users WHERE id=?", (user_id,))
        return row["username"] if row else None

    def touch_last_seen(self, user_id: int) -> None:
        self._write("UPDATE users SET last_seen=strftime('%s','now') WHERE id=?", (user_id,))

    # ---- friends ------------------------------------------------------------------------------
    def get_friendship(self, user_id: int, other_id: int):
        """The friendship row between two users, whichever of them asked first (or None)."""
        return self._read_one("SELECT requester_id, addressee_id, status FROM friendships "
                              "WHERE (requester_id=? AND addressee_id=?) OR (requester_id=? AND addressee_id=?)",
                              (user_id, other_id, other_id, user_id))

    def create_friend_request(self, requester_id: int, addressee_id: int) -> None:
        self._write("INSERT INTO friendships(requester_id, addressee_id, status) VALUES(?,?,'pending')",
                    (requester_id, addressee_id))

    def accept_friend_request(self, requester_id: int, addressee_id: int) -> None:
        self._write("UPDATE friendships SET status='accepted' WHERE requester_id=? AND addressee_id=?",
                    (requester_id, addressee_id))

    def delete_friendship(self, user_id: int, other_id: int) -> None:
        """Removes a friendship or a request, whichever direction it was made in."""
        self._write("DELETE FROM friendships WHERE (requester_id=? AND addressee_id=?) "
                    "OR (requester_id=? AND addressee_id=?)", (user_id, other_id, other_id, user_id))

    def list_friendships(self, user_id: int):
        """Every friendship and request this user is part of, with both usernames."""
        return self._read_all(
            "SELECT f.requester_id, f.addressee_id, f.status, "
            "       requester.username AS requester, addressee.username AS addressee, "
            "       requester.last_seen AS requester_last_seen, addressee.last_seen AS addressee_last_seen "
            "FROM friendships f "
            "JOIN users requester ON requester.id = f.requester_id "
            "JOIN users addressee ON addressee.id = f.addressee_id "
            "WHERE f.requester_id=? OR f.addressee_id=?", (user_id, user_id))

    # ---- invitations -------------------------------------------------------------------------
    def create_invitation(self, board_id: int, from_user_id: int, to_user_id: int) -> None:
        # Inviting the same person twice just keeps the one invitation.
        self._write("INSERT INTO invitations(board_id, from_user_id, to_user_id) VALUES(?,?,?) "
                    "ON CONFLICT(board_id, to_user_id) DO UPDATE SET from_user_id=excluded.from_user_id",
                    (board_id, from_user_id, to_user_id))

    def list_invitations(self, to_user_id: int):
        return self._read_all("SELECT i.board_id, b.name AS board_name, u.username AS invited_by "
                              "FROM invitations i JOIN boards b ON b.id = i.board_id "
                              "JOIN users u ON u.id = i.from_user_id WHERE i.to_user_id=? ORDER BY b.name",
                              (to_user_id,))

    def invited_user_ids(self, board_id: int) -> set:
        rows = self._read_all("SELECT to_user_id FROM invitations WHERE board_id=?", (board_id,))
        return {row["to_user_id"] for row in rows}

    def delete_invitation(self, board_id: int, to_user_id: int) -> bool:
        """Returns True if there was an invitation to delete."""
        cursor = self._write("DELETE FROM invitations WHERE board_id=? AND to_user_id=?", (board_id, to_user_id))
        return cursor.rowcount > 0

    def member_user_ids(self, board_id: int) -> set:
        rows = self._read_all("SELECT user_id FROM permissions WHERE board_id=?", (board_id,))
        return {row["user_id"] for row in rows}
