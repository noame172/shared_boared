"""A board may hold any number of objects, and must still open when it is very big."""
from __future__ import annotations

import json
import socket
import threading
import unittest

from client.ui.board.importing import MAX_BATCH_BYTES, split_into_batches
from common.models import ValidationError
from common.protocol import (MAX_TO_CLIENT_BYTES, MAX_TO_SERVER_BYTES, ProtocolError, receive_message,
                             send_message)
from server.board import BoardManager, User
from server.database import DatabaseManager

OBJECT_COUNT = 1500  # well past the old limit of 1000


class LargeBoards(unittest.TestCase):
    def test_a_board_takes_more_than_a_thousand_objects(self):
        database = DatabaseManager(":memory:")  # a throwaway database, not saved to a file
        user = User(database.create_user("alice", b"not a real salt", b"not a real hash"), "alice")
        boards = BoardManager(database)
        board_id = boards.create_board(user, "big")  # its creator becomes the owner

        for _ in range(OBJECT_COUNT):
            boards.add_object(user, board_id, "rect", {"x": 0, "y": 0, "w": 10, "h": 10})

        self.assertEqual(len(boards.get_board(board_id)), OBJECT_COUNT)

    def test_a_big_board_can_be_sent_to_a_client_but_not_to_the_server(self):
        message = {"type": "response", "objects": ["x" * 1000] * 2000}  # about 2 MB
        sender, receiver = socket.socketpair()
        with sender, receiver:
            with self.assertRaises(ProtocolError):
                send_message(sender, message, MAX_TO_SERVER_BYTES)

            # Sending waits until the other side reads, so it needs its own thread.
            thread = threading.Thread(target=send_message, args=(sender, message, MAX_TO_CLIENT_BYTES))
            thread.start()
            self.assertEqual(receive_message(receiver, MAX_TO_CLIENT_BYTES), message)
            thread.join()

    def test_a_big_file_is_split_into_batches_that_fit_in_one_message(self):
        items = [{"kind": "sticky", "x": 0, "y": 0, "content": "n" * 100} for _ in range(5000)]

        batches = split_into_batches(items, "alice")

        self.assertGreater(len(batches), 1)
        self.assertEqual(sum(len(batch) for batch in batches), len(items))
        for batch in batches:
            self.assertLess(len(json.dumps(batch, separators=(",", ":"))), MAX_BATCH_BYTES + 100)

    def test_one_bad_object_rejects_the_whole_file(self):
        items = [{"kind": "rect", "x": 0, "y": 0, "w": 10, "h": 10}, {"kind": "nonsense"}]
        with self.assertRaises(ValidationError):
            split_into_batches(items, "alice")


if __name__ == "__main__":
    unittest.main()
