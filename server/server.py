"""The network server.

`BoardServer` waits for new connections. Each client that connects gets its own
`ClientConnection`, which runs in its own thread, so many people can work at once.

To follow one request from start to finish, read `ClientConnection.run`, then
`_answer`, then the `_handle_...` method for that request type.
"""
from __future__ import annotations

import json
import logging
import socket
import ssl
import threading
import time
from pathlib import Path

from common.models import ValidationError
from common.protocol import (MAX_TO_CLIENT_BYTES, MAX_TO_SERVER_BYTES, ConnectionClosed, ProtocolError,
                             receive_message, send_message)
from security import LoginThrottle, PasswordHasher, SecretsManager, validate_credentials
from server.ai import AIManager, AIResponseError
from server.board import BoardManager, InviteRequired, LimitExceeded, NotFound, PermissionDenied, User
from server.database import DatabaseManager, DuplicateError
from server.folders import FolderManager
from server.social import SocialManager

log = logging.getLogger("board.server")

HANDSHAKE_TIMEOUT_SECONDS = 10  # time allowed to set up encryption
IDLE_TIMEOUT_SECONDS = 1800  # a client that sends nothing for 30 minutes is disconnected


class AuthError(Exception):
    """Wrong username or password, or too many attempts."""


# Errors we expect, and the short "code" the client receives for each one.
# The client checks these codes, so do not change them without changing the client too.
ERROR_CODES = {
    ValidationError: "invalid",
    PermissionDenied: "forbidden",
    NotFound: "not_found",
    LimitExceeded: "limitexceeded",
    DuplicateError: "duplicateerror",
    AuthError: "autherror",
    AIResponseError: "airesponseerror",
    InviteRequired: "inviterequired",
}

REQUESTS_ALLOWED_WITHOUT_LOGIN = ("register", "login")  # every other request needs a logged-in user


class ClientConnection(threading.Thread):
    """Talks to ONE client, in its own thread."""

    def __init__(self, server: "BoardServer", sock: socket.socket, address):
        # daemon=True: this thread will not stop the program from exiting.
        super().__init__(name=f"client-{address[0]}:{address[1]}", daemon=True)
        self._server = server
        self._socket = sock
        # Our own thread sends replies while other threads send updates to this client.
        # The lock stops two messages from getting mixed together on the wire.
        self._send_lock = threading.Lock()
        self.user: User | None = None  # None until the client logs in
        self.board_id: int | None = None  # the board the client is looking at
        # request type -> the method that handles it
        self._handlers = {
            "register": self._handle_register,
            "login": self._handle_login,
            "list_boards": self._handle_list_boards,
            "create_board": self._handle_create_board,
            "join_board": self._handle_join_board,
            "leave_board": self._handle_leave_board,
            "reset_invite": self._handle_reset_invite,
            "obj_add": self._handle_add_object,
            "obj_update": self._handle_update_object,
            "obj_delete": self._handle_delete_object,
            "upload_image": self._handle_upload_image,
            "get_image": self._handle_get_image,
            "ai_analyze": self._handle_ai_analyze,
            "export_board": self._handle_export,
            "import_board": self._handle_import,
            "list_folders": self._handle_list_folders,
            "create_folder": self._handle_create_folder,
            "rename_folder": self._handle_rename_folder,
            "delete_folder": self._handle_delete_folder,
            "move_board": self._handle_move_board,
            "list_friends": self._handle_list_friends,
            "add_friend": self._handle_add_friend,
            "answer_friend": self._handle_answer_friend,
            "remove_friend": self._handle_remove_friend,
            "list_people": self._handle_list_people,
            "invite_user": self._handle_invite_user,
            "list_invitations": self._handle_list_invitations,
            "accept_invitation": self._handle_accept_invitation,
            "decline_invitation": self._handle_decline_invitation,
        }

    # ---- the life of a connection --------------------------------------------------------
    def send(self, message: dict) -> bool:
        """Returns False if the message could not be sent (the client has probably left)."""
        try:
            with self._send_lock:
                send_message(self._socket, message, MAX_TO_CLIENT_BYTES)
            return True
        except (OSError, ProtocolError):
            return False

    def run(self) -> None:
        """Called automatically when the thread starts."""
        try:
            self._start_encryption()
            while True:  # one request after another, until the client disconnects
                self._answer(receive_message(self._socket, MAX_TO_SERVER_BYTES))
        except (ConnectionClosed, ConnectionResetError, socket.timeout):
            pass  # normal ways for a connection to end
        except ssl.SSLError as error:
            log.warning("%s TLS failure: %s", self.name, error)
        except ProtocolError as error:
            log.warning("%s protocol violation: %s", self.name, error)
            self.send({"type": "response", "req": 0, "ok": False, "code": "protocol", "error": str(error)})
        except OSError:
            pass
        finally:
            self._clean_up()

    def _start_encryption(self) -> None:
        self._socket.settimeout(HANDSHAKE_TIMEOUT_SECONDS)
        # From here on, everything sent through this socket is encrypted.
        self._socket = self._server.tls_context.wrap_socket(self._socket, server_side=True)
        self._socket.settimeout(IDLE_TIMEOUT_SECONDS)
        log.info("%s connected (%s)", self.name, self._socket.version())

    def _clean_up(self) -> None:
        """Called when the connection ends, for any reason: forget it and tell the people who care."""
        board_id = self.board_id
        self._server.remove(self)
        if self.user:
            self._server.database.touch_last_seen(self.user.id)  # shown to friends as "last seen"
            self._server.tell_friends_something_changed(self.user)
        try:
            self._socket.close()
        except OSError:
            pass
        if board_id is not None and self.user:
            self._server.broadcast_presence(board_id)  # tell the others this user has gone
        log.info("%s disconnected", self.name)

    def _answer(self, message: dict) -> None:
        """Run the right handler for a request and send back the response."""
        request_number = message.get("req", 0)
        if isinstance(request_number, bool) or not isinstance(request_number, int):
            request_number = 0

        def respond(ok: bool, data: dict) -> None:
            self.send({"type": "response", "req": request_number, "ok": ok, **data})

        request_type = message["type"]
        handler = self._handlers.get(request_type)
        if handler is None:
            return respond(False, {"code": "unknown_type", "error": "unknown request type"})
        if self.user is None and request_type not in REQUESTS_ALLOWED_WITHOUT_LOGIN:
            return respond(False, {"code": "auth", "error": "please log in first"})

        try:
            result = handler(message) or {}  # a handler may return nothing
        except tuple(ERROR_CODES) as error:  # an expected problem: explain it to the client
            return respond(False, {"code": ERROR_CODES[type(error)], "error": str(error)})
        except Exception:
            # A bug. Log the details here, but never send them to the client.
            log.exception("%s handler crashed", self.name)
            return respond(False, {"code": "server_error", "error": "internal server error"})
        respond(True, result)

    # ---- helpers ------------------------------------------------------------------------
    @staticmethod
    def _require_integer(message: dict, field: str) -> int:
        value = message.get(field)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValidationError(f"{field} must be an integer")
        return value

    def _require_board(self) -> int:
        """The id of the board this client has joined."""
        if self.board_id is None:
            raise ValidationError("join a board first")
        return self.board_id

    def _tell_others(self, board_id: int, event: str, **data) -> None:
        """Send a push to everyone else on the board."""
        message = {"type": "push", "event": event, **data}
        self._server.broadcast(board_id, message, skip=self)

    # ---- accounts -------------------------------------------------------------------------
    def _handle_register(self, message):
        try:
            validate_credentials(message.get("username"), message.get("password"))
        except ValueError as error:
            raise ValidationError(str(error)) from None
        salt, password_hash = self._server.hasher.hash(message["password"])
        self._server.database.create_user(message["username"], salt, password_hash)
        return {"message": "registered"}

    def _handle_login(self, message):
        """Check the password and, if it is right, remember who this connection belongs to.

        Wrong guesses are counted per username, so that nobody can try thousands of passwords.
        """
        username = message.get("username")
        password = message.get("password")
        try:
            validate_credentials(username, password)
        except ValueError:
            raise AuthError("invalid username or password") from None

        throttle_key = username.lower()
        if self._server.login_throttle.blocked(throttle_key):
            raise AuthError("too many failed attempts, try again in 30 seconds")

        row = self._server.database.get_user_by_name(username)
        # If the user does not exist we still check a fake hash. Otherwise the faster
        # answer would tell an attacker which usernames exist.
        if row:
            salt, stored_hash = row["salt"], row["pw_hash"]
        else:
            salt, stored_hash = bytes(16), bytes(32)
        password_matches = self._server.hasher.verify(password, salt, stored_hash)

        if row is None or not password_matches:
            self._server.login_throttle.failed(throttle_key)
            raise AuthError("invalid username or password")  # same message for both cases

        self._server.login_throttle.succeeded(throttle_key)
        self.user = User(row["id"], row["username"])
        log.info("%s logged in as %s", self.name, self.user.username)
        self._server.tell_friends_something_changed(self.user)  # they see us come online
        return {"username": self.user.username}

    # ---- boards -----------------------------------------------------------------------------
    def _handle_list_boards(self, message):
        boards = self._server.boards.list_boards()
        folder_of_each_board = self._server.folders.folder_of_each_board(self.user)
        for board in boards:
            board["online"] = self._server.online_count(board["id"])
            board["folder_id"] = folder_of_each_board.get(board["id"])  # None = not in a folder
        return {"boards": boards}

    def _handle_create_board(self, message):
        board_id = self._server.boards.create_board(self.user, message.get("name"))
        invite_code = self._server.boards.invite_code(self.user, board_id)
        return {"board_id": board_id, "invite_code": invite_code}

    def _handle_join_board(self, message):
        """Enter a board. The reply holds everything the client needs to show it:
        the objects, the people here and (for the owner only) the invite code."""
        board_id = self._require_integer(message, "board_id")
        previous_board_id = self.board_id
        board, role = self._server.boards.join(self.user, board_id, message.get("invite_code"))
        self.board_id = board_id

        if previous_board_id is not None and previous_board_id != board_id:
            self._server.broadcast_presence(previous_board_id)
        self._server.broadcast_presence(board_id, skip=self)  # we get the list in the reply

        reply = {
            "board": {"id": board.id, "name": board.name, "owner": board.owner},
            "role": role,
            "objects": board.snapshot(),
            "users": self._server.users_on(board_id),
        }
        if role == "owner":  # only the owner may see the invite code
            reply["invite_code"] = self._server.boards.invite_code(self.user, board_id)
        return reply

    def _handle_reset_invite(self, message):
        code = self._server.boards.reset_invite_code(self.user, self._require_board())
        return {"invite_code": code}

    def _handle_leave_board(self, message):
        previous_board_id = self.board_id
        self.board_id = None
        if previous_board_id is not None:
            self._server.broadcast_presence(previous_board_id)

    # ---- folders (each user's private way of sorting the board list) -------------------------
    def _handle_list_folders(self, message):
        return {"folders": self._server.folders.list_folders(self.user)}

    def _handle_create_folder(self, message):
        folder_id = self._server.folders.create_folder(self.user, message.get("name"), message.get("color"))
        return {"folder_id": folder_id}

    def _handle_rename_folder(self, message):
        self._server.folders.rename_folder(self.user, message.get("folder_id"), message.get("name"))

    def _handle_delete_folder(self, message):
        self._server.folders.delete_folder(self.user, message.get("folder_id"))

    def _handle_move_board(self, message):
        self._server.folders.move_board(self.user, message.get("board_id"), message.get("folder_id"))

    # ---- friends ------------------------------------------------------------------------------
    def _handle_list_friends(self, message):
        return self._server.social.friend_overview(self.user)

    def _handle_add_friend(self, message):
        result = self._server.social.send_friend_request(self.user, message.get("username"))
        self._server.send_to_user(result["username"], {"type": "push", "event": "friends_changed"})
        return result

    def _handle_answer_friend(self, message):
        accept = message.get("accept") is True
        other_name = self._server.social.answer_friend_request(self.user, message.get("username"), accept)
        self._server.send_to_user(other_name, {"type": "push", "event": "friends_changed"})

    def _handle_remove_friend(self, message):
        other_name = self._server.social.remove_friend(self.user, message.get("username"))
        self._server.send_to_user(other_name, {"type": "push", "event": "friends_changed"})

    # ---- inviting people to the board we are on ---------------------------------------------------
    def _handle_list_people(self, message):
        board_id = self._require_board()
        return {"people": self._server.social.people_for_board(self.user, board_id, message.get("search"))}

    def _handle_invite_user(self, message):
        board_id = self._require_board()
        invited = self._server.social.invite(self.user, board_id, message.get("username"))
        # If they are online right now, they get a pop-up with a Join button.
        self._server.send_to_user(invited["username"], {
            "type": "push", "event": "invited", "board_id": board_id,
            "board_name": invited["board_name"], "by": self.user.username})
        return {"username": invited["username"]}

    def _handle_list_invitations(self, message):
        return {"invitations": self._server.social.invitations_for(self.user)}

    def _handle_accept_invitation(self, message):
        self._server.social.accept_invitation(self.user, message.get("board_id"))

    def _handle_decline_invitation(self, message):
        self._server.social.decline_invitation(self.user, message.get("board_id"))

    # ---- board objects: check, change, then tell everyone else -------------------------------
    def _handle_add_object(self, message):
        board_id = self._require_board()
        new_object = self._server.boards.add_object(self.user, board_id, message.get("kind"),
                                                    message.get("fields"))
        self._tell_others(board_id, "obj_added", object=new_object, by=self.user.username)
        return {"object": new_object}

    def _handle_update_object(self, message):
        board_id = self._require_board()
        changed_object = self._server.boards.update_object(self.user, board_id, message.get("id"),
                                                           message.get("fields"))
        self._tell_others(board_id, "obj_updated", object=changed_object, by=self.user.username)
        return {"object": changed_object}

    def _handle_delete_object(self, message):
        board_id = self._require_board()
        object_id = message.get("id")
        self._server.boards.delete_object(self.user, board_id, object_id)
        self._tell_others(board_id, "obj_deleted", id=object_id, by=self.user.username)

    # ---- pictures ----------------------------------------------------------------------------------
    def _handle_upload_image(self, message):
        image_id = self._server.boards.add_image(self.user, self._require_board(), message.get("data"))
        return {"image_id": image_id}

    def _handle_get_image(self, message):
        data = self._server.boards.get_image(self.user, self._require_board(), message.get("image_id"))
        return {"data": data}

    # ---- AI and files ----------------------------------------------------------------------------
    def _handle_ai_analyze(self, message):
        board = self._server.boards.get_board(self._require_board())
        # objects() returns a copy, so the board is not locked during the slow AI call.
        return {"analysis": self._server.ai.analyze(board.objects())}

    def _handle_export(self, message):
        data = self._server.boards.export_board(self._require_board())
        backup_file = self._server.save_export(data)  # the server keeps a copy too
        return {"data": data, "server_file": backup_file.name}

    def _handle_import(self, message):
        board_id = self._require_board()
        count = self._server.boards.import_objects(self.user, board_id, message.get("objects"))
        objects = self._server.boards.get_board(board_id).snapshot()
        self._tell_others(board_id, "board_state", objects=objects)
        return {"imported": count, "objects": objects}


class BoardServer:
    """Accepts connections and holds what all connections share."""

    def __init__(self, host: str, port: int, database: DatabaseManager, secrets: SecretsManager,
                 certificate_file: Path, key_file: Path, export_folder: Path):
        self.database = database
        self.hasher = PasswordHasher(secrets.require("BOARD_PEPPER"))
        self.login_throttle = LoginThrottle()
        self.boards = BoardManager(database)
        self.folders = FolderManager(database)
        self.social = SocialManager(database, self.online_usernames)
        self.ai = AIManager()
        self.export_folder = Path(export_folder)
        self.tls_context = self._make_tls_context(certificate_file, key_file)

        self._clients: set[ClientConnection] = set()
        self._clients_lock = threading.Lock()  # connections are added and removed by many threads
        self._stop_requested = threading.Event()

        # The "listener" socket only accepts new connections; it carries no messages.
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)  # IPv4, TCP
        # Allows restarting the server right away instead of waiting for the port to free up.
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener.bind((host, port))
        self._listener.listen(64)  # up to 64 connections may wait to be accepted
        self.address = self._listener.getsockname()  # the real port, also when 0 was asked for

    @staticmethod
    def _make_tls_context(certificate_file: Path, key_file: Path) -> ssl.SSLContext:
        """TLS is the encryption used by https."""
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2  # refuse old, weak versions
        # Session tickets would make the library write to the socket on its own, which can
        # collide with our reading thread. We do not need them.
        context.num_tickets = 0
        context.load_cert_chain(str(certificate_file), str(key_file))
        return context

    # ---- starting and stopping ----------------------------------------------------------
    def serve_forever(self) -> None:
        log.info("listening on %s:%s (TLS)", *self.address)
        while not self._stop_requested.is_set():
            try:
                sock, address = self._listener.accept()  # waits here for the next client
            except OSError:  # the listener was closed by shutdown()
                break
            connection = ClientConnection(self, sock, address)
            with self._clients_lock:
                self._clients.add(connection)
            connection.start()  # runs ClientConnection.run in a new thread

    def start_background(self) -> threading.Thread:
        """Run the server without blocking the caller. Used by the demos."""
        thread = threading.Thread(target=self.serve_forever, name="acceptor", daemon=True)
        thread.start()
        return thread

    def shutdown(self) -> None:
        self._stop_requested.set()
        try:
            self._listener.close()
        except OSError:
            pass

    # ---- who is connected ------------------------------------------------------------------
    def remove(self, connection: ClientConnection) -> None:
        with self._clients_lock:
            self._clients.discard(connection)

    def _connections_on(self, board_id: int) -> list[ClientConnection]:
        with self._clients_lock:
            return [client for client in self._clients if client.board_id == board_id and client.user]

    def users_on(self, board_id: int) -> list[str]:
        # A set removes duplicates: one user may have two windows open.
        return sorted({client.user.username for client in self._connections_on(board_id)})

    def online_count(self, board_id: int) -> int:
        return len(self.users_on(board_id))

    def online_usernames(self) -> set:
        """Lowercase names of everyone logged in right now, whatever board they are on."""
        with self._clients_lock:
            return {client.user.username.lower() for client in self._clients if client.user}

    def send_to_user(self, username: str, message: dict) -> None:
        """Send a message to every window this user has open (nothing happens if they are offline)."""
        with self._clients_lock:
            windows = [client for client in self._clients
                       if client.user and client.user.username.lower() == username.lower()]
        for window in windows:
            window.send(message)

    def tell_friends_something_changed(self, user: User) -> None:
        """Called when `user` comes online or goes offline, so their friends refresh their lists."""
        for friend_name in self.social.friend_names(user):
            self.send_to_user(friend_name, {"type": "push", "event": "friends_changed"})

    def broadcast(self, board_id: int, message: dict, skip: ClientConnection | None = None) -> None:
        """Send a message to everyone on a board, except `skip`."""
        for client in self._connections_on(board_id):
            if client is not skip:
                client.send(message)

    def broadcast_presence(self, board_id: int, skip: ClientConnection | None = None) -> None:
        """Tell everyone on a board who is there now."""
        message = {"type": "push", "event": "presence", "users": self.users_on(board_id)}
        self.broadcast(board_id, message, skip=skip)

    def save_export(self, data: dict) -> Path:
        self.export_folder.mkdir(parents=True, exist_ok=True)
        # The board name was typed by a user, so keep only letters and digits. Otherwise
        # a name like "../../x" could write a file outside the export folder.
        safe_name = "".join(char if char.isalnum() else "_" for char in data["board"])[:40]
        path = self.export_folder / f"{safe_name}_{time.strftime('%Y%m%d_%H%M%S')}.json"
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return path
