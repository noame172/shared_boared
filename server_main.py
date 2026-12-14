"""Start the server:  python3 server_main.py [--host H] [--port P]"""
import argparse
import logging

import setup_env
from config import CERTIFICATE_FOLDER, DATABASE_FILE, DEFAULT_HOST, DEFAULT_PORT, EXPORT_FOLDER
from security import SecretsManager
from server.database import DatabaseManager
from server.server import BoardServer


def main() -> None:
    parser = argparse.ArgumentParser()  # reads the options typed after the file name
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    options = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(threadName)s] %(message)s")
    setup_env.ensure_secrets()
    setup_env.ensure_certificate()

    server = BoardServer(options.host, options.port, DatabaseManager(DATABASE_FILE), SecretsManager(),
                         CERTIFICATE_FOLDER / "server.crt", CERTIFICATE_FOLDER / "server.key", EXPORT_FOLDER)
    print(f"AI provider: {server.ai.provider_name}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:  # Ctrl+C
        server.shutdown()


if __name__ == "__main__":
    main()
