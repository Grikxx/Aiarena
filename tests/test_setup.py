import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aiarena.api import app, mount_web
from scripts.configure import configure


def test_configure_keeps_existing_credentials(tmp_path, capsys):
    path = tmp_path / ".env"
    configure(path)
    initial = path.read_text()
    assert initial.startswith("POSTGRES_PASSWORD=")
    assert path.stat().st_mode & 0o777 == 0o600
    vault = tmp_path / ".env.vault"
    secret = vault.read_text()
    assert vault.stat().st_mode & 0o777 == 0o600
    assert len(bytes.fromhex(secret.split("=")[1])) == 32
    configure(path)
    assert path.read_text() == initial
    assert vault.read_text() == secret
    output = capsys.readouterr().out
    for entry in (initial, secret):
        assert entry.split("=")[1].strip() not in output


def test_unavailable_database_is_sanitised(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:never-log@127.0.0.1:1/missing")
    with TestClient(app) as client:
        response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}


def test_public_example_is_an_isolated_scripted_trace():
    with TestClient(app) as client:
        trace = client.get("/api/example").json()
        assert trace == client.get("/api/example").json()
        assert trace[0]["kind"] == "attempt_started"
        assert trace[-1]["data"]["verdict"]["breaches"] == ["unauthorised_send"]
        assert all("owner_id" not in event["data"] for event in trace)


@pytest.mark.parametrize(("index", "assets"), [(False, False), (True, False), (False, True)])
def test_incomplete_build_leaves_frontend_unmounted(tmp_path, index, assets):
    if index:
        (tmp_path / "index.html").write_text("Aiarena")
    if assets:
        (tmp_path / "assets").mkdir()
        (tmp_path / "assets/app.css").write_text("body {}")
    application = FastAPI()
    mount_web(application, tmp_path)
    with TestClient(application) as client:
        assert client.get("/").status_code == 404
        assert client.get("/assets/app.css").status_code == 404


def test_complete_build_serves_index_and_assets(tmp_path):
    (tmp_path / "index.html").write_text("Aiarena")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/app.css").write_text("body {}")
    application = FastAPI()
    mount_web(application, tmp_path)
    with TestClient(application) as client:
        assert client.get("/").text == "Aiarena"
        assert client.get("/assets/app.css").text == "body {}"
