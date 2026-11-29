"""Recoverable proxy keys, encrypted separately from their authentication hashes."""

import os
import secrets
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import BACKEND_DIR, Settings
from app.core.security import hash_key


def _local_key(path: Path) -> bytes:
    if not path.is_absolute():
        path = BACKEND_DIR / path
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        # Publish a complete file atomically; simultaneous startups share one key.
        descriptor, temporary = tempfile.mkstemp(prefix="proxy-key-", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as output:
                output.write(Fernet.generate_key())
            try:
                os.link(temporary, path)
            except FileExistsError:
                pass
        finally:
            Path(temporary).unlink()
    return path.read_bytes().strip()


class ProxyKeyStore:
    def __init__(self, settings: Settings):
        configured = settings.api_key_encryption_key.get_secret_value()
        key = configured.encode("ascii") if configured else _local_key(settings.api_key_encryption_key_file)
        self._cipher = Fernet(key)

    def encrypt(self, raw: str, user_id: int) -> str:
        return self._cipher.encrypt(f"{user_id}:{raw}".encode("ascii")).decode("ascii")

    def decrypt(self, ciphertext: str, user_id: int, expected_hash: str) -> str:
        try:
            owner, raw = self._cipher.decrypt(ciphertext.encode("ascii")).decode("ascii").split(":", 1)
            if owner != str(user_id) or not secrets.compare_digest(hash_key(raw), expected_hash):
                raise ValueError("Key ownership or hash mismatch")
            return raw
        except (InvalidToken, UnicodeError, ValueError):
            # Do not replace a valid key when the encryption secret is missing/wrong.
            raise RuntimeError("Unable to decrypt proxy key; restore its encryption secret.") from None
