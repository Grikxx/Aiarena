from fastapi.testclient import TestClient

from parapet.api import app
from scripts.configure import configure


def test_configure_keeps_existing_credentials(tmp_path, capsys):
    path = tmp_path / ".env"
    configure(path)
    initial = path.read_text()
    assert initial.startswith("POSTGRES_PASSWORD=")
    assert path.stat().st_mode & 0o777 == 0o600
    configure(path)
    assert path.read_text() == initial
    assert initial.split("=")[1].strip() not in capsys.readouterr().out


def test_unavailable_database_is_sanitised(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:never-log@127.0.0.1:1/missing")
    with TestClient(app) as client:
        response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
