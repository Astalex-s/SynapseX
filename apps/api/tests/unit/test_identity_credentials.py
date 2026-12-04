from argon2 import PasswordHasher

from synapsex.identity.credentials import (
    csrf_token,
    new_session_token,
    token_digest,
    verify_password,
)


def test_tokens_are_random_and_use_separate_derivations() -> None:
    first, second = new_session_token(), new_session_token()
    assert first != second
    assert len(token_digest(first)) == 32
    assert csrf_token(first) != token_digest(first).hex()
    assert csrf_token(first) != csrf_token(second)


def test_password_verification_handles_incorrect_and_invalid_hashes() -> None:
    hasher = PasswordHasher()
    hashed = hasher.hash("synthetic-test-password")
    assert verify_password(hasher, hashed, "synthetic-test-password")
    assert not verify_password(hasher, hashed, "incorrect")
    assert not verify_password(hasher, "invalid", "synthetic-test-password")
