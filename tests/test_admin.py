import secrets
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from argon2 import PasswordHasher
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


def test_role_change_during_password_verification_requires_a_fresh_login(
    client, credentials, monkeypatch
):
    assert client.post("/api/auth/register", json=credentials).status_code == 201
    verify = PasswordHasher.verify

    def grant_during_login(*args, **kwargs):
        ok = verify(*args, **kwargs)
        set_admin(credentials["username"], True)
        return ok

    monkeypatch.setattr(PasswordHasher, "verify", grant_during_login)
    assert client.post("/api/auth/login", json=credentials).status_code == 401
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/login", json=credentials).json()["is_admin"]


def test_worker_sees_first_key_saved_while_waiting_for_settings_lock(saved, monkeypatch):
    monkeypatch.setenv("AIARENA_VAULT_PRIVATE_KEY", secrets.token_hex(32))
    vault.publish()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with connect() as db:
            previous = db.execute(
                "SELECT worker_public_key FROM arena_controls FOR UPDATE"
            ).fetchone()
            monkeypatch.setenv("AIARENA_VAULT_PRIVATE_KEY", secrets.token_hex(32))
            waiting = pool.submit(vault.publish)
            end = time.monotonic() + 5
            while not db.execute(
                """SELECT 1 FROM pg_locks
                   WHERE NOT granted AND pg_backend_pid() = ANY(pg_blocking_pids(pid))"""
            ).fetchone():
                assert time.monotonic() < end
                time.sleep(0.02)
            db.execute(
                """INSERT INTO model_services(provider,options,sealed_key,revision,updated_by)
                   VALUES ('openai','{}',%s,1,%s)""",
                (b"first-ciphertext", saved[0]),
            )
        with pytest.raises(vault.VaultUnavailable):
            waiting.result(timeout=5)
    with connect() as db:
        assert db.execute("SELECT worker_public_key FROM arena_controls").fetchone() == previous
