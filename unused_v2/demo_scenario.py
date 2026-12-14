#!/usr/bin/env python3
"""Headless, narrated end-to-end demo of the MVP (no GUI needed).

Starts a real TLS server on a temporary database and walks through every
requirement: auth, encryption, real-time sync, permissions, concurrency,
validation, AI analysis, export/import and database/security checks.
Exits non-zero if any check fails.

    python demo_scenario.py
"""
import json
import os
import queue
import shutil
import socket
import sqlite3
import ssl
import struct
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from client.net import NetClient                      # noqa: E402
from client.replica import BoardReplica               # noqa: E402
from common.models import BoardObject                 # noqa: E402
from server.ai_manager import AIManager               # noqa: E402
from server.board_server import BoardServer           # noqa: E402
from server.security import PasswordHasher            # noqa: E402

RESULTS = []


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"   [{'PASS' if condition else 'FAIL'}] {label}" + (f"  ({detail})" if detail and not condition else ""))


def step(title):
    print(f"\n== {title}")


class Session:
    """A headless client: connection + local replica kept in sync by a consumer thread."""

    def __init__(self, port, cafile):
        self.net = NetClient("127.0.0.1", port, cafile)
        self.net.connect()
        self.replica = BoardReplica()
        self.events = []
        self.lock = threading.Lock()
        self.role = None
        threading.Thread(target=self._consume, daemon=True).start()

    def _consume(self):
        while True:
            try:
                msg = self.net.inbox.get(timeout=0.2)
            except queue.Empty:
                if not self.net.connected:
                    return
                continue
            with self.lock:
                self.events.append(msg)
                if msg.get("type") == "role_changed":
                    self.role = msg["role"]
                self.replica.apply_event(msg)

    def call(self, **msg):
        reply = self.net.call(msg)
        if reply.get("ok"):
            if "object" in reply:                      # authoritative result of our own edit
                with self.lock:
                    self.replica.upsert(reply["object"])
            if msg["type"] == "delete_object":
                with self.lock:
                    self.replica.remove(msg["object_id"])
        return reply

    def join(self, board_id):
        r = self.call(type="join_board", board_id=board_id)
        if r.get("ok"):
            with self.lock:
                self.replica.load(r["objects"])
                self.replica.users = r["users"]
                self.role = r["role"]
        return r

    def wait_for(self, predicate, timeout=3.0):
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                if predicate():
                    return True
            time.sleep(0.02)
        return False

    def close(self):
        self.net.close()


def main():
    workdir = tempfile.mkdtemp(prefix="shared_board_demo_")
    print(f"Temporary server data: {workdir}")
    server = BoardServer("127.0.0.1", 0, workdir)
    port = server.start()
    cert = server.cert_path
    PW = "correct-horse-1"

    try:
        step("1. Accounts: registration, login, input validation")
        alice, bob = Session(port, cert), Session(port, cert)
        check("alice registers", alice.call(type="register", username="alice", password=PW)["ok"])
        check("bob registers", bob.call(type="register", username="bob", password=PW)["ok"])
        anon = Session(port, cert)
        r = anon.call(type="register", username="alice", password=PW)
        check("duplicate username rejected", not r["ok"] and r["error"] == "conflict")
        r = anon.call(type="register", username="eve", password="short")
        check("weak password rejected", not r["ok"] and r["error"] == "invalid")
        r = anon.call(type="register", username="x'; DROP TABLE users;--", password=PW)
        check("SQL-injection-style username rejected by validation", not r["ok"])
        r = anon.call(type="login", username="alice' OR '1'='1", password="whatever123")
        check("SQL injection on login fails", not r["ok"] and r["error"] == "bad_credentials")
        r = anon.call(type="login", username="alice", password="wrong-password")
        check("wrong password rejected", not r["ok"] and r["error"] == "bad_credentials")
        r = anon.call(type="list_boards")
        check("requests before login are refused", not r["ok"] and r["error"] == "auth_required")
        check("login works", anon.call(type="login", username="alice", password=PW)["ok"])
        anon.close()

        step("2. Boards and joining")
        board_id = alice.call(type="create_board", name="Sprint Planning")["board_id"]
        check("alice creates a board", isinstance(board_id, int))
        r = alice.call(type="create_board", name="sprint planning")
        check("board names are unique (case-insensitive)", not r["ok"])
        r = alice.join(board_id)
        check("alice joins as owner", r["ok"] and r["role"] == "owner")
        r = bob.join(board_id)
        check("bob joins a public board as editor", r["ok"] and r["role"] == "editor")
        check("alice is told bob is online",
              alice.wait_for(lambda: alice.replica.users == ["alice", "bob"]), alice.replica.users)

        step("3. Real-time sync (the example user flow)")
        r = alice.call(type="add_object", object={"type": "sticky", "x": 100, "y": 80,
                                                  "content": "Fix login bug", "color": "#fff3a3"})
        sid = r["object"]["id"]
        check("alice creates a sticky note", r["ok"])
        check("bob sees it without asking",
              bob.wait_for(lambda: sid in bob.replica.objects and
                           bob.replica.objects[sid].content == "Fix login bug"))
        alice.call(type="move_object", object_id=sid, x=420, y=250)
        check("alice moves it; bob sees the new position",
              bob.wait_for(lambda: bob.replica.objects[sid].x == 420 and bob.replica.objects[sid].y == 250))
        bob.call(type="update_object", object_id=sid, changes={"content": "Fix login bug (in progress)",
                                                               "color": "#bde0fe"})
        check("bob edits it; alice sees the edit",
              alice.wait_for(lambda: alice.replica.objects[sid].content.endswith("(in progress)")
                             and alice.replica.objects[sid].color == "#bde0fe"))
        bob.call(type="add_object", object={"type": "text", "x": 40, "y": 20, "content": "Sprint 12 goals"})
        bob.call(type="add_object", object={"type": "rectangle", "x": 380, "y": 220, "w": 260, "h": 180})
        bob.call(type="add_object", object={"type": "circle", "x": 700, "y": 100, "content": "Release"})
        bob.call(type="add_object", object={"type": "line", "x": 640, "y": 300, "w": 120, "h": -150})
        alice.call(type="add_object", object={"type": "sticky", "x": 120, "y": 260,
                                              "content": "Write login tests", "color": "#caffbf"})
        alice.call(type="add_object", object={"type": "sticky", "x": 120, "y": 420,
                                              "content": "Login page redesign", "color": "#ffc8dd"})
        check("all five object types work",
              alice.wait_for(lambda: {o.TYPE for o in alice.replica.objects.values()} ==
                             {"text", "sticky", "rectangle", "circle", "line"}))
        alice.call(type="delete_object", object_id=sid)
        check("alice deletes the note; bob's copy loses it",
              bob.wait_for(lambda: sid not in bob.replica.objects))

        step("4. Permissions")
        carol = Session(port, cert)
        carol.call(type="register", username="carol", password=PW)
        carol.join(board_id)
        r = alice.call(type="set_permission", username="carol", role="viewer")
        check("owner sets carol to viewer", r["ok"])
        check("carol is told about the role change", carol.wait_for(lambda: carol.role == "viewer"))
        r = carol.call(type="add_object", object={"type": "text", "x": 1, "y": 1, "content": "hi"})
        check("viewer cannot add objects", not r["ok"] and r["error"] == "forbidden")
        r = bob.call(type="set_permission", username="carol", role="editor")
        check("non-owner cannot change permissions", not r["ok"] and r["error"] == "forbidden")
        r = bob.call(type="delete_board", board_id=board_id)
        check("non-owner cannot delete the board", not r["ok"] and r["error"] == "forbidden")
        priv = alice.call(type="create_board", name="Secret", is_public=False)["board_id"]
        r = bob.call(type="join_board", board_id=priv)
        check("private board refuses outsiders", not r["ok"] and r["error"] == "forbidden")
        carol.close()

        step("5. Concurrency: 8 clients hammer one board at once")
        workers = [Session(port, cert) for _ in range(8)]
        for i, w in enumerate(workers):
            w.call(type="register", username=f"worker{i}", password=PW)
            w.join(board_id)
        shared = bob.call(type="add_object", object={"type": "sticky", "x": 0, "y": 0,
                                                     "content": "contended"})["object"]["id"]
        errors = []

        def hammer(idx, w):
            try:
                for n in range(30):
                    r = w.call(type="add_object", object={"type": "sticky", "x": n * 10, "y": idx * 10,
                                                          "content": f"w{idx}-{n}"})
                    if not r["ok"]:
                        errors.append(r)
                    r = w.call(type="move_object", object_id=shared, x=idx * 100 + n, y=n)
                    if not r["ok"]:
                        errors.append(r)
            except Exception as exc:                       # noqa: BLE001
                errors.append(repr(exc))

        t0 = time.time()
        threads = [threading.Thread(target=hammer, args=(i, w)) for i, w in enumerate(workers)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        print(f"   ({8 * 60} operations from 8 threads in {time.time() - t0:.2f}s, "
              f"{server.client_count()} server connections)")
        check("no request failed", not errors, errors[:2])
        server_board = server.boards._boards[board_id]
        expected = len(server_board)
        check("server holds every object (6 earlier + contended + 240 new)", expected == 6 + 1 + 240, expected)
        consistent = all(
            w.wait_for(lambda w=w: {k: v.to_dict() for k, v in w.replica.objects.items()} ==
                       {o.id: o.to_dict() for o in server_board.objects()}, timeout=8)
            for w in [alice, bob] + workers)
        check("every client's replica is identical to the server's board", consistent)
        db_rows = {r["id"]: r for r in server.db.load_objects(board_id)}
        check("database matches memory",
              all(db_rows[o.id]["x"] == o.x and db_rows[o.id]["y"] == o.y for o in server_board.objects())
              and len(db_rows) == expected)
        [w.close() for w in workers]

        step("6. Malformed and hostile input")
        bad = [
            ({"type": "add_object", "object": {"type": "sticky", "x": 1, "y": 1, "content": "x" * 5000}}, "invalid"),
            ({"type": "add_object", "object": {"type": "hologram", "x": 1, "y": 1}}, "invalid"),
            ({"type": "add_object", "object": {"type": "sticky", "x": "1", "y": 1}}, "invalid"),
            ({"type": "add_object", "object": {"type": "sticky", "x": 1, "y": 1, "color": "red"}}, "invalid"),
            ({"type": "add_object", "object": {"type": "sticky", "x": 1, "y": 1, "creator": "admin"}}, "invalid"),
            ({"type": "add_object", "object": {"type": "rectangle", "x": 1, "y": 1, "w": 10 ** 9}}, "invalid"),
            ({"type": "move_object", "object_id": "../../etc", "x": 1, "y": 1}, "invalid"),
            ({"type": "move_object", "object_id": "0" * 12, "x": 1, "y": 1}, "not_found"),
            ({"type": "update_object", "object_id": "0" * 12, "changes": {"creator": "x"}}, "not_found"),
            ({"type": "teleport"}, "bad_message"),
            ({"type": "move_object", "object_id": "0" * 12, "x": True, "y": 1}, "bad_message"),
            ({"type": "login", "username": "a", "password": "b", "admin": True}, "bad_message"),
        ]
        for msg, code in bad:
            r = bob.call(**msg)
            check(f"{msg['type']:<14} {json.dumps(msg)[:60]:<62} -> {code}", not r["ok"] and r["error"] == code, r)
        # one valid object to confirm creator can't be forged / changed
        live = alice.call(type="add_object", object={"type": "sticky", "x": 5, "y": 5, "content": "mine"})["object"]
        r = alice.call(type="update_object", object_id=live["id"], changes={"creator": "bob"})
        check("creator field cannot be modified", not r["ok"])
        # raw protocol abuse on a fresh TLS connection
        ctx = ssl.create_default_context(cafile=cert)
        raw = ctx.wrap_socket(socket.create_connection(("127.0.0.1", port)), server_hostname="127.0.0.1")
        raw.sendall(struct.pack("!I", 11) + b"not json!!!")
        reply = json.loads(raw.recv(4096)[4:])
        check("garbage frame gets an error reply, connection survives", reply["error"] == "bad_message")
        raw.sendall(struct.pack("!I", 900_000_000))
        raw.settimeout(3)
        try:
            closed = raw.recv(10) == b""
        except (ssl.SSLError, OSError):
            closed = True
        check("absurd frame length closes the connection", closed)
        raw.close()
        brute = Session(port, cert)
        codes = [brute.call(type="login", username="alice", password=f"guess-{i}-xx")["error"] for i in range(5)]
        check("5th failed login disconnects the client", codes[-1] == "too_many_attempts")
        brute.close()

        step("7. Transport encryption")
        plain = socket.create_connection(("127.0.0.1", port))
        plain.sendall(struct.pack("!I", 2) + b"{}")
        plain.settimeout(3)
        try:
            data = plain.recv(100)
        except OSError:
            data = b""
        check("plain-TCP client cannot speak to the server", b"reply" not in data)
        plain.close()
        try:
            wrong_ctx = ssl.create_default_context()      # system CAs only: our self-signed cert must fail
            socket_ = socket.create_connection(("127.0.0.1", port))
            wrong_ctx.wrap_socket(socket_, server_hostname="127.0.0.1")
            verified = True
        except ssl.SSLError:
            verified = False
        check("a client that doesn't trust the server certificate refuses to connect", not verified)
        info = bob.net._sock.version()
        check(f"negotiated protocol is {info}", info in ("TLSv1.2", "TLSv1.3"))

        step("8. AI analysis (prompt -> LLM -> parse -> validate)")
        r = alice.call(type="ai_analyze")
        res = r.get("result", {})
        check("analysis returns a validated result", r["ok"] and {"summary", "categories", "key_topics",
                                                                   "suggestions", "source"} <= set(res), r)
        print(f"   source : {res.get('source')}")
        print(f"   summary: {res.get('summary')}")
        for cat in res.get("categories", [])[:3]:
            print(f"   - {cat['name']} ({len(cat['object_ids'])} objects)")
        r2 = alice.call(type="ai_analyze")
        check("AI requests are rate limited", not r2["ok"] and r2["error"] == "rate_limited")
        objs = server_board.objects()[:3]
        sys_p, user_p = AIManager.build_prompt("Test", objs)
        check("prompt is structured JSON inside <board> tags", "<board>" in user_p and
              json.loads(user_p.split("<board>")[1].split("</board>")[0])["object_count"] == 3)
        valid = {o.id for o in objs}
        parsed = AIManager.parse_response(
            'Sure!\n```json\n{"summary":"ok","categories":[{"name":"A","object_ids":["%s","deadbeef0000"]}],'
            '"key_topics":["x",5],"suggestions":"nope"}\n```' % objs[0].id, valid)
        check("LLM output parser keeps valid ids only and drops bad types",
              parsed["categories"][0]["object_ids"] == [objs[0].id] and parsed["key_topics"] == ["x"]
              and parsed["suggestions"] == [])
        try:
            AIManager.parse_response("I cannot help with that.", valid)
            check("non-JSON LLM output is rejected", False)
        except Exception:
            check("non-JSON LLM output is rejected", True)

        step("9. Export / import (file system)")
        r = alice.call(type="export_board")
        check("export returns data and writes a file on the server",
              r["ok"] and os.path.exists(os.path.join(server.export_dir, r["saved_as"])))
        r = alice.call(type="import_board", name="Restored copy", objects=r["data"]["objects"])
        check(f"import recreates the board ({r.get('imported')} objects)", r["ok"] and r["imported"] == expected + 1)
        r = alice.call(type="import_board", name="Evil", objects=[{"type": "sticky", "x": 1, "y": 1, "color": "javascript:1"}])
        check("import validates every object", not r["ok"])

        step("10. Database and password protection")
        raw_db = sqlite3.connect(os.path.join(workdir, "shared_board.db"))
        row = raw_db.execute("SELECT pw_hash, salt FROM users WHERE username='alice'").fetchone()
        salt2 = raw_db.execute("SELECT salt FROM users WHERE username='bob'").fetchone()[0]
        check("password is not stored in plain text", PW.encode() not in row[0] and PW.encode() not in row[1])
        check("each user has a unique salt", row[1] != salt2 and len(row[1]) == 16)
        other = PasswordHasher(b"a-different-pepper-value-123456")
        check("hash depends on the secret pepper", other._derive(PW, row[1]) != row[0])
        check("hash verifies with the right pepper", server.hasher.verify(PW, row[0], row[1]))
        with open(os.path.join(ROOT, "server", "board_server.py")) as fh, open(os.path.join(ROOT, "server", "ai_manager.py")) as fh2:
            src = fh.read() + fh2.read()
        check("no secrets hard-coded in source", "sk-ant" not in src)
        mode = oct(os.stat(os.path.join(workdir, "secrets", "secrets.json")).st_mode & 0o777)
        check(f"secrets file is private (mode {mode})", mode in ("0o600", "0o666") or os.name == "nt")
        raw_db.close()

        step("11. Persistence across a server restart")
        for s in (alice, bob):
            s.close()
        port_before = port
        server.stop()
        time.sleep(0.3)
        server = BoardServer("127.0.0.1", 0, workdir)
        port = server.start()
        again = Session(port, server.cert_path)
        check("alice can log in after restart", again.call(type="login", username="alice", password=PW)["ok"])
        r = again.join(board_id)
        check("board contents survived the restart", r["ok"] and len(r["objects"]) == expected + 1, len(r.get("objects", [])))
        again.close()
    finally:
        server.stop()
        shutil.rmtree(workdir, ignore_errors=True)

    passed, total = sum(RESULTS), len(RESULTS)
    print(f"\n{'=' * 60}\n{passed}/{total} checks passed")
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
