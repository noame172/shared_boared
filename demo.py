"""Automatic test of the whole system, without any window:  python3 demo.py

It starts a real server with a temporary database, connects three users and checks that
everything works. Each check prints PASS or FAIL. Each `check_...` function below is one
numbered section of the output.
"""
import logging
import socket
import struct
import sqlite3
import tempfile
import threading
import time
from pathlib import Path

import setup_env
from client.net import NetworkClient
from config import CERTIFICATE_FOLDER
from security import SecretsManager
from server.ai import AIManager, AIResponseError
from server.database import DatabaseManager
from server.server import BoardServer

PASSWORD = "demo-pass-123"
OBJECTS_PER_USER = 40  # how many objects each user adds in the "everyone at once" test

results = []  # True or False for every check that ran


def check(label: str, passed: bool, detail: str = "") -> None:
    status = "PASS" if passed else "FAIL"
    suffix = f" - {detail}" if detail else ""
    print(f"  [{status}] {label}{suffix}")
    results.append(passed)


def wait_for_pushes() -> None:
    """Updates to other users arrive a moment after the reply, so give them time."""
    time.sleep(0.2)


def connect_and_log_in(port: int, username: str, received: list) -> NetworkClient:
    """`received` collects every push this user gets."""
    client = NetworkClient(str(CERTIFICATE_FOLDER / "server.crt"))
    client.on_push = received.append
    client.connect("127.0.0.1", port)
    response = client.request_sync("register", username=username, password=PASSWORD)
    assert response["ok"], response
    response = client.request_sync("login", username=username, password=PASSWORD)
    assert response["ok"], response
    return client


def check_login_security(clients: dict, database_file: Path) -> None:
    print("1. TLS + registration + login")
    alice = clients["alice"]
    check("3 clients connected over encrypted channel", alice.tls_version.startswith("TLS"), alice.tls_version)

    response = alice.request_sync("login", username="alice", password="wrong-password")
    check("wrong password rejected", not response["ok"], response.get("error", ""))

    response = alice.request_sync("login", username="' OR '1'='1' --", password="x' OR '1'='1")
    check("SQL injection attempt rejected", not response["ok"])

    rows = sqlite3.connect(database_file).execute("SELECT username, salt, pw_hash FROM users").fetchall()
    no_plain_passwords = all(b"demo-pass" not in bytes(stored_hash) and len(bytes(salt)) == 16
                             for _name, salt, stored_hash in rows)
    check("passwords stored as salted hashes (no plaintext)", no_plain_passwords)
    different_salts = {bytes(salt) for _name, salt, _hash in rows}
    check("every user has a different salt", len(different_salts) == len(rows))


def check_live_sharing(clients: dict, received: dict) -> tuple:
    """Returns (board id, the sticky note alice created)."""
    print("\n2. Boards + real-time sync")
    alice, bob, carol = clients["alice"], clients["bob"], clients["carol"]
    created = alice.request_sync("create_board", name="Sprint Planning")
    board_id, invite_code = created["board_id"], created["invite_code"]

    response = bob.request_sync("join_board", board_id=board_id)
    check("joining without an invite code is refused",
          not response["ok"] and response["code"] == "inviterequired")
    response = bob.request_sync("join_board", board_id=board_id, invite_code="WRONG123")
    check("wrong invite code is refused", not response["ok"] and response["code"] == "forbidden")
    response = alice.request_sync("join_board", board_id=board_id)
    check("owner joins without a code and sees it",
          response["ok"] and response.get("invite_code") == invite_code, invite_code)
    for member in (bob, carol):
        response = member.request_sync("join_board", board_id=board_id, invite_code=invite_code.lower())
        assert response["ok"], response
        check("member does not receive the invite code", "invite_code" not in response)

    wait_for_pushes()
    online = received["alice"][-1]["users"]
    check("presence pushed to everyone", online == ["alice", "bob", "carol"], str(online))

    response = alice.request_sync("obj_add", kind="sticky",
                                  fields={"x": 50, "y": 60, "content": "Design login screen"})
    sticky = response["object"]
    wait_for_pushes()
    additions = [message for message in received["bob"] if message.get("event") == "obj_added"]
    check("bob instantly receives alice's sticky note",
          bool(additions) and additions[0]["object"]["content"] == "Design login screen")

    alice.request_sync("obj_update", id=sticky["id"], fields={"x": 300, "y": 220})
    wait_for_pushes()
    moves = [message for message in received["carol"] if message.get("event") == "obj_updated"]
    check("carol sees the move", bool(moves) and moves[-1]["object"]["x"] == 300)
    return board_id, sticky


def check_everyone_at_once(server: BoardServer, clients: dict, received: dict, board_id: int) -> None:
    print(f"\n3. Concurrent editing (3 threads x {OBJECTS_PER_USER} objects at once)")
    failures = []

    def add_many(client, tag):
        for number in range(OBJECTS_PER_USER):
            kind = "rect" if number % 2 else "text"  # alternate between the two
            fields = {"x": number * 10, "y": number * 5, "content": f"{tag}-{number}"}
            response = client.request_sync("obj_add", kind=kind, fields=fields)
            if not response["ok"]:
                failures.append(response)

    threads = [threading.Thread(target=add_many, args=(client, name[0])) for name, client in clients.items()]
    started = time.time()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()  # wait for it to finish
    time.sleep(0.5)

    expected_total = 3 * OBJECTS_PER_USER + 1  # +1 for alice's sticky note
    on_server = server.boards.get_board(board_id).snapshot()
    check("no errors under concurrency", not failures)
    check(f"server holds exactly {expected_total} objects", len(on_server) == expected_total,
          f"{len(on_server)} in {time.time() - started:.2f}s")
    check("database matches memory", len(server.database.load_objects(board_id)) == expected_total)

    for name in clients:
        expected = 2 * OBJECTS_PER_USER  # everything the other two users added
        if name != "alice":
            expected += 1  # and alice's sticky note
        actual = sum(1 for message in received[name] if message.get("event") == "obj_added")
        check(f"{name} received every other user's objects", actual == expected, f"{actual}/{expected}")


def check_permissions_and_bad_input(port: int, clients: dict, sticky: dict) -> None:
    print("\n4. Permissions + validation")
    alice, bob = clients["alice"], clients["bob"]
    response = bob.request_sync("obj_delete", id=sticky["id"])
    check("editor cannot delete someone else's object",
          not response["ok"] and response["code"] == "forbidden", response.get("error", ""))
    response = alice.request_sync("obj_delete", id=sticky["id"])
    check("owner can delete any object", response["ok"])

    response = bob.request_sync("obj_add", kind="rect", fields={"x": 1e99, "y": 0})
    check("out-of-range coordinates rejected", not response["ok"] and response["code"] == "invalid")
    response = bob.request_sync("obj_add", kind="hexagon", fields={"x": 1, "y": 1})
    check("unknown object type rejected", not response["ok"])
    response = bob.request_sync("obj_add", kind="text", fields={"x": 1, "y": 1, "content": "x" * 5000})
    check("oversized content rejected", not response["ok"])

    # Connect without encryption and claim a 2 GB message: the server must hang up.
    intruder = socket.create_connection(("127.0.0.1", port))
    intruder.sendall(struct.pack(">I", 2_000_000_000))
    intruder.settimeout(3)
    try:
        closed = intruder.recv(10) == b""
    except (OSError, socket.timeout):
        closed = True
    check("garbage / plaintext connection dropped", closed)


def check_ai(clients: dict) -> None:
    print("\n5. AI analysis pipeline")
    alice = clients["alice"]
    for text in ("Fix login bug", "Login page design", "Write login tests", "Deploy release"):
        alice.request_sync("obj_add", kind="sticky", fields={"x": 10, "y": 10, "content": text})

    response = alice.request_sync("ai_analyze", timeout=60)
    analysis = response.get("analysis", {})
    expected_keys = {"summary", "key_topics", "categories", "suggestions", "provider"}
    check("structured analysis returned and validated",
          response["ok"] and expected_keys <= set(analysis), analysis.get("provider", ""))
    if response["ok"]:
        groups = [(group["name"], len(group["object_ids"])) for group in analysis["categories"]]
        print(f"      summary : {analysis['summary']}")
        print(f"      topics  : {analysis['key_topics']}")
        print(f"      groups  : {groups}")

    made_up = '{"summary": "x", "categories": [{"name": "n", "object_ids": ["deadbeef"]}]}'
    try:
        result = AIManager.parse_response(made_up, set())
        check("hallucinated ids are stripped from LLM output", result["categories"] == [])
    except AIResponseError as error:
        check("LLM output parsing", False, str(error))
    try:
        AIManager.parse_response("sorry, I cannot do that", set())
        check("non-JSON LLM output rejected", False)
    except AIResponseError:
        check("non-JSON LLM output rejected", True)


def check_export_and_import(clients: dict, export_folder: Path) -> None:
    print("\n6. Export / import (file system)")
    alice = clients["alice"]
    exported = alice.request_sync("export_board")
    files = list(export_folder.glob("*.json"))
    check("board exported to a file on the server", exported["ok"] and len(files) == 1,
          files[0].name if files else "")

    copy_id = alice.request_sync("create_board", name="Restored copy")["board_id"]
    alice.request_sync("join_board", board_id=copy_id)
    response = alice.request_sync("import_board", objects=exported["data"]["objects"][:50])
    check("backup re-imported into a new board", response["ok"] and response["imported"] == 50)


def check_data_is_saved(server: BoardServer, database_file: Path, board_id: int) -> None:
    print("\n7. Persistence")
    server.shutdown()
    reopened = DatabaseManager(database_file)
    check("data survives a server restart", len(reopened.load_objects(board_id)) == 124)


def main() -> int:
    """Returns 0 if everything passed and 1 otherwise."""
    logging.basicConfig(level=logging.WARNING)
    setup_env.ensure_secrets()
    setup_env.ensure_certificate()

    temporary_folder = Path(tempfile.mkdtemp(prefix="board_demo_"))
    database_file = temporary_folder / "demo.db"
    export_folder = temporary_folder / "exports"
    server = BoardServer("127.0.0.1", 0, DatabaseManager(database_file), SecretsManager(),
                         CERTIFICATE_FOLDER / "server.crt", CERTIFICATE_FOLDER / "server.key", export_folder)
    server.start_background()
    port = server.address[1]
    print(f"Server up on 127.0.0.1:{port}  (AI provider: {server.ai.provider_name})\n")

    received = {"alice": [], "bob": [], "carol": []}
    clients = {name: connect_and_log_in(port, name, pushes) for name, pushes in received.items()}

    # The order matters: later checks use the board and objects made by earlier ones.
    check_login_security(clients, database_file)
    board_id, sticky = check_live_sharing(clients, received)
    check_everyone_at_once(server, clients, received, board_id)
    check_permissions_and_bad_input(port, clients, sticky)
    check_ai(clients)
    check_export_and_import(clients, export_folder)
    check_data_is_saved(server, database_file, board_id)

    print(f"\n{sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
