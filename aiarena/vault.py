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
        current = db.execute(
            "SELECT worker_public_key FROM arena_controls FOR UPDATE"
        ).fetchone()
        if current["worker_public_key"] == public_key:
            return
        # Take a fresh statement snapshot after any admin saving the first key has committed.
        if db.execute(
            "SELECT 1 FROM model_services WHERE sealed_key IS NOT NULL LIMIT 1"
        ).fetchone():
            raise VaultUnavailable
        db.execute("UPDATE arena_controls SET worker_public_key=%s", (public_key,))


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
