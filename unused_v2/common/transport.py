"""Thread-safe wrapper around an established TLS socket.

An OpenSSL connection object must not be read and written by two threads at
the same time, but both our server (reader thread + writer thread) and our
client (GUI/main thread + reader thread) do exactly that. SecureSocket keeps
the socket non-blocking, performs every TLS operation under one lock and
waits for readiness with select() *outside* the lock, so a thread waiting for
data never blocks a thread that wants to send.
"""
from __future__ import annotations

import select
import socket
import ssl
import threading
import time

WRITE_TIMEOUT = 30.0


class SecureSocket:
    def __init__(self, tls_sock: ssl.SSLSocket):
        tls_sock.setblocking(False)
        self._s = tls_sock
        self._lock = threading.Lock()
        self.read_timeout: float | None = None       # idle limit for recv(); None = wait forever

    def version(self) -> str | None:
        return self._s.version()

    def _wait(self, want_write: bool, timeout: float | None) -> None:
        try:
            r, w, _ = select.select([] if want_write else [self._s], [self._s] if want_write else [], [],
                                    timeout)
        except (OSError, ValueError) as exc:               # socket closed under us
            raise ConnectionError("connection closed") from exc
        if not r and not w:
            raise socket.timeout("timed out")

    def recv(self, n: int) -> bytes:
        deadline = None if self.read_timeout is None else time.monotonic() + self.read_timeout
        while True:
            with self._lock:
                try:
                    return self._s.recv(n)
                except ssl.SSLWantReadError:
                    want_write = False
                except ssl.SSLWantWriteError:
                    want_write = True
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            self._wait(want_write, remaining)

    def sendall(self, data: bytes) -> None:
        view, sent = memoryview(data), 0
        deadline = time.monotonic() + WRITE_TIMEOUT
        while sent < len(view):
            with self._lock:
                try:
                    sent += self._s.send(view[sent:])
                    continue
                except ssl.SSLWantWriteError:
                    want_write = True
                except ssl.SSLWantReadError:
                    want_write = False
            self._wait(want_write, max(0.0, deadline - time.monotonic()))

    def shutdown(self) -> None:
        """Wake every thread blocked on this socket (socket-level only; no TLS call)."""
        try:
            socket.socket.shutdown(self._s, socket.SHUT_RDWR)
        except OSError:
            pass

    def close(self) -> None:
        try:
            self._s.close()
        except OSError:
            pass
