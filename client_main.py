"""Start the graphical app:  python3 client_main.py [--host H] [--port P]"""
import argparse

from client.gui import App
from config import CERTIFICATE_FOLDER, DEFAULT_HOST, DEFAULT_PORT


def main() -> None:
    parser = argparse.ArgumentParser()  # reads the options typed after the file name
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--cafile", default=str(CERTIFICATE_FOLDER / "server.crt"),
                        help="server certificate to trust")
    options = parser.parse_args()

    app = App(options.host, options.port, options.cafile)
    app.mainloop()  # shows the window and waits until it is closed


if __name__ == "__main__":
    main()
