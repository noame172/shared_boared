"""Secrets, password hashing and TLS certificate helpers (no hard-coded secrets)."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import subprocess


class SecretsManager:
    """Reads secrets from environment variables first, then a private JSON file.

    The file (secrets/secrets.json, created with mode 0600, git-ignored) is
    auto-generated with a random pepper on first start. AI API keys are read
    from SHARED_BOARD_AI_API_KEY / ANTHROPIC_API_KEY or from the file, never
    from source code.
    """

    _ENV_ALIASES = {"ai_api_key": ("SHARED_BOARD_AI_API_KEY", "ANTHROPIC_API_KEY"),
                    "pepper": ("SHARED_BOARD_PEPPER",)}

    def __init__(self, path: str):
        self._path = path
        self._data = self._load()

    def _load(self) -> dict:
        if os.path.exists(self._path):
            with open(self._path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        data = {"pepper": secrets.token_hex(32), "ai_api_key": None}
        os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
        fd = os.open(self._path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        return data

    def get(self, name: str):
        for env in self._ENV_ALIASES.get(name, ()):
            if os.environ.get(env):
                return os.environ[env]
        return self._data.get(name)

    @property
    def pepper(self) -> bytes:
        return str(self.get("pepper")).encode("utf-8")


class PasswordHasher:
    """scrypt with a unique random salt per user and an application pepper.

    password --HMAC-SHA256(pepper)--> --scrypt(salt)--> stored hash
    A database leak alone is not enough to brute-force passwords: the pepper
    lives outside the database.
    """
    N, R, P, DKLEN = 2 ** 14, 8, 1, 32

    def __init__(self, pepper: bytes):
        if len(pepper) < 16:
            raise ValueError("pepper is too short")
        self._pepper = pepper

    def _derive(self, password: str, salt: bytes) -> bytes:
        peppered = hmac.new(self._pepper, password.encode("utf-8"), hashlib.sha256).digest()
        return hashlib.scrypt(peppered, salt=salt, n=self.N, r=self.R, p=self.P,
                              dklen=self.DKLEN)

    def hash(self, password: str) -> tuple[bytes, bytes]:
        salt = os.urandom(16)
        return self._derive(password, salt), salt

    def verify(self, password: str, expected: bytes, salt: bytes) -> bool:
        return hmac.compare_digest(self._derive(password, salt), expected)

    def burn_time(self, password: str) -> None:
        """Do the same work for unknown usernames so timing doesn't reveal them."""
        self._derive(password, b"\x00" * 16)


def ensure_certificate(cert_path: str, key_path: str, extra_names=()) -> None:
    """Create a self-signed TLS certificate for localhost (+extra names) if absent."""
    if os.path.exists(cert_path) and os.path.exists(key_path):
        return
    os.makedirs(os.path.dirname(cert_path) or ".", exist_ok=True)
    sans = ["DNS:localhost", "IP:127.0.0.1"]
    for name in extra_names:
        try:
            ipaddress.ip_address(name)
            sans.append(f"IP:{name}")
        except ValueError:
            sans.append(f"DNS:{name}")
    try:
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "365",
             "-keyout", key_path, "-out", cert_path, "-subj", "/CN=localhost",
             "-addext", "subjectAltName=" + ",".join(sans)],
            check=True, capture_output=True)
    except (FileNotFoundError, subprocess.CalledProcessError):
        _certificate_with_cryptography(cert_path, key_path, sans)
    try:
        os.chmod(key_path, 0o600)
    except OSError:
        pass


def _certificate_with_cryptography(cert_path, key_path, sans):
    try:
        import datetime
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
    except ImportError:
        raise RuntimeError("Cannot create a TLS certificate: install OpenSSL "
                           "or run 'pip install cryptography'.")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    alt = []
    for entry in sans:
        kind, value = entry.split(":", 1)
        alt.append(x509.IPAddress(ipaddress.ip_address(value)) if kind == "IP"
                   else x509.DNSName(value))
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName(alt), critical=False)
            .sign(key, hashes.SHA256()))
    with open(cert_path, "wb") as fh:
        fh.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(key_path, "wb") as fh:
        fh.write(key.private_bytes(serialization.Encoding.PEM,
                                   serialization.PrivateFormat.TraditionalOpenSSL,
                                   serialization.NoEncryption()))
