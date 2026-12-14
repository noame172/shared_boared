#!/usr/bin/env python3
"""One-command GUI demo: server + a pre-filled board + two client windows.

    python run_demo.py              # alice and bob, side by side
    python run_demo.py --clients 3  # add carol
    python run_demo.py --fresh      # wipe the demo database first (default keeps it)

Demo accounts (password for all: demo-pass-123): alice, bob, carol.
Try: drag a sticky note in one window and watch it move in the other; add a
note, edit text with a double-click, then press "AI analysis".
"""
import argparse
import logging
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from client.net import NetClient                 # noqa: E402
from server.board_server import BoardServer      # noqa: E402

PASSWORD = "demo-pass-123"
USERS = ["alice", "bob", "carol"]
BOARD = "Sprint Planning"

SEED = [  # (creator, object)  - laid out to fit a ~700x600 visible area
    ("alice", {"type": "text", "x": 20, "y": 16, "w": 400, "h": 44, "content": "Sprint 12 - Login & onboarding"}),
    ("alice", {"type": "rectangle", "x": 20, "y": 80, "w": 210, "h": 350, "content": "To do", "color": "#ffffff"}),
    ("alice", {"type": "rectangle", "x": 250, "y": 80, "w": 210, "h": 350, "content": "In progress", "color": "#ffffff"}),
    ("alice", {"type": "rectangle", "x": 480, "y": 80, "w": 210, "h": 350, "content": "Done", "color": "#ffffff"}),
    ("alice", {"type": "sticky", "x": 40, "y": 125, "content": "Fix login bug on mobile", "color": "#ffc8dd"}),
    ("bob", {"type": "sticky", "x": 40, "y": 270, "content": "Write login tests", "color": "#bde0fe"}),
    ("bob", {"type": "sticky", "x": 270, "y": 125, "content": "Redesign login page", "color": "#bde0fe"}),
    ("alice", {"type": "sticky", "x": 270, "y": 270, "content": "Onboarding email copy", "color": "#fff3a3"}),
    ("bob", {"type": "sticky", "x": 500, "y": 125, "content": "Set up CI pipeline", "color": "#caffbf"}),
    ("alice", {"type": "sticky", "x": 500, "y": 270, "content": "Login analytics dashboard", "color": "#caffbf"}),
    ("bob", {"type": "circle", "x": 20, "y": 450, "w": 140, "h": 140, "content": "Release Friday", "color": "#ffd6a5"}),
    ("alice", {"type": "line", "x": 165, "y": 520, "w": 50, "h": 0, "color": "#222222"}),
    ("bob", {"type": "sticky", "x": 220, "y": 455, "content": "Ask design about onboarding flow", "color": "#fff3a3"}),
]


def seed(server, port):
    """Create accounts and the demo board through the real protocol (like any client)."""
    sessions = {}
    for name in USERS:
        net = NetClient("127.0.0.1", port, server.cert_path)
        net.connect()
        if not net.call({"type": "login", "username": name, "password": PASSWORD})["ok"]:
            assert net.call({"type": "register", "username": name, "password": PASSWORD})["ok"]
        sessions[name] = net
    boards = sessions["alice"].call({"type": "list_boards"})["boards"]
    if any(b["name"] == BOARD for b in boards):
        for net in sessions.values():
            net.close()
        return
    board_id = sessions["alice"].call({"type": "create_board", "name": BOARD})["board_id"]
    for name in ("alice", "bob"):
        assert sessions[name].call({"type": "join_board", "board_id": board_id})["ok"]
    for creator, obj in SEED:
        assert sessions[creator].call({"type": "add_object", "object": obj})["ok"]
    for net in sessions.values():
        net.close()


def window_geometries(count):
    try:
        import tkinter
        root = tkinter.Tk()
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.destroy()
    except Exception:                                  # noqa: BLE001
        sw, sh = 1920, 1080
    w = min(1000, sw // count - 10) if sw >= 1000 * count else min(1100, sw - 80)
    h = min(760, sh - 100)
    if sw >= 1000 * count:
        return [f"{w}x{h}+{i * (w + 10)}+20" for i in range(count)]
    return [f"{w}x{h}+{40 + i * 50}+{20 + i * 40}" for i in range(count)]     # overlap on small screens


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--clients", type=int, default=2, choices=[1, 2, 3])
    ap.add_argument("--port", type=int, default=5050)
    ap.add_argument("--fresh", action="store_true", help="delete the demo database first")
    args = ap.parse_args()

    data_dir = os.path.join(ROOT, "data")
    if args.fresh:
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(os.path.join(data_dir, "shared_board.db" + suffix))
            except OSError:
                pass
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(threadName)s] %(message)s", datefmt="%H:%M:%S")
    server = BoardServer("127.0.0.1", args.port, data_dir)
    port = server.start()
    seed(server, port)
    print(f"\nServer up on port {port}. Demo users: {', '.join(USERS)}  (password {PASSWORD})")
    geoms = window_geometries(args.clients)
    procs = []
    for name, geom in zip(USERS[:args.clients], geoms):
        procs.append(subprocess.Popen([
            sys.executable, os.path.join(ROOT, "run_client.py"), "--port", str(port), "--cert", server.cert_path,
            "--user", name, "--password", PASSWORD, "--auto-login", "--auto-board", BOARD, "--geometry", geom]))
        time.sleep(0.4)
    try:
        while any(p.poll() is None for p in procs):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
        server.stop()


if __name__ == "__main__":
    main()
