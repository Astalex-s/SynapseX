import base64
import json
from pathlib import Path
from uuid import uuid4

import pytest

from synapsex.modules.security.encryption import Keyring, SealedSecret, SecretUnavailable


def test_vault_version_nonce_and_binding() -> None:
    scope, entry = uuid4(), uuid4()
    value = "synthetic fixture"
    first = Keyring(1, {1: bytes(32)})
    sealed = first.seal("vault", scope, entry, value)
    assert sealed.version == 1
    assert sealed.nonce != first.seal("vault", scope, entry, value).nonce
    assert value.encode() not in sealed.ciphertext
    next_keys = Keyring(2, {1: bytes(32), 2: bytes([1]) * 32})
    assert next_keys.open("vault", scope, entry, sealed) == value
    assert next_keys.seal("vault", scope, entry, value).version == 2
    for changed_scope, changed_entry in [(uuid4(), entry), (scope, uuid4())]:
        with pytest.raises(SecretUnavailable):
            next_keys.open("vault", changed_scope, changed_entry, sealed)
    with pytest.raises(SecretUnavailable):
        next_keys.open("ai_key", scope, entry, sealed)
    with pytest.raises(SecretUnavailable):
        next_keys.open(
            "vault",
            scope,
            entry,
            SealedSecret(
                sealed.ciphertext[:-1] + bytes([sealed.ciphertext[-1] ^ 1]),
                sealed.nonce,
                sealed.version,
            ),
        )


def test_keyring_loads_external_versions_and_redacts_bad_configuration(tmp_path: Path) -> None:
    path = tmp_path / "synthetic-keyring.json"
    path.write_text(
        json.dumps(
            {
                "active_version": 1,
                "keys": {"1": base64.b64encode(bytes(32)).decode()},
            }
        )
    )
    assert Keyring.from_file(str(path)).active == 1
    path.write_text('{"active_version": 1, "keys": {"1": "invalid-synthetic-value"}}')
    with pytest.raises(ValueError, match="^Cannot load vault keyring$"):
        Keyring.from_file(str(path))
