"""The "language" the client and server speak over the network.

TCP only gives us a stream of bytes: it does not say where one message ends and the
next begins. So every message is sent as:

    [ 4 bytes: length of the text ][ the text: a JSON object, encoded as UTF-8 ]

There are three kinds of message:

    Request  (client -> server)  {"type": "login", "req": 7, ...more fields}
    Response (server -> client)  {"type": "response", "req": 7, "ok": true, ...data}
                             or  {"type": "response", "req": 7, "ok": false, "error": "...", "code": "..."}
    Push     (server -> client)  {"type": "push", "event": "obj_added", ...data}

`req` is a number the client picks, so that it can tell which request a response
answers. A push is something nobody asked for, e.g. "a teammate added a note".
"""
import json
import socket
import struct

# The two directions have different size limits, so both functions below take `max_bytes`.
# Client -> server is kept small, so a bad client cannot fill up the server's memory.
MAX_TO_SERVER_BYTES = 256 * 1024
# Server -> client has no real limit: opening a board sends ALL its objects in one message,
# and a board may hold any number of them. (This is the biggest length 4 bytes can hold.)
MAX_TO_CLIENT_BYTES = 2**32 - 1

# How the length is written: ">I" means one 4-byte whole number, biggest byte first.
LENGTH_FORMAT = ">I"
LENGTH_BYTES = 4  # every message starts with its length, written in this many bytes


class ProtocolError(Exception):
    """We received (or were asked to send) something that breaks the rules above."""


class ConnectionClosed(Exception):
    """The other side closed the connection."""


def send_message(sock: socket.socket, message: dict, max_bytes: int) -> None:
    # separators=(",", ":") leaves out the spaces, which makes the message smaller.
    body = json.dumps(message, separators=(",", ":")).encode("utf-8")
    if len(body) > max_bytes:
        raise ProtocolError("message too large")
    length = struct.pack(LENGTH_FORMAT, len(body))
    sock.sendall(length + body)


def receive_message(sock: socket.socket, max_bytes: int) -> dict:
    """Wait for the next whole message and return it."""
    (length,) = struct.unpack(LENGTH_FORMAT, _receive_exactly(sock, LENGTH_BYTES))
    # Check the length BEFORE reading that many bytes.
    if length == 0 or length > max_bytes:
        raise ProtocolError(f"invalid message length {length}")

    body = _receive_exactly(sock, length)
    try:
        message = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ProtocolError("invalid JSON") from error

    if not isinstance(message, dict) or not isinstance(message.get("type"), str):
        raise ProtocolError("message must be an object with a string 'type'")
    return message


def _receive_exactly(sock: socket.socket, byte_count: int) -> bytes:
    """Read exactly `byte_count` bytes. One `recv` call may return only part of them."""
    received = bytearray()
    while len(received) < byte_count:
        chunk = sock.recv(byte_count - len(received))
        if not chunk:  # an empty result means the connection was closed
            raise ConnectionClosed()
        received.extend(chunk)
    return bytes(received)
