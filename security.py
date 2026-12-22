"""Security helpers: reading secrets, storing passwords safely and slowing down guessing.

Words used here:
  hash    - a one-way fingerprint of a password. We can check a password against it,
            but we cannot turn it back into the password.
  salt    - random bytes, different for every user, mixed into the hash. Two users with
            the same password therefore get different hashes.
  pepper  - one secret value for the whole application, also mixed into the hash. It is
            NOT stored in the database, so a stolen database alone is not enough to
            guess passwords.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import threading
import time

from config import SECRETS_FILE

# 3 to 20 characters, only English letters, digits and underscore.
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{3,20}$")
PASSWORD_MIN_LENGTH = 8  # characters
PASSWORD_MAX_LENGTH = 128  # longer passwords are refused (hashing a huge one would be slow)


class SecretsManager:
    """Gives the program its secrets, so that no secret is ever written in the source code.

    A secret is looked for in the environment variables first, then in `secrets.env`.
    """

    def __init__(self, path=SECRETS_FILE):
        self._values_from_file: dict[str, str] = {}
        try:
            with open(path, encoding="utf-8") as file:
                for line in file:
                    self._read_line(line.strip())
        except FileNotFoundError:
            pass  # fine: the secrets may all come from environment variables

    def _read_line(self, line: str) -> None:
        """Remember one `NAME=value` line. Empty lines and # comments are ignored."""
        if not line or line.startswith("#") or "=" not in line:
            return
        name, value = line.split("=", 1)  # split on the first "=" only; values may contain "="
        self._values_from_file[name.strip()] = value.strip()

    def get(self, name: str, default: str | None = None) -> str | None:
        """The secret called `name`, or `default` if it is missing or empty."""
        return os.environ.get(name) or self._values_from_file.get(name) or default

    def require(self, name: str) -> str:
        """Like `get`, but stop with a clear error if the secret is missing."""
        value = self.get(name)
        if not value:
            raise RuntimeError(f"Missing secret {name}. Run `python3 setup_env.py` first.")
        return value


class PasswordHasher:
    """Turns passwords into hashes, and checks a password against a stored hash."""

    SALT_BYTES = 16
    HASH_BYTES = 32

    # Settings of the `scrypt` algorithm. It is deliberately slow and memory hungry,
    # which makes guessing millions of passwords very expensive for an attacker.
    SCRYPT_COST = 2 ** 14
    SCRYPT_BLOCK_SIZE = 8
    SCRYPT_PARALLELISM = 1

    def __init__(self, pepper: str):
        self._pepper = pepper.encode()

    def hash(self, password: str) -> tuple[bytes, bytes]:
        """Returns (salt, hash). Both are saved in the database; the password is not."""
        salt = secrets.token_bytes(self.SALT_BYTES)
        return salt, self._scramble(password, salt)

    def verify(self, password: str, salt: bytes, expected_hash: bytes) -> bool:
        """Is this the password that produced `expected_hash`?"""
        actual_hash = self._scramble(password, salt)
        # compare_digest takes the same time whether the first or the last byte differs,
        # so an attacker cannot learn anything by timing the answer. Never use == here.
        return hmac.compare_digest(actual_hash, expected_hash)

    def _scramble(self, password: str, salt: bytes) -> bytes:
        # Step 1: mix in the application-wide pepper.
        peppered = hmac.new(self._pepper, password.encode("utf-8"), hashlib.sha256).digest()
        # Step 2: mix in this user's salt, using the slow scrypt algorithm.
        return hashlib.scrypt(peppered, salt=salt, n=self.SCRYPT_COST, r=self.SCRYPT_BLOCK_SIZE,
                              p=self.SCRYPT_PARALLELISM, dklen=self.HASH_BYTES)


def validate_credentials(username, password) -> None:
    """Raise ValueError if the username or password break the rules.

    The values come from the network, so they might not even be text.
    """
    if not isinstance(username, str) or not USERNAME_PATTERN.match(username):
        raise ValueError("username must be 3-20 letters, digits or underscore")
    if not isinstance(password, str) or not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        raise ValueError(f"password must be {PASSWORD_MIN_LENGTH}-{PASSWORD_MAX_LENGTH} characters")


class LoginThrottle:
    """Stops someone from trying password after password.

    After several failures in a row, that key is blocked for a while. The "key" is
    whatever is being guessed: a username at login, or user+board for invite codes.
    Several client threads use this at once, so every access takes the lock.
    """

    def __init__(self, max_failures=5, lock_seconds=30):
        self._max_failures = max_failures
        self._lock_seconds = lock_seconds
        # key -> (number of failures in a row, time until which it stays blocked)
        self._failures: dict[str, tuple[int, float]] = {}
        self._lock = threading.Lock()

    def blocked(self, key: str) -> bool:
        with self._lock:
            count, blocked_until = self._failures.get(key, (0, 0.0))
            return count >= self._max_failures and time.time() < blocked_until

    def failed(self, key: str) -> None:
        with self._lock:
            count, _ = self._failures.get(key, (0, 0.0))
            self._failures[key] = (count + 1, time.time() + self._lock_seconds)

    def succeeded(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)  # start counting from zero again
