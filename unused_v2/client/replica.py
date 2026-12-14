"""The client's local copy of a board, kept in step by server events."""
from __future__ import annotations

from common.models import BoardObject, ValidationError


class BoardReplica:
    def __init__(self):
        self.objects: dict[str, BoardObject] = {}
        self.users: list[str] = []

    def load(self, object_dicts: list[dict]) -> None:
        self.objects = {}
        for d in object_dicts:
            obj = BoardObject.from_dict(d)
            self.objects[obj.id] = obj

    def upsert(self, object_dict: dict) -> BoardObject:
        obj = BoardObject.from_dict(object_dict)
        self.objects[obj.id] = obj
        return obj

    def remove(self, object_id: str) -> BoardObject | None:
        return self.objects.pop(object_id, None)

    def ordered(self) -> list[BoardObject]:
        return sorted(self.objects.values(), key=lambda o: (o.created_at, o.id))

    def topmost_at(self, x: float, y: float) -> BoardObject | None:
        for obj in reversed(self.ordered()):
            if obj.contains(x, y):
                return obj
        return None

    def apply_event(self, msg: dict):
        """Apply a pushed event. Returns (kind, payload) or None if not a board event."""
        kind = msg.get("type")
        try:
            if kind in ("object_added", "object_updated"):
                return kind, self.upsert(msg["object"])
            if kind == "object_deleted":
                return kind, (msg["object_id"], self.remove(msg["object_id"]))
        except (KeyError, ValidationError):
            return None
        if kind == "users":
            self.users = list(msg.get("users", []))
            return kind, self.users
        return None

    def snapshot(self) -> list[dict]:
        return [o.to_dict() for o in self.ordered()]
