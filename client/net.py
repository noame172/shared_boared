"""The client's side of the network connection. It knows nothing about windows or drawing,
so both the graphical app and the text demo use it.

Sending a request does not wait for the answer. Instead you pass a "callback": a function
that is called with the response when it arrives. A second thread (the "reader") waits
for incoming messages all the time.
"""
from __future__ import annotations

import socket
import ssl
import threading
from typing import Callable

from common.protocol import (MAX_TO_CLIENT_BYTES, MAX_TO_SERVER_BYTES, ConnectionClosed, ProtocolError,
                             receive_message, send_message)


class NetworkClient:
    """The client side of the connection to the server.

    `request` sends a message and calls a function with the reply later. Replies and pushed
    updates arrive on a background thread and are handed to the window thread (see App.inbox).
    """

    def __init__(self, certificate_file: str, dispatch: Callable[[Callable], None] | None = None):
        """`certificate_file` is the server's certificate: we trust that server and no other.

        `dispatch` decides on which thread callbacks run. By default they run on the
        reader thread. The graphical app passes a queue instead, because only its main
        thread may touch the window.
        """
        self._tls_context = ssl.create_default_context(cafile=certificate_file)
        self._socket: ssl.SSLSocket | None = None
        self._reader_thread: threading.Thread | None = None
        self._send_lock = threading.Lock()  # stops two messages from getting mixed together

        # Requests still waiting for an answer: request number -> callback.
        self._waiting_callbacks: dict[int, Callable] = {}
        self._next_request_number = 1
        self._requests_lock = threading.Lock()  # protects the two values above

        self._dispatch = dispatch or (lambda function: function())  # default: just call it now
        # The app replaces these two with its own functions.
        self.on_push: Callable[[dict], None] = lambda message: None
        self.on_disconnect: Callable[[], None] = lambda: None
        self.tls_version = ""

    def connect(self, host: str, port: int, timeout: float = 5.0) -> None:
        plain_socket = socket.create_connection((host, port), timeout=timeout)
        self._socket = self._tls_context.wrap_socket(plain_socket, server_hostname=host)  # encrypted from here
        self._socket.settimeout(None)  # from now on, wait as long as needed for messages
        self.tls_version = self._socket.version() or ""
        self._reader_thread = threading.Thread(target=self._read_messages, args=(self._socket,),
                                               name="net-reader", daemon=True)
        self._reader_thread.start()

    @property
    def connected(self) -> bool:
        return self._socket is not None

    def request(self, request_type: str, callback: Callable[[dict], None] | None = None, **fields) -> None:
        """Send a request and return immediately. Example: request("login", done, username="dan", ...)"""
        with self._requests_lock:
            number = self._next_request_number
            self._next_request_number += 1
            if callback:
                self._waiting_callbacks[number] = callback
        try:
            with self._send_lock:
                send_message(self._socket, {"type": request_type, "req": number, **fields}, MAX_TO_SERVER_BYTES)
        except (OSError, ProtocolError, AttributeError):  # AttributeError: there is no socket
            with self._requests_lock:
                self._waiting_callbacks.pop(number, None)
            if callback:  # answer with an error, so the caller is not left waiting
                failure = {"ok": False, "code": "network", "error": "not connected"}
                self._dispatch(lambda: callback(failure))

    def request_sync(self, request_type: str, timeout: float = 15.0, **fields) -> dict:
        """Send a request and wait for the answer. Used by the demos, not by the window."""
        answered = threading.Event()
        response: dict = {}

        def remember_response(message: dict) -> None:
            response.update(message)
            answered.set()

        self.request(request_type, remember_response, **fields)
        if not answered.wait(timeout):
            raise TimeoutError(f"no reply to {request_type}")
        return response

    def close(self) -> None:
        sock = self._socket
        self._socket = None  # tells the reader thread that this close was on purpose
        if not sock:
            return
        try:
            sock.shutdown(socket.SHUT_RDWR)  # wakes up the reader thread, which is waiting for data
        except OSError:
            pass
        reader = self._reader_thread
        if reader is not None and reader is not threading.current_thread():
            reader.join(1.0)  # wait (at most 1 second) for it to finish before closing
        try:
            sock.close()
        except OSError:
            pass

    def _read_messages(self, sock) -> None:
        """Runs on the reader thread until the connection ends."""
        try:
            while self._socket is sock:
                self._handle_message(receive_message(sock, MAX_TO_CLIENT_BYTES))
        except (ConnectionClosed, ProtocolError, OSError, AttributeError):
            pass
        finally:
            # If self._socket is still our socket, nobody called close(): the server went away.
            if self._socket is sock:
                self.close()
                self._dispatch(self.on_disconnect)

    def _handle_message(self, message: dict) -> None:
        if message["type"] != "response":
            self._dispatch(lambda: self.on_push(message))
            return
        with self._requests_lock:
            callback = self._waiting_callbacks.pop(message.get("req"), None)
        if callback:
            self._dispatch(lambda: callback(message))
