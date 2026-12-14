"""TCP/TLS server: one dedicated thread per client (ClientConnection)."""
from __future__ import annotations

import itertools
import json
import logging
import os
import queue
import re
import socket
import ssl
import threading
import time

from common.models import BoardObject, ValidationError
from common.transport import SecureSocket
from common.protocol import (FatalProtocolError, MAX_FRAME_BYTES, PREAUTH_MAX_FRAME_BYTES,
                             ProtocolError, recv_message, send_message, validate_request)
from server.ai_manager import AIManager
from server.board import Board, BoardError, BoardManager
from server.database import DatabaseError, DatabaseManager, DuplicateError
from server.security import PasswordHasher, SecretsManager, ensure_certificate
from server.user import Role, User

log = logging.getLogger("server")

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,24}$")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
DEFERRED = object()                 # handler will reply later from another thread


class RequestError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class BoardServer:
    MAX_CLIENTS = 100

    def __init__(self, host: str, port: int, data_dir: str, cert_names=()):
        self.host, self.port = host, port
        os.makedirs(data_dir, exist_ok=True)
        self.export_dir = os.path.join(data_dir, "exports")
        os.makedirs(self.export_dir, exist_ok=True)
        self.secrets = SecretsManager(os.path.join(data_dir, "secrets", "secrets.json"))
        self.hasher = PasswordHasher(self.secrets.pepper)
        self.db = DatabaseManager(os.path.join(data_dir, "shared_board.db"))
        self.boards = BoardManager(self.db)
        self.ai = AIManager(self.secrets, os.environ.get("SHARED_BOARD_AI_MODEL"))
        self.ai_slots = threading.BoundedSemaphore(3)       # max concurrent LLM calls
        cert = os.path.join(data_dir, "certs", "server_cert.pem")
        key = os.path.join(data_dir, "certs", "server_key.pem")
        ensure_certificate(cert, key, cert_names)
        self.cert_path = cert
        self._tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._tls.minimum_version = ssl.TLSVersion.TLSv1_2
        self._tls.load_cert_chain(cert, key)
        self._listener: socket.socket | None = None
        self._clients: set[ClientConnection] = set()
        self._clients_lock = threading.Lock()
        self._accept_thread: threading.Thread | None = None
        self._stopping = threading.Event()

    # ---- lifecycle --------------------------------------------------------
    def start(self) -> int:
        """Start accepting in a background thread; returns the bound port."""
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener.bind((self.host, self.port))
        self._listener.listen(64)
        self.port = self._listener.getsockname()[1]
        self._accept_thread = threading.Thread(target=self._accept_loop, name="acceptor",
                                               daemon=True)
        self._accept_thread.start()
        log.info("listening on %s:%d (TLS, %s)", self.host, self.port, self.cert_path)
        return self.port

    def serve_forever(self):
        self.start()
        try:
            while not self._stopping.wait(0.5):
                pass
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

    def stop(self):
        self._stopping.set()
        if self._listener:
            try:
                self._listener.close()
            except OSError:
                pass
        with self._clients_lock:
            clients = list(self._clients)
        for conn in clients:
            conn.close()
        self.db.close()

    def _accept_loop(self):
        while not self._stopping.is_set():
            try:
                raw, addr = self._listener.accept()
            except OSError:
                break
            with self._clients_lock:
                if len(self._clients) >= self.MAX_CLIENTS:
                    raw.close()
                    continue
                conn = ClientConnection(raw, addr, self)
                self._clients.add(conn)
            conn.start()                         # <- the dedicated per-client thread

    def _forget(self, conn):
        with self._clients_lock:
            self._clients.discard(conn)

    @property
    def tls_context(self):
        return self._tls

    def client_count(self) -> int:
        with self._clients_lock:
            return len(self._clients)


class ClientConnection(threading.Thread):
    """Owns one client's socket. Its thread reads and handles requests; a small
    companion writer thread drains an outbound queue so that a slow client can
    never stall a board broadcast."""
    _ids = itertools.count(1)
    PUBLIC_TYPES = {"ping", "register", "login"}
    AI_COOLDOWN = 3.0

    def __init__(self, raw_sock, addr, server: BoardServer):
        self.conn_id = next(self._ids)
        super().__init__(name=f"client-{self.conn_id}", daemon=True)
        self._raw, self._addr, self._server = raw_sock, addr, server
        self._sock = None
        self._writer: threading.Thread | None = None
        self._out: queue.Queue = queue.Queue(maxsize=2000)
        self._closed = threading.Event()
        self._close_lock = threading.Lock()
        self.user: User | None = None
        self.board: Board | None = None
        self.role: str | None = None
        self._failed_logins = 0
        self._kick = False
        self._bad_messages = 0
        self._last_ai = 0.0
        self._handlers = {
            "ping": self._h_ping, "register": self._h_register, "login": self._h_login,
            "logout": self._h_logout, "list_boards": self._h_list_boards,
            "create_board": self._h_create_board, "delete_board": self._h_delete_board,
            "join_board": self._h_join_board, "leave_board": self._h_leave_board,
            "add_object": self._h_add_object, "update_object": self._h_update_object,
            "move_object": self._h_move_object, "delete_object": self._h_delete_object,
            "ai_analyze": self._h_ai_analyze, "export_board": self._h_export_board,
            "import_board": self._h_import_board, "set_permission": self._h_set_permission,
        }

    # ---- thread body --------------------------------------------------------
    def run(self):
        try:
            self._raw.settimeout(10)
            tls = self._server.tls_context.wrap_socket(self._raw, server_side=True)
            self._sock = SecureSocket(tls)
            self._sock.read_timeout = 60         # pre-login idle limit
            self._writer = threading.Thread(target=self._write_loop, name=f"{self.name}-writer",
                                            daemon=True)
            self._writer.start()
            self._read_loop()
        except (ssl.SSLError, OSError, ConnectionError) as exc:
            log.info("%s dropped: %s", self.name, exc)
        except Exception:
            log.exception("%s crashed", self.name)
        finally:
            self._cleanup()

    def _read_loop(self):
        while not self._closed.is_set():
            limit = MAX_FRAME_BYTES if self.user else PREAUTH_MAX_FRAME_BYTES
            try:
                msg = recv_message(self._sock, limit)
            except FatalProtocolError as exc:
                log.warning("%s fatal protocol error: %s", self.name, exc)
                return
            except ProtocolError as exc:
                self._bad_messages += 1
                self._reply(None, error=("bad_message", str(exc)))
                if self._bad_messages > 20:
                    return
                continue
            self._process(msg)

    def _write_loop(self):
        while True:
            msg = self._out.get()
            if msg is None:
                self.close()              # everything queued before it has been sent
                return
            try:
                send_message(self._sock, msg)
            except (OSError, ProtocolError):
                self.close()
                return

    # ---- sending ----------------------------------------------------------------
    def send(self, message: dict):
        """Thread-safe, non-blocking enqueue; drops clients that fall too far behind."""
        if self._closed.is_set():
            return
        try:
            self._out.put_nowait(message)
        except queue.Full:
            log.warning("%s is too slow; disconnecting", self.name)
            self.close()

    def _reply(self, rid, ok=True, error=None, **fields):
        msg = {"type": "reply", "rid": rid, "ok": ok and error is None}
        if error:
            msg["error"], msg["message"] = error
        msg.update(fields)
        self.send(msg)

    def close(self):
        """Signal shutdown. Only shutdown(), never close(): the file descriptor is released
        by run() after the writer has stopped, so no thread can ever write to a descriptor
        that was closed and re-used by another client."""
        with self._close_lock:
            if self._closed.is_set():
                return
            self._closed.set()
        try:
            self._out.put_nowait(None)
        except queue.Full:
            pass
        for s in (self._sock, self._raw):
            if s is None:
                continue
            try:
                s.shutdown() if isinstance(s, SecureSocket) else s.shutdown(socket.SHUT_RDWR)
            except OSError:                       # wakes a reader blocked in recv()
                pass

    def _release_sockets(self):
        for s in (self._sock, self._raw):
            try:
                if s is not None:
                    s.close()
            except OSError:
                pass

    def _cleanup(self):
        self.close()
        if self._writer is not None:
            self._writer.join(timeout=5)
        self._release_sockets()
        self._leave_board()
        self._server._forget(self)
        log.info("%s disconnected (%s)", self.name, self.user.username if self.user else "anonymous")

    # ---- request dispatch -------------------------------------------------------
    def _process(self, msg: dict):
        rid = msg.get("rid")
        if not (isinstance(rid, (int, str)) and not isinstance(rid, bool) and len(str(rid)) <= 64):
            rid = None
        try:
            mtype = validate_request(msg)
            if self.user is None and mtype not in self.PUBLIC_TYPES:
                raise RequestError("auth_required", "please log in first")
            result = self._handlers[mtype](msg)
            if result is not DEFERRED:
                self._reply(rid, **(result or {}))
        except ProtocolError as exc:
            self._reply(rid, error=("bad_message", str(exc)))
        except RequestError as exc:
            self._reply(rid, error=(exc.code, exc.message))
        except BoardError as exc:
            self._reply(rid, error=(exc.code, exc.message))
        except ValidationError as exc:
            self._reply(rid, error=("invalid", str(exc)))
        except DuplicateError:
            self._reply(rid, error=("conflict", "that name is already taken"))
        except DatabaseError:
            log.exception("%s database error", self.name)
            self._reply(rid, error=("server_error", "database error"))
        except Exception:
            log.exception("%s unexpected error", self.name)
            self._reply(rid, error=("server_error", "internal error"))
        if self._kick:                        # disconnect after the reply was flushed
            self._out.put_nowait(None)

    # ---- helpers ----------------------------------------------------------------
    def _need_board(self) -> Board:
        if self.board is None:
            raise RequestError("no_board", "join a board first")
        return self.board

    def _need_edit(self) -> Board:
        board = self._need_board()
        if not User.can_edit(self.role):
            raise RequestError("forbidden", "you have view-only access to this board")
        return board

    def _login_as(self, user_id: int, username: str):
        self.user = User(user_id, username)
        self._sock.read_timeout = None
        log.info("%s authenticated as %s", self.name, username)

    def _leave_board(self):
        board, self.board, self.role = self.board, None, None
        if board is None or self.user is None:
            return
        self._server.boards.leave(board, self)
        board.broadcast({"type": "users", "users": board.member_names()})

    @staticmethod
    def _clean_name(value: str, what: str, lo: int = 1, hi: int = 40) -> str:
        value = value.strip()
        if _CTRL_RE.search(value) or not lo <= len(value) <= hi:
            raise RequestError("invalid", f"{what} must be {lo}-{hi} printable characters")
        return value

    # ---- account handlers -----------------------------------------------------
    def _h_ping(self, m):
        return {"pong": True}

    def _h_register(self, m):
        if self.user:
            raise RequestError("already_logged_in", "log out first")
        username, password = m["username"], m["password"]
        if not _USERNAME_RE.match(username):
            raise RequestError("invalid", "username: 3-24 letters, digits, _ . -")
        if not 8 <= len(password) <= 128:
            raise RequestError("invalid", "password must be 8-128 characters")
        pw_hash, salt = self._server.hasher.hash(password)
        user_id = self._server.db.create_user(username, pw_hash, salt)
        self._login_as(user_id, username)
        return {"username": username}

    def _h_login(self, m):
        if self.user:
            raise RequestError("already_logged_in", "log out first")
        username, password = m["username"], m["password"]
        row = self._server.db.get_user(username) if len(username) <= 64 and len(password) <= 128 else None
        if row and self._server.hasher.verify(password, row["pw_hash"], row["salt"]):
            self._login_as(row["id"], row["username"])
            return {"username": row["username"]}
        if not row:
            self._server.hasher.burn_time(password)
        self._failed_logins += 1
        if self._failed_logins >= 5:
            self._kick = True
            raise RequestError("too_many_attempts", "too many failed logins; disconnecting")
        raise RequestError("bad_credentials", "wrong username or password")

    def _h_logout(self, m):
        self._leave_board()
        self.user = None
        self._sock.read_timeout = 60
        return {}

    # ---- board handlers -----------------------------------------------------
    def _h_list_boards(self, m):
        rows = self._server.db.list_boards_for_user(self.user.id)
        boards = [{"id": r["id"], "name": r["name"], "owner": r["owner"],
                   "is_public": bool(r["is_public"]), "role": r["role"],
                   "online": self._server.boards.online_count(r["id"])} for r in rows]
        return {"boards": boards}

    def _h_create_board(self, m):
        name = self._clean_name(m["name"], "board name")
        board_id = self._server.db.create_board(name, self.user.id, m.get("is_public", True))
        log.info("%s created board %r (#%d)", self.user.username, name, board_id)
        return {"board_id": board_id}

    def _h_delete_board(self, m):
        board_id = m["board_id"]
        if self._server.db.get_role(board_id, self.user.id) != Role.OWNER:
            raise RequestError("forbidden", "only the owner can delete a board")
        if self.board is not None and self.board.id == board_id:
            self.board, self.role = None, None
        for conn in self._server.boards.delete_board(board_id):
            if conn is not self and conn.board is not None and conn.board.id == board_id:
                conn.board, conn.role = None, None
        return {}

    def _h_join_board(self, m):
        db, board_id = self._server.db, m["board_id"]
        info = db.get_board(board_id)
        if info is None:
            raise RequestError("not_found", "no such board")
        role = db.get_role(board_id, self.user.id)
        if role is None:
            if not info["is_public"]:
                raise RequestError("forbidden", "this board is private")
            role = Role.EDITOR
            db.set_role(board_id, self.user.id, role)
        self._leave_board()
        board = self._server.boards.join(board_id, self)
        if board is None:
            raise RequestError("not_found", "no such board")
        self.board, self.role = board, role
        users = board.member_names()
        board.broadcast({"type": "users", "users": users}, exclude=self)
        log.info("%s joined %r as %s", self.user.username, board.name, role)
        return {"board": {"id": board.id, "name": board.name, "owner": info["owner"]},
                "role": role, "objects": board.snapshot(), "users": users}

    def _h_leave_board(self, m):
        self._leave_board()
        return {}

    def _h_set_permission(self, m):
        board = self._need_board()
        if self.role != Role.OWNER:
            raise RequestError("forbidden", "only the owner can change permissions")
        if m["role"] not in Role.ASSIGNABLE:
            raise RequestError("invalid", "role must be 'editor' or 'viewer'")
        target = self._server.db.get_user(m["username"])
        if target is None:
            raise RequestError("not_found", "no such user")
        if target["id"] == self.user.id:
            raise RequestError("invalid", "you cannot change your own role")
        self._server.db.set_role(board.id, target["id"], m["role"])
        for conn in board.members():
            if conn.user and conn.user.id == target["id"]:
                conn.role = m["role"]
                conn.send({"type": "role_changed", "role": m["role"], "by": self.user.username})
        return {}

    # ---- object handlers ------------------------------------------------------
    def _h_add_object(self, m):
        board = self._need_edit()
        obj = self._server.boards.add_object(board, self.user.username, m["object"], origin=self)
        return {"object": obj.to_dict()}

    def _h_update_object(self, m):
        board = self._need_edit()
        obj = self._server.boards.update_object(board, self.user.username, m["object_id"],
                                                m["changes"], origin=self)
        return {"object": obj.to_dict()}

    def _h_move_object(self, m):
        board = self._need_edit()
        obj = self._server.boards.update_object(board, self.user.username, m["object_id"],
                                                {"x": m["x"], "y": m["y"]}, origin=self)
        return {"object": obj.to_dict()}

    def _h_delete_object(self, m):
        board = self._need_edit()
        self._server.boards.delete_object(board, self.user.username, m["object_id"], origin=self)
        return {}

    # ---- AI -----------------------------------------------------------------------
    def _h_ai_analyze(self, m):
        board = self._need_board()
        now = time.monotonic()
        if now - self._last_ai < self.AI_COOLDOWN:
            raise RequestError("rate_limited", "please wait a few seconds between AI requests")
        if not self._server.ai_slots.acquire(blocking=False):
            raise RequestError("busy", "the AI service is busy, try again shortly")
        self._last_ai = now
        rid, objects, name = m.get("rid"), board.objects(), board.name

        def work():
            try:
                result = self._server.ai.analyze(name, objects)
                self._reply(rid, result=result)
            except Exception:
                log.exception("AI analysis failed")
                self._reply(rid, error=("server_error", "AI analysis failed"))
            finally:
                self._server.ai_slots.release()

        threading.Thread(target=work, name=f"{self.name}-ai", daemon=True).start()
        return DEFERRED

    # ---- files: export / import -----------------------------------------------
    def _h_export_board(self, m):
        board = self._need_board()
        data = {"format": "shared-board/1", "name": board.name,
                "exported_at": time.time(), "objects": board.snapshot()}
        safe = re.sub(r"[^A-Za-z0-9_-]+", "_", board.name)[:40] or "board"
        fname = f"{safe}_{time.strftime('%Y%m%d_%H%M%S')}.json"
        with open(os.path.join(self._server.export_dir, fname), "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        return {"data": data, "saved_as": fname}

    def _h_import_board(self, m):
        name = self._clean_name(m["name"], "board name")
        if len(m["objects"]) > Board.MAX_OBJECTS:
            raise RequestError("invalid", f"at most {Board.MAX_OBJECTS} objects")
        built = []
        for raw in m["objects"]:
            if not isinstance(raw, dict):
                raise RequestError("invalid", "every object must be a JSON object")
            clean = {k: v for k, v in raw.items() if k in ("type", "x", "y", "w", "h", "content", "color")}
            built.append(BoardObject.create(clean, self.user.username).to_dict())
        board_id = self._server.db.create_board(name, self.user.id, True)
        self._server.db.insert_objects(board_id, built)
        return {"board_id": board_id, "imported": len(built)}
