"""PostgreSQL checkpointer for swarm threads, optionally encrypted at rest."""

from __future__ import annotations

import base64
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.base import CipherProtocol
from langgraph.checkpoint.serde.encrypted import EncryptedSerializer
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from pydantic import SecretStr

_NONCE = 12
_CIPHER = "aesgcm"


class AesGcmCipher(CipherProtocol):
    """AES-GCM via ``cryptography`` (LangGraph's built-in helper needs pycryptodome)."""

    def __init__(self, key: bytes) -> None:
        if len(key) not in (16, 24, 32):
            raise ValueError("checkpoint key must be 16, 24 or 32 bytes")
        self._aead = AESGCM(key)

    def encrypt(self, plaintext: bytes) -> tuple[str, bytes]:
        nonce = os.urandom(_NONCE)
        return _CIPHER, nonce + self._aead.encrypt(nonce, plaintext, None)

    def decrypt(self, ciphername: str, ciphertext: bytes) -> bytes:
        if ciphername != _CIPHER:
            raise ValueError(f"unsupported checkpoint cipher {ciphername!r}")
        return self._aead.decrypt(ciphertext[:_NONCE], ciphertext[_NONCE:], None)


def encrypted_serializer(key: SecretStr) -> EncryptedSerializer:
    """Serializer that encrypts every checkpoint blob with ``key`` (base64)."""
    raw = base64.b64decode(key.get_secret_value(), validate=True)
    return EncryptedSerializer(AesGcmCipher(raw), JsonPlusSerializer())


def psycopg_conninfo(database_url: str) -> str:
    """Turn a SQLAlchemy URL (asyncpg or psycopg driver) into a libpq URL."""
    for prefix in ("postgresql+asyncpg://", "postgresql+psycopg://"):
        if database_url.startswith(prefix):
            return "postgresql://" + database_url[len(prefix) :]
    return database_url


@asynccontextmanager
async def open_checkpointer(
    database_url: str, *, key: SecretStr | None = None
) -> AsyncIterator[AsyncPostgresSaver]:
    """Open an ``AsyncPostgresSaver`` and create its tables (``.setup()`` is idempotent)."""
    serde = encrypted_serializer(key) if key is not None else None
    async with AsyncPostgresSaver.from_conn_string(
        psycopg_conninfo(database_url), serde=serde
    ) as saver:
        await saver.setup()
        yield saver
