import secrets

import pytest
from pydantic import SecretStr

from aiarena import vault
from aiarena.admin import set_admin
from aiarena.db import connect


def test_only_operator_can_grant_or_revoke_existing_accounts(client, credentials):
    path = "/api/auth"
    name = credentials["username"]
    with pytest.raises(ValueError):
        set_admin(name, True)
    attempt = {**credentials, "is_admin": True}
    assert client.post(path + "/register", json=attempt).status_code == 422
    assert not client.post(path + "/register", json=credentials).json()["is_admin"]
    assert client.post(path + "/login", json=attempt).status_code == 422
    assert set_admin(name.upper(), True)
    assert client.get(path + "/me").status_code == 401
    assert client.post(path + "/login", json=credentials).json()["is_admin"]
    assert not set_admin(name, True)
    assert client.get(path + "/me").json()["is_admin"]
    assert set_admin(name, False)
    assert client.get(path + "/me").status_code == 401
    assert not client.post(path + "/login", json=credentials).json()["is_admin"]


def test_api_can_seal_without_the_worker_key_and_cannot_read_it(monkeypatch, database):
    secret = secrets.token_hex(32)
    monkeypatch.setenv("AIARENA_VAULT_PRIVATE_KEY", secret)
    vault.publish()
    vault.publish()
    with connect() as db:
        public = db.execute("SELECT worker_public_key FROM arena_controls").fetchone()[
            "worker_public_key"
        ]
    assert len(public) == 32 and public.hex() != secret
    monkeypatch.delenv("AIARENA_VAULT_PRIVATE_KEY")
    credential = SecretStr("private-provider-value")
    ciphertext = vault.seal("openai", credential, public)
    assert ciphertext != vault.seal("openai", credential, public)
    assert credential.get_secret_value().encode() not in ciphertext
    with pytest.raises(vault.VaultUnavailable):
        vault.unseal("openai", ciphertext)
    with pytest.raises(vault.VaultUnavailable):
        vault.seal("openai", credential, None)
    monkeypatch.setenv("AIARENA_VAULT_PRIVATE_KEY", secrets.token_hex(32))
    with pytest.raises(vault.VaultUnavailable):
        vault.unseal("openai", ciphertext)
    monkeypatch.setenv("AIARENA_VAULT_PRIVATE_KEY", secret)
    with pytest.raises(vault.VaultUnavailable):
        vault.unseal("openrouter", ciphertext)
    with pytest.raises(vault.VaultUnavailable):
        vault.unseal("openai", ciphertext[:-1])
    assert vault.unseal("openai", ciphertext) == credential.get_secret_value()


def test_a_new_worker_cannot_silently_replace_the_only_decryption_key(monkeypatch, saved):
    monkeypatch.setenv("AIARENA_VAULT_PRIVATE_KEY", secrets.token_hex(32))
    vault.publish()
    with connect() as db:
        db.execute(
            """INSERT INTO model_services (provider,options,sealed_key,revision,updated_by)
               VALUES ('openai','{}',%s,1,%s)""",
            (b"ciphertext", saved[0]),
        )
    monkeypatch.setenv("AIARENA_VAULT_PRIVATE_KEY", secrets.token_hex(32))
    with pytest.raises(vault.VaultUnavailable):
        vault.publish()
