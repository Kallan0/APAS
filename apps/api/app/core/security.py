import base64
import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt

from app.core.config import get_settings


class SecretIntegrityError(ValueError):
    """Raised when an encrypted integration secret fails authentication or is malformed."""


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(subject: str, extra_claims: dict[str, Any] | None = None) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.access_token_expire_minutes)).timestamp()),
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    return jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])


def _derive_keys() -> tuple[bytes, bytes]:
    master = get_settings().secret_key.encode("utf-8")
    enc_key = hashlib.sha256(b"apas-enc-v1:" + master).digest()
    mac_key = hashlib.sha256(b"apas-mac-v1:" + master).digest()
    return enc_key, mac_key


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    blocks: list[bytes] = []
    counter = 0
    while sum(len(b) for b in blocks) < length:
        blocks.append(hashlib.sha256(enc_key + nonce + counter.to_bytes(4, "big")).digest())
        counter += 1
    return b"".join(blocks)[:length]


def encrypt_secret(plaintext: str) -> str:
    """Encrypt integration secrets with authenticated Encrypt-then-MAC (nonce + HMAC-SHA256)."""
    enc_key, mac_key = _derive_keys()
    nonce = secrets.token_bytes(16)
    raw = plaintext.encode("utf-8")
    stream = _keystream(enc_key, nonce, len(raw))
    ciphertext = bytes(a ^ b for a, b in zip(raw, stream, strict=True))
    body = b"\x01" + nonce + ciphertext
    tag = hmac.new(mac_key, body, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(body + tag).decode("ascii")


def decrypt_secret(token: str) -> str:
    """Verify HMAC-SHA256 integrity and decrypt an integration secret."""
    try:
        blob = base64.urlsafe_b64decode(token.encode("ascii"))
    except Exception as exc:
        raise SecretIntegrityError("Malformed secret encoding.") from exc
    if len(blob) < 1 + 16 + 32 or blob[0] != 1:
        raise SecretIntegrityError("Unsupported or truncated secret envelope.")
    body, tag = blob[:-32], blob[-32:]
    enc_key, mac_key = _derive_keys()
    expected_tag = hmac.new(mac_key, body, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise SecretIntegrityError("Secret authentication tag mismatch.")
    nonce = body[1:17]
    ciphertext = body[17:]
    stream = _keystream(enc_key, nonce, len(ciphertext))
    plain = bytes(a ^ b for a, b in zip(ciphertext, stream, strict=True))
    return plain.decode("utf-8")
