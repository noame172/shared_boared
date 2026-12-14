"""One command to see the app working:  python3 launch_demo.py

It starts a server with a temporary database, fills one board with examples, and opens
two app windows (users "alice" and "bob") side by side.
"""
import logging
import subprocess
import sys
import tempfile
from pathlib import Path

import setup_env
from client.net import NetworkClient
from config import CERTIFICATE_FOLDER
from security import SecretsManager
from server.database import DatabaseManager
from server.server import BoardServer

BOARD_NAME = "Team Brainstorm"
DEMO_PASSWORD = "demo-pass-123"  # only for the throw-away demo accounts

# The example objects placed on the board: (kind, values).
EXAMPLE_OBJECTS = [
    ("text", dict(x=40, y=24, w=420, h=40, content="Q4 Product Launch - Brainstorm", color="#263238")),
    ("sticky", dict(x=40, y=90, content="Redesign the onboarding flow", color="#fff176")),
    ("sticky", dict(x=250, y=90, content="Onboarding emails need a rewrite", color="#fff176")),
    ("sticky", dict(x=40, y=250, content="Fix login bug on mobile", color="#ffab91")),
    ("sticky", dict(x=250, y=250, content="Write regression tests for login", color="#ffab91")),
    ("rect", dict(x=480, y=90, w=200, h=110, content="Launch date: Dec 1", color="#a5d6a7")),
    ("circle", dict(x=500, y=250, w=150, h=110, content="Budget?", color="#90caf9")),
    ("line", dict(x=330, y=155, w=150, h=0, color="#37474f")),
]


def create_example_board(port: int) -> str:
    """Create the board through the network, like a real user would. Returns its invite code."""
    seeder = NetworkClient(str(CERTIFICATE_FOLDER / "server.crt"))
    seeder.connect("127.0.0.1", port)
    seeder.request_sync("register", username="facilitator", password=DEMO_PASSWORD)
    seeder.request_sync("login", username="facilitator", password=DEMO_PASSWORD)
    created = seeder.request_sync("create_board", name=BOARD_NAME)
    seeder.request_sync("join_board", board_id=created["board_id"])
    for kind, fields in EXAMPLE_OBJECTS:
        seeder.request_sync("obj_add", kind=kind, fields=fields)
    seeder.close()
    return created["invite_code"]


def open_window(port: int, invite_code: str, username: str, geometry: str) -> subprocess.Popen:
    """Start the app as a separate program that signs in and opens the board by itself."""
    command = [sys.executable, "client_main.py", "--port", str(port), "--password", DEMO_PASSWORD,
               "--board", BOARD_NAME, "--invite", invite_code,
               "--user", username, "--geometry", geometry]
    return subprocess.Popen(command)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(threadName)s] %(message)s")
    setup_env.ensure_secrets()
    setup_env.ensure_certificate()

    temporary_folder = Path(tempfile.mkdtemp(prefix="board_gui_demo_"))
    server = BoardServer("127.0.0.1", 0,  # port 0 means "pick any free port"
                         DatabaseManager(temporary_folder / "demo.db"), SecretsManager(),
                         CERTIFICATE_FOLDER / "server.crt", CERTIFICATE_FOLDER / "server.key",
                         temporary_folder / "exports")
    server.start_background()
    port = server.address[1]

    invite_code = create_example_board(port)
    print(f"Server on port {port}; AI provider: {server.ai.provider_name}; invite code {invite_code}")

    windows = [
        open_window(port, invite_code, "alice", "1000x720+0+0"),
        open_window(port, invite_code, "bob", "1000x720+1010+0"),
    ]
    try:
        for window in windows:
            window.wait()  # keep the server running until both windows are closed
    except KeyboardInterrupt:
        pass
    finally:
        for window in windows:
            window.terminate()
        server.shutdown()


if __name__ == "__main__":
    main()
