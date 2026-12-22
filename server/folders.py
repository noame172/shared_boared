"""Folders: a private way for each user to sort their list of boards.

A folder belongs to ONE user. Other people never see it, and putting a board in a folder
does not change the board itself. Deleting a folder never deletes its boards: they just go
back to being "unfiled".
"""
from __future__ import annotations

from common.models import COLOR_PATTERN, ValidationError
from server.board import LimitExceeded, NotFound, PermissionDenied, User
from server.database import DatabaseManager

MAX_FOLDERS_PER_USER = 30
MAX_FOLDER_NAME_LENGTH = 24


class FolderManager:
    """The rules for folders: limits, names, and that a folder belongs to one user.

    The saving itself is done by the database (see database.py).
    """

    def __init__(self, database: DatabaseManager):
        self._database = database

    def list_folders(self, user: User) -> list[dict]:
        return [dict(row) for row in self._database.list_folders(user.id)]

    def create_folder(self, user: User, name, color) -> int:
        """Returns the id of the new folder."""
        clean_name = self._check_name(name)
        if not isinstance(color, str) or not COLOR_PATTERN.match(color):
            raise ValidationError("color must look like #rrggbb")
        if self._database.count_folders(user.id) >= MAX_FOLDERS_PER_USER:
            raise LimitExceeded(f"you can have at most {MAX_FOLDERS_PER_USER} folders")
        return self._database.create_folder(user.id, clean_name, color)

    def rename_folder(self, user: User, folder_id, name) -> None:
        self._get_own_folder(user, folder_id)
        self._database.rename_folder(folder_id, self._check_name(name))

    def delete_folder(self, user: User, folder_id) -> None:
        self._get_own_folder(user, folder_id)
        self._database.delete_folder(folder_id)

    def move_board(self, user: User, board_id, folder_id) -> None:
        """Put a board in one of the user's folders. `folder_id` None means "unfiled"."""
        if isinstance(board_id, bool) or not isinstance(board_id, int):
            raise ValidationError("board_id must be an integer")
        if self._database.get_board(board_id) is None:
            raise NotFound("no such board")
        if folder_id is not None:
            self._get_own_folder(user, folder_id)
        self._database.set_board_folder(user.id, board_id, folder_id)

    def folder_of_each_board(self, user: User) -> dict:
        """{board id: folder id} for the boards this user has put in folders."""
        return self._database.folder_of_each_board(user.id)

    # ---- helpers -------------------------------------------------------------------------
    def _get_own_folder(self, user: User, folder_id) -> dict:
        """Returns the folder, or raises an error if it is missing or belongs to someone else."""
        if isinstance(folder_id, bool) or not isinstance(folder_id, int):
            raise ValidationError("folder_id must be an integer")
        folder = self._database.get_folder(folder_id)
        if folder is None:
            raise NotFound("no such folder")
        if folder["owner_id"] != user.id:
            raise PermissionDenied("that folder belongs to someone else")
        return dict(folder)

    @staticmethod
    def _check_name(name) -> str:
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= MAX_FOLDER_NAME_LENGTH:
            raise ValidationError(f"folder name must be 1-{MAX_FOLDER_NAME_LENGTH} characters")
        return name.strip()
