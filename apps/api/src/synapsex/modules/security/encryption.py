import base64
import json
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

Purpose = Literal["vault", "ai_key"]


class SecretUnavailable(Exception):
    pass


@dataclass(frozen=True)
class SealedSecret:
    ciphertext: bytes
    nonce: bytes
    version: int


class Keyring:
    def __init__(self, active: int, keys: dict[int, bytes]) -> None:
        if (
            active not in keys
            or any(not 0 < version <= 2**31 - 1 or len(key) != 32 for version, key in keys.items())
            or len(set(keys.values())) != len(keys)
        ):
            raise ValueError("Invalid vault keyring configuration")
        self.active = active
        self._keys = keys.copy()

    @classmethod
    def from_file(cls, path: str) -> "Keyring":
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            active = data["active_version"]
            if type(active) is not int:
                raise ValueError("Expected integer version")
            keys = {
                int(version): base64.b64decode(value, validate=True)
                for version, value in data["keys"].items()
            }
            return cls(active, keys)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            # Startup diagnostics must never include a key or the contents of the key file.
            raise ValueError("Cannot load vault keyring") from None

    def _cipher(self, purpose: Purpose, version: int) -> AESGCM:
        key = self._keys.get(version)
        if key is None:
            raise SecretUnavailable
        isolated = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=None,
            info=f"synapsex:secret:{purpose}:v{version}".encode(),
        ).derive(key)
        return AESGCM(isolated)

    @staticmethod
    def _context(purpose: Purpose, scope: UUID, entry: UUID, version: int) -> bytes:
        # A copied ciphertext cannot be opened in another workspace, row or store.
        return f"synapsex:{purpose}:{scope}:{entry}:{version}".encode()

    def seal(self, purpose: Purpose, scope: UUID, entry: UUID, value: str) -> SealedSecret:
        nonce = secrets.token_bytes(12)
        ciphertext = self._cipher(purpose, self.active).encrypt(
            nonce, value.encode(), self._context(purpose, scope, entry, self.active)
        )
        return SealedSecret(ciphertext, nonce, self.active)

    def open(self, purpose: Purpose, scope: UUID, entry: UUID, secret: SealedSecret) -> str:
        try:
            return (
                self._cipher(purpose, secret.version)
                .decrypt(
                    secret.nonce,
                    secret.ciphertext,
                    self._context(purpose, scope, entry, secret.version),
                )
                .decode()
            )
        except (InvalidTag, UnicodeError, ValueError):
            raise SecretUnavailable from None
