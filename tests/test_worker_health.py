import asyncio
import os

import psycopg
import pytest

from aiarena import queue, worker, worker_health


@pytest.fixture
def marker(tmp_path, monkeypatch):
    path = tmp_path / "worker-ready"
    monkeypatch.setattr(worker_health, "MARKER", path)
    monkeypatch.setenv("AIARENA_WORKER_HEALTH", "1")
    return path


def test_idle_worker_reports_only_after_successful_poll(marker, monkeypatch):
    assert not worker_health.healthy()

    def offline():
        raise psycopg.OperationalError

    monkeypatch.setattr(queue, "claim", offline)
    with pytest.raises(psycopg.OperationalError):
        worker.work_once()
    assert not worker_health.healthy()
    monkeypatch.setattr(queue, "claim", lambda: None)
    assert not worker.work_once()
    assert worker_health.healthy()
    assert marker.stat().st_size == 0
    os.utime(marker, (1, 1))
    assert not worker_health.healthy()
    monkeypatch.delenv("AIARENA_WORKER_HEALTH")
    worker.work_once()
    assert not worker_health.healthy()


def test_long_job_reports_after_renewal(marker, monkeypatch):
    ticks = iter([False, True])

    async def advance(_):
        if next(ticks):
            raise asyncio.CancelledError

    def renew(_):
        assert not marker.exists()

    monkeypatch.setattr(asyncio, "sleep", advance)
    monkeypatch.setattr(queue, "renew", renew)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(worker.heartbeat(None))
    assert worker_health.healthy()
