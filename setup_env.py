"""First-time setup. Creates the two things the app needs before it can run:

  1. secrets.env          - a random "pepper" used when storing passwords (see security.py).
  2. certs/server.crt/.key - a certificate and private key, used to encrypt the connection.

Running it again does nothing if the files already exist. The server and the demos
call it automatically, so you rarely need to run it yourself.
"""
import secrets
import stat
import subprocess
import sys

from config import CERTIFICATE_FOLDER, SECRETS_FILE

CERTIFICATE_VALID_DAYS = 365
# File permission meaning "only the owner of the file may read or write it".
OWNER_ONLY = stat.S_IRUSR | stat.S_IWUSR


def ensure_secrets() -> None:
    """Create secrets.env if it does not exist yet."""
    if SECRETS_FILE.exists():
        return
    SECRETS_FILE.write_text(
        "# Local secrets - never commit this file.\n"
        f"BOARD_PEPPER={secrets.token_hex(32)}\n"
        "# Optional: paste a real key to use the Google Gemini API; leave empty for the offline demo AI.\n"
        "GEMINI_API_KEY=\n")
    SECRETS_FILE.chmod(OWNER_ONLY)
    print(f"created {SECRETS_FILE.name}")


def ensure_certificate() -> None:
    """Create a self-signed certificate if there is none.

    "Self-signed" means we vouch for it ourselves. That is fine here, because the client
    is told to trust exactly this file and nothing else.
    """
    certificate_file = CERTIFICATE_FOLDER / "server.crt"
    key_file = CERTIFICATE_FOLDER / "server.key"
    if certificate_file.exists() and key_file.exists():
        return

    CERTIFICATE_FOLDER.mkdir(exist_ok=True)
    try:
        _create_with_openssl(certificate_file, key_file)
    except (FileNotFoundError, subprocess.CalledProcessError):
        # Windows usually has no openssl program, so build the files in Python instead.
        _create_with_python(certificate_file, key_file)
    key_file.chmod(OWNER_ONLY)
    print("created TLS certificate in certs/")


def _create_with_openssl(certificate_file, key_file) -> None:
    command = [
        "openssl", "req", "-x509",
        "-newkey", "rsa:2048",  # make a new 2048-bit key
        "-nodes",  # do not protect the key with a password
        "-days", str(CERTIFICATE_VALID_DAYS),
        "-keyout", str(key_file),
        "-out", str(certificate_file),
        "-subj", "/CN=localhost",
        "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1",  # names the certificate is valid for
    ]
    subprocess.run(command, check=True, capture_output=True)


def _create_with_python(certificate_file, key_file) -> None:
    """Same result as `_create_with_openssl`, using the `cryptography` package."""
    try:
        import datetime
        import ipaddress
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
    except ImportError:
        sys.exit("No openssl found. Run:  pip install cryptography   then start again.")

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    valid_names = x509.SubjectAlternativeName([
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ])
    now = datetime.datetime.now(datetime.timezone.utc)

    builder = x509.CertificateBuilder()
    builder = builder.subject_name(name)  # who the certificate is for
    builder = builder.issuer_name(name)  # who signed it (ourselves)
    builder = builder.public_key(private_key.public_key())
    builder = builder.serial_number(x509.random_serial_number())
    builder = builder.not_valid_before(now - datetime.timedelta(days=1))  # allows for clock differences
    builder = builder.not_valid_after(now + datetime.timedelta(days=CERTIFICATE_VALID_DAYS))
    builder = builder.add_extension(valid_names, critical=False)
    certificate = builder.sign(private_key, hashes.SHA256())

    certificate_file.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(private_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


def main() -> None:
    ensure_secrets()
    ensure_certificate()
    print("setup complete")


if __name__ == "__main__":
    sys.exit(main())
