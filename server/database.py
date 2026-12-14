"""Everything that is saved to disk, in an SQLite database (a database kept in one file).

Important safety rule: values are NEVER pasted into the SQL text. The SQL has "?" marks
and the values are passed separately. That is what prevents "SQL injection", where a
user types SQL into a text box to make the database do something else.
"""
from __future__ import annotations

import secrets
import sqlite3
import threading
from pathlib import Path

# The tables. "IF NOT EXISTS" means running this on an existing database changes nothing.
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,   -- "Dan" and "dan" are the same user
    salt BLOB NOT NULL,                             -- see security.py
    pw_hash BLOB NOT NULL,
    created REAL NOT NULL DEFAULT (strftime('%s','now'))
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
-- who is a member of which board, and what they may do there
CREATE TABLE IF NOT EXISTS permissions(
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK(role IN ('owner','editor','viewer')),
    PRIMARY KEY(user_id, board_id)
);
"""

# The characters invite codes are made of. 0, O, 1 and I are left out because they look alike.
INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
INVITE_LENGTH = 8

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
        """Databases made before invite codes existed need the column added and filled."""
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

    def close(self) -> None:
        with self._lock:
            self._connection.close()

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

    def get_user(self, user_id: int):
        return self._read_one("SELECT * FROM users WHERE id = ?", (user_id,))

    def update_password(self, user_id: int, salt: bytes, password_hash: bytes) -> None:
        self._write("UPDATE users SET salt=?, pw_hash=? WHERE id=?", (salt, password_hash, user_id))

    def delete_user(self, user_id: int) -> None:
        self._write("DELETE FROM users WHERE id = ?", (user_id,))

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

    def rename_board(self, board_id: int, name: str) -> None:
        self._write("UPDATE boards SET name=? WHERE id=?", (name, board_id))

    def delete_board(self, board_id: int) -> None:
        self._write("DELETE FROM boards WHERE id = ?", (board_id,))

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
