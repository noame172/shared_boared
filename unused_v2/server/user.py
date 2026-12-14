"""User and role definitions."""
from __future__ import annotations


class Role:
    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"
    ASSIGNABLE = (EDITOR, VIEWER)          # roles an owner may hand out
    CAN_EDIT = (OWNER, EDITOR)


class User:
    """An authenticated account bound to one client connection."""

    def __init__(self, user_id: int, username: str):
        self._id = user_id
        self._username = username

    @property
    def id(self) -> int:
        return self._id

    @property
    def username(self) -> str:
        return self._username

    @staticmethod
    def can_edit(role: str | None) -> bool:
        return role in Role.CAN_EDIT

    def __repr__(self):
        return f"<User {self._username}>"
