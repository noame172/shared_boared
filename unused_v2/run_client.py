#!/usr/bin/env python3
"""Start a Shared Board GUI client.

    python run_client.py
    python run_client.py --cert path/to/server_cert.pem --host 192.168.1.20
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5050)
    ap.add_argument("--cert", default=os.path.join(ROOT, "data", "certs", "server_cert.pem"),
                    help="the server's certificate (clients only trust this one)")
    ap.add_argument("--user")
    ap.add_argument("--password")
    ap.add_argument("--auto-login", action="store_true", help="log in immediately (demo)")
    ap.add_argument("--auto-board", help="join this board right after login (demo)")
    ap.add_argument("--geometry", help="window geometry, e.g. 1000x700+0+0")
    return ap.parse_args(argv)


def main(argv=None):
    opts = parse_args(argv)
    try:
        from client.gui import App
    except ImportError as exc:
        sys.exit(f"Tkinter is required for the GUI ({exc}). On Debian/Ubuntu: sudo apt install python3-tk")
    App(opts).mainloop()


if __name__ == "__main__":
    main()
