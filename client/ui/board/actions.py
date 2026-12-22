"""Changing the board: add, change, delete, duplicate, undo and redo.

Every change goes to the server, which checks it and tells everyone else. Replies arrive
later, so these methods take functions to call "when the answer is in".

    - A CHANGE is shown on screen immediately and confirmed afterwards (feels fast).
    - ADD and DELETE are shown once the server agrees (it chooses the id, and it may
      refuse to delete something that is not yours).

Each successful action is remembered in `history`, so it can be undone.
"""
from __future__ import annotations

import time

from client.ui.board.history import Added, Changed, Deleted, History
from common.models import EDITABLE_FIELDS

DUPLICATE_OFFSET = 24  # how far a copy is placed from the original
# While dragging, how often the others are told: at most every 0.05 s, or less often
# when many objects are being moved at once.
LIVE_UPDATE_MIN_SECONDS = 0.05
LIVE_UPDATE_SECONDS_PER_OBJECT = 0.02  # extra waiting time for every object that is being moved


class ReplyCollector:
    """Waits for several server replies, then calls one function with all the results."""

    def __init__(self, expected: int, when_complete):
        self.remaining = expected
        self.results: list = []
        self.when_complete = when_complete

    def add(self, result) -> None:
        """Pass None for a request that failed."""
        if result is not None:
            self.results.append(result)
        self.remaining -= 1
        if self.remaining == 0:
            self.when_complete(self.results)


class BoardActions:
    """Every change the user makes to the board (create, move, delete, recolour...).

    Each method sends the change to the server and records it in `history`, so that undo and
    redo can send the opposite change later.
    """

    def __init__(self, board):
        self.board = board  # the BoardFrame
        self.history = History()
        self._objects_being_restored = 0  # undo/redo waits while this is above 0
        self._last_live_update = 0.0

    def _request(self, request_type: str, callback, **fields) -> None:
        self.board.app.network.request(request_type, callback, **fields)

    # ---- single requests to the server --------------------------------------------------
    def _send_add(self, kind: str, fields: dict, when_done) -> None:
        """`when_done` receives the new object, or None if the server refused."""
        def on_response(response):
            if not self.board.winfo_exists():  # we left the board in the meantime
                return
            if response["ok"]:
                self.board.put_object(response["object"])
            else:
                self.board.app.show_error(response["error"])
            when_done(response.get("object"))

        self._request("obj_add", on_response, kind=kind, fields=fields)

    def _send_delete(self, object_id: str, when_done) -> None:
        """`when_done` receives the object that was removed, or None."""
        def on_response(response):
            if not self.board.winfo_exists():
                return
            removed = None
            if response["ok"]:
                removed = self.board.remove_object(object_id)
            else:
                self.board.app.show_error(response["error"])
            when_done(removed)

        self._request("obj_delete", on_response, id=object_id)

    def _send_change(self, object_id: str, fields: dict) -> None:
        """Show a change on screen immediately, then ask the server to make it for real.

        Showing it first makes the board feel instant. If the server refuses, the board is reloaded.
        """
        board_object = self.board.objects.get(object_id)
        if board_object is None:
            return
        board_object.update(fields)  # show it right away
        self.board.draw_object(object_id)

        def on_response(response):
            if not self.board.winfo_exists():
                return
            if not response["ok"]:
                self._reload_after_refusal(response["error"])
                return
            # Do not overwrite the position while the user is already dragging it again.
            if not self.board.mouse.is_dragging(object_id) and object_id in self.board.objects:
                self.board.objects[object_id] = response["object"]
                self.board.draw_object(object_id)
                self.board.draw_selection()

        self._request("obj_update", on_response, id=object_id, fields=fields)

    def _reload_after_refusal(self, reason: str) -> None:
        """We showed a change the server refused: fetch the true state again."""
        self.board.app.show_error(reason)

        def on_response(response):
            if self.board.winfo_exists() and response.get("ok"):
                self.board.reload(response["objects"])

        self._request("join_board", on_response, board_id=self.board.board_id)

    def send_live_update(self, object_ids, field_names) -> None:
        """Let teammates watch a drag while it happens. Not remembered for undo."""
        minimum_wait = max(LIVE_UPDATE_MIN_SECONDS, LIVE_UPDATE_SECONDS_PER_OBJECT * len(object_ids))
        if time.time() - self._last_live_update < minimum_wait:
            return
        self._last_live_update = time.time()
        for object_id in object_ids:
            board_object = self.board.objects.get(object_id)
            if board_object:
                fields = {name: board_object[name] for name in field_names}
                self._request("obj_update", None, id=object_id, fields=fields)

    # ---- things the user does -----------------------------------------------------------
    def change(self, changes: list) -> None:
        """Apply a list of `Changed` actions and remember them as one undo step."""
        if not changes:
            return
        for item in changes:
            self._send_change(item.object_id, item.after)
        self.history.remember(changes)
        self.board.draw_selection()

    def create(self, new_objects: list, select_them=False) -> None:
        """`new_objects` is a list of (kind, fields)."""
        def when_all_added(added_objects):
            self.history.remember([Added(board_object) for board_object in added_objects])
            if select_them:
                self.board.select(board_object["id"] for board_object in added_objects)
            self.board.controls.update_buttons()

        replies = ReplyCollector(len(new_objects), when_all_added)
        for kind, fields in new_objects:
            self._send_add(kind, fields, replies.add)

    def duplicate_selected(self) -> None:
        self.board.editor.commit()
        copies = []
        for board_object in self.board.objects_oldest_first():
            if board_object["id"] in self.board.selection:
                fields = {name: board_object[name] for name in EDITABLE_FIELDS}
                fields["x"] += DUPLICATE_OFFSET
                fields["y"] += DUPLICATE_OFFSET
                copies.append((board_object["kind"], fields))
        if copies:
            self.create(copies, select_them=True)

    def delete_selected(self) -> None:
        if self.board.editor.is_open or not self.board.selection:
            return  # while typing, the Delete key edits the text instead
        self.delete_many(list(self.board.selection))  # a copy: the selection shrinks as we go

    def delete_many(self, object_ids: list) -> None:
        """Delete several objects. One undo step brings them all back."""
        if not object_ids:
            return

        def when_all_deleted(deleted_objects):
            # The eraser hides objects before asking the server. If the server refused
            # (for example, the object belongs to someone else), show it again.
            for object_id in object_ids:
                if object_id in self.board.objects:
                    self.board.draw_object(object_id)
            if not deleted_objects:
                return
            self.history.remember([Deleted(board_object) for board_object in deleted_objects])
            self.board.controls.update_buttons()
            count = len(deleted_objects)
            message = "Item deleted" if count == 1 else f"{count} items deleted"
            self.board.app.notify(message, action_label="Undo", on_action=self.undo)

        replies = ReplyCollector(len(object_ids), when_all_deleted)
        for object_id in object_ids:
            self._send_delete(object_id, replies.add)

    # ---- undo and redo ------------------------------------------------------------------
    def undo(self) -> None:
        self._replay(self.history.undo, is_undo=True)

    def redo(self) -> None:
        self._replay(self.history.redo, is_undo=False)

    def _replay(self, take_step, is_undo: bool) -> None:
        """Undo or redo one step. `take_step` is the History method that hands over that step."""
        self.board.editor.commit()
        # A restored object has no id yet; wait for it before touching history again.
        if self._objects_being_restored:
            return
        step = take_step()
        if step is None:
            return

        to_select: list = []
        for action in list(step):  # a copy, because restoring can modify the step
            if isinstance(action, Changed):
                if action.object_id in self.board.objects:
                    self._send_change(action.object_id, action.before if is_undo else action.after)
                    to_select.append(action.object_id)
                continue
            # Undoing an "added" object means deleting it, and redoing a "deleted" one also does.
            must_delete = (isinstance(action, Added) and is_undo) or (isinstance(action, Deleted) and not is_undo)
            if must_delete:
                if action.board_object["id"] in self.board.objects:
                    self._send_delete(action.board_object["id"], lambda removed: None)
            else:
                self._restore(action.board_object)
        self.board.select(to_select)

    def _restore(self, old_object: dict) -> None:
        """Bring back a deleted object. It gets a new id, which history must learn."""
        self._objects_being_restored += 1
        old_id = old_object["id"]

        def when_added(new_object):
            self._objects_being_restored -= 1
            if new_object:
                self.history.replace_id(old_id, new_object["id"])
                self.board.select(self.board.selection | {new_object["id"]})

        fields = {name: old_object[name] for name in EDITABLE_FIELDS}
        self._send_add(old_object["kind"], fields, when_added)
