"""The API seals a key to the worker. Only the worker reads the private key."""

import os

from nacl.exceptions import CryptoError
from nacl.public import PrivateKey, PublicKey, SealedBox
from pydantic import SecretStr

from aiarena.db import connect


class VaultUnavailable(Exception):
    pass


def _private() -> PrivateKey:
    try:
        return PrivateKey(bytes.fromhex(os.environ.get("AIARENA_VAULT_PRIVATE_KEY", "")))
    except TypeError, ValueError:
        raise VaultUnavailable from None


def publish() -> None:
    if not os.environ.get("AIARENA_VAULT_PRIVATE_KEY"):
        return
    public_key = bytes(_private().public_key)
    with connect() as db:
        row = db.execute(
            """UPDATE arena_controls SET worker_public_key = %s
               WHERE worker_public_key IS NULL OR worker_public_key = %s
               OR NOT EXISTS (SELECT 1 FROM model_services WHERE sealed_key IS NOT NULL)
               RETURNING singleton""",
            (public_key, public_key),
        ).fetchone()
        if not row:
            raise VaultUnavailable


def seal(provider: str, credential: SecretStr, public_key: bytes | None) -> bytes:
    if not public_key:
        raise VaultUnavailable
    value = provider + "\0" + credential.get_secret_value()
    return SealedBox(PublicKey(public_key)).encrypt(value.encode())


def unseal(provider: str, ciphertext: bytes) -> str:
    try:
        value = SealedBox(_private()).decrypt(ciphertext).decode()
    except CryptoError, UnicodeError:
        raise VaultUnavailable from None
    name, _, key = value.partition("\0")
    if not key or name != provider:
        raise VaultUnavailable
    return key
