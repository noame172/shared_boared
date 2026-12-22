"""Settings shared by the server and the client.

Nothing in this file is secret. Passwords and keys are kept in `secrets.env`,
which is read by `security.py` and is never committed to git.
"""
import os
from pathlib import Path

# The folder this file is in, i.e. the root of the project.
# All other paths are built from it, so the app works no matter where you start it from.
PROJECT_FOLDER = Path(__file__).resolve().parent

# Where the server listens and where the client connects.
# 127.0.0.1 means "this same computer". Set the environment variables to change them.
DEFAULT_HOST = os.environ.get("BOARD_HOST", "127.0.0.1")
DEFAULT_PORT = int(os.environ.get("BOARD_PORT", "5050"))

CERTIFICATE_FOLDER = PROJECT_FOLDER / "certs"  # the files that let us encrypt the connection
DATABASE_FILE = PROJECT_FOLDER / "data" / "board.db"  # users, boards and everything drawn on them
EXPORT_FOLDER = PROJECT_FOLDER / "exports"  # server-side backups made by "Export board"
SECRETS_FILE = PROJECT_FOLDER / "secrets.env"  # holds the password "pepper"; never committed to git
