"""People: friends, and inviting people to a board.

Friends work like this:
    1. Ann sends Bob a request          (a "pending" friendship, Ann -> Bob)
    2. Bob accepts or declines it       (accepted = friends in BOTH directions)
If Bob had already sent Ann a request, Ann's request simply accepts his.

Invitations work like this:
    1. The board owner invites someone  (an invitation is saved)
    2. The person accepts               (they become an editor, no invite code needed)
       or declines                      (the invitation is removed)
"""
from __future__ import annotations

from common.models import ValidationError
from server.board import NotFound, PermissionDenied, User
from server.database import DatabaseManager

MAX_PEOPLE_SHOWN = 100  # the invite dialog never lists more people than this
MAX_SEARCH_LENGTH = 32  # characters of the name typed in the invite dialog search box


class SocialManager:
    """The rules for friends and invitations: who may ask whom, who sees whom as online, and what
    an invitation allows. The saving itself is done by the database.
    """

    def __init__(self, database: DatabaseManager, online_usernames):
        """`online_usernames` is a function that returns the (lowercase) names of everyone
        connected to the server right now. The server provides it."""
        self._database = database
        self._online_usernames = online_usernames

    def _is_online(self, username: str) -> bool:
        return username.lower() in self._online_usernames()

    def _find_user(self, username) -> dict:
        """The user with this name (capitals do not matter), or an error."""
        if not isinstance(username, str) or not username.strip():
            raise ValidationError("enter a username")
        row = self._database.get_user_by_name(username.strip())
        if row is None:
            raise NotFound("there is no user with that name")
        return dict(row)

    # ---- friends -----------------------------------------------------------------------------
    def friend_overview(self, user: User) -> dict:
        """Everything the friends panel shows: friends, requests to answer, requests sent."""
        friends, incoming, outgoing = [], [], []
        for row in self._database.list_friendships(user.id):
            i_am_the_requester = row["requester_id"] == user.id
            other_name = row["addressee"] if i_am_the_requester else row["requester"]
            other_last_seen = row["addressee_last_seen"] if i_am_the_requester else row["requester_last_seen"]
            if row["status"] == "accepted":
                friends.append(self._describe_person(other_name, other_last_seen))
            elif i_am_the_requester:
                outgoing.append(other_name)
            else:
                incoming.append(other_name)
        return {"friends": self._online_first(friends), "incoming": sorted(incoming), "outgoing": sorted(outgoing)}

    def send_friend_request(self, user: User, username) -> dict:
        """Returns {"username": the other user's name, "became_friends": True/False}."""
        other = self._find_user(username)
        if other["id"] == user.id:
            raise ValidationError("you cannot add yourself")
        existing = self._database.get_friendship(user.id, other["id"])
        if existing is None:
            self._database.create_friend_request(user.id, other["id"])
            return {"username": other["username"], "became_friends": False}
        if existing["status"] == "accepted":
            raise ValidationError(f"you and {other['username']} are already friends")
        if existing["requester_id"] == user.id:
            raise ValidationError(f"you already sent {other['username']} a request")
        # They asked us first, so our request is the same as saying yes to theirs.
        self._database.accept_friend_request(other["id"], user.id)
        return {"username": other["username"], "became_friends": True}

    def answer_friend_request(self, user: User, username, accept: bool) -> str:
        """Accept or decline a request somebody sent to `user`. Returns that person's name."""
        other = self._find_user(username)
        row = self._database.get_friendship(user.id, other["id"])
        got_a_request = row is not None and row["status"] == "pending" and row["addressee_id"] == user.id
        if not got_a_request:
            raise NotFound(f"{other['username']} has not sent you a request")
        if accept:
            self._database.accept_friend_request(other["id"], user.id)
        else:
            self._database.delete_friendship(user.id, other["id"])
        return other["username"]

    def remove_friend(self, user: User, username) -> str:
        """Ends a friendship, or cancels a request you sent. Returns the other person's name."""
        other = self._find_user(username)
        if self._database.get_friendship(user.id, other["id"]) is None:
            raise NotFound(f"you and {other['username']} are not friends")
        self._database.delete_friendship(user.id, other["id"])
        return other["username"]

    def friend_names(self, user: User) -> list[str]:
        """The names of this user's friends (used to tell them when this user comes online)."""
        return [person["username"] for person in self.friend_overview(user)["friends"]]

    # ---- the list in the invite dialog --------------------------------------------------------
    def people_for_board(self, user: User, board_id: int, search_text) -> list[dict]:
        """Everyone the owner could invite, in the order the dialog shows them:
        friends who are online, friends who are offline, then everyone else the same way."""
        self._require_owner(user, board_id)
        if search_text is None:
            search_text = ""
        if not isinstance(search_text, str) or len(search_text) > MAX_SEARCH_LENGTH:
            raise ValidationError("invalid search text")

        overview = self.friend_overview(user)
        friend_names = {person["username"].lower() for person in overview["friends"]}
        asked_by_me = {name.lower() for name in overview["outgoing"]}
        members = self._database.member_user_ids(board_id)
        invited = self._database.invited_user_ids(board_id)

        people = []
        for row in self._database.find_users(search_text.strip(), user.id, MAX_PEOPLE_SHOWN):
            person = self._describe_person(row["username"], row["last_seen"])
            lowercase_name = row["username"].lower()
            person["is_friend"] = lowercase_name in friend_names
            person["friend_request_sent"] = lowercase_name in asked_by_me
            person["is_member"] = row["id"] in members
            person["is_invited"] = row["id"] in invited
            people.append(person)
        return sorted(people, key=self._invite_list_order)

    @staticmethod
    def _invite_list_order(person: dict) -> tuple:
        """Sort key. False sorts before True, so `not x` puts the people with x first."""
        return (not person["is_friend"], not person["online"], person["username"].lower())

    # ---- invitations -------------------------------------------------------------------------
    def invite(self, user: User, board_id: int, username) -> dict:
        """The owner invites someone. Returns the invited person's "id" and "username", and the "board_name"."""
        self._require_owner(user, board_id)
        other = self._find_user(username)
        if other["id"] in self._database.member_user_ids(board_id):
            raise ValidationError(f"{other['username']} is already on this board")
        self._database.create_invitation(board_id, user.id, other["id"])
        board = self._database.get_board(board_id)
        return {"id": other["id"], "username": other["username"], "board_name": board["name"]}

    def invitations_for(self, user: User) -> list[dict]:
        return [dict(row) for row in self._database.list_invitations(user.id)]

    def accept_invitation(self, user: User, board_id) -> None:
        """Joining through an invitation makes the user an editor without needing the invite code."""
        if not self._database.delete_invitation(self._require_integer(board_id), user.id):
            raise NotFound("that invitation no longer exists")
        self._database.set_role(user.id, board_id, "editor")

    def decline_invitation(self, user: User, board_id) -> None:
        self._database.delete_invitation(self._require_integer(board_id), user.id)

    # ---- helpers ---------------------------------------------------------------------------------
    def _require_owner(self, user: User, board_id) -> None:
        self._require_integer(board_id)
        if self._database.get_board(board_id) is None:
            raise NotFound("no such board")
        if self._database.get_role(user.id, board_id) != "owner":
            raise PermissionDenied("only the board owner can invite people")

    @staticmethod
    def _require_integer(value) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValidationError("board_id must be an integer")
        return value

    def _describe_person(self, username: str, last_seen) -> dict:
        """What the screens need to know about someone: name, whether they are here, last visit."""
        return {"username": username, "online": self._is_online(username), "last_seen": last_seen}

    @staticmethod
    def _online_first(people: list[dict]) -> list[dict]:
        return sorted(people, key=lambda person: (not person["online"], person["username"].lower()))
