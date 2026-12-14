#!/usr/bin/env python3
"""Start the Shared Board server.

    python run_server.py                  # 127.0.0.1:5050, data in ./data
    python run_server.py --host 0.0.0.0 --san 192.168.1.20   # reachable on the LAN
"""
import argparse
import logging
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from server.board_server import BoardServer  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5050)
    ap.add_argument("--data-dir", default=os.path.join(ROOT, "data"))
    ap.add_argument("--san", action="append", default=[],
                    help="extra DNS name / IP to put in the TLS certificate (first run only)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)-7s [%(threadName)s] %(message)s",
                        datefmt="%H:%M:%S")
    server = BoardServer(args.host, args.port, args.data_dir, cert_names=args.san)
    print(f"Clients need this certificate to verify the server: {server.cert_path}")
    server.serve_forever()


if __name__ == "__main__":
    main()
