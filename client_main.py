"""Start the graphical app:  python3 client_main.py [--host H] [--port P]

The other options (--user, --password, --board, --invite) sign in and open a board
automatically. `launch_demo.py` uses them.
"""
import argparse

from client.gui import App
from config import CERTIFICATE_FOLDER, DEFAULT_HOST, DEFAULT_PORT


def main() -> None:
    parser = argparse.ArgumentParser()  # reads the options typed after the file name
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--cafile", default=str(CERTIFICATE_FOLDER / "server.crt"),
                        help="server certificate to trust")
    parser.add_argument("--user", help="pre-fill and auto-login (registers the account if needed)")
    parser.add_argument("--password")
    parser.add_argument("--board", help="join this board right after login")
    parser.add_argument("--invite", help="invite code for --board (first visit only)")
    parser.add_argument("--geometry", help="window size and position, e.g. 1000x700+0+0")
    options = parser.parse_args()

    auto_login = {"user": options.user, "password": options.password,
                  "board": options.board, "invite": options.invite}
    title_suffix = f" - {options.user}" if options.user else ""
    app = App(options.host, options.port, options.cafile, auto_login, title_suffix)
    if options.geometry:
        app.geometry(options.geometry)
    app.mainloop()  # shows the window and waits until it is closed


if __name__ == "__main__":
    main()
