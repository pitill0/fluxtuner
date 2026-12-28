# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluxtuner.core import db
from fluxtuner.web import activity, auth
from fluxtuner.web.app import create_app
from fluxtuner.web.security import CSRF_HEADER_NAME, SESSION_COOKIE_NAME

PASSWORD = "correct horse battery staple"
ROOT = Path(__file__).resolve().parents[1]
START = datetime(2026, 12, 15, 12, tzinfo=UTC)


@pytest.fixture
def activity_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_FILE", tmp_path / "activity.db")
    monkeypatch.setenv("FLUXTUNER_WEB_SECURE_COOKIES", "false")
    monkeypatch.setenv("FLUXTUNER_WEB_ACTIVITY_ENABLED", "true")
    monkeypatch.setenv("FLUXTUNER_WEB_SESSION_RENEWAL_INTERVAL_SECONDS", "100")
    db.init_db()
    clock = [START]
    monkeypatch.setattr(auth, "utc_now", lambda: clock[0])
    ids = {}
    with db.connect() as conn:
        password_hash = auth.hash_password(PASSWORD)
        for name in ("alice", "bob", "admin"):
            ids[name] = db.get_or_create_user(
                conn, name, password_hash=password_hash, is_admin=name == "admin"
            )
        conn.commit()
    return TestClient(create_app()), clock, ids


def _login(client, name):
    response = client.post("/api/auth/login", json={"username": name, "password": PASSWORD})
    assert response.status_code == 200
    return response.json(), {CSRF_HEADER_NAME: response.json()["csrf_token"]}


def _timestamps(user_id):
    with db.connect() as conn:
        row = conn.execute(
            "SELECT last_login_at, last_seen_at FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        return tuple(row) if row is not None else None


def _session_timestamps(token):
    with db.connect() as conn:
        return tuple(
            conn.execute(
                "SELECT last_seen_at, expires_at FROM web_sessions WHERE token_hash = ?",
                (auth.hash_session_token(token),),
            ).fetchone()
        )


def test_v14_upgrade_preserves_user_and_session(tmp_path):
    path = tmp_path / "v14.db"
    db.init_db(path)
    with db.connect(path) as conn:
        user_id = db.get_or_create_user(conn, "legacy", password_hash="legacy-hash")
        token = auth.create_session(conn, user_id)
        original_user = db.get_user_by_username(conn, "legacy")
        original_session = auth.get_session(conn, token)
        conn.execute("ALTER TABLE users DROP COLUMN last_login_at")
        conn.execute("ALTER TABLE users DROP COLUMN last_seen_at")
        conn.execute("PRAGMA user_version = 14")
        conn.commit()
    for _ in range(2):
        db.init_db(path)
        with db.connect(path) as conn:
            assert conn.execute("PRAGMA user_version").fetchone()[0] == db.CURRENT_SCHEMA_VERSION
            assert tuple(
                conn.execute(
                    "SELECT last_login_at, last_seen_at FROM users WHERE id = ?", (user_id,)
                ).fetchone()
            ) == (None, None)
            assert db.get_user_by_username(conn, "legacy") == original_user
            assert auth.get_session(conn, token) == original_session
            assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_login_heartbeat_and_passive_activity(activity_db):
    client, clock, ids = activity_db
    payload, headers = _login(client, "alice")
    user_id = ids["alice"]
    token = client.cookies.get(SESSION_COOKIE_NAME)
    original_session = _session_timestamps(token)
    initial = auth.encode_datetime(START)
    assert payload["activity_interval_seconds"] == 600
    assert "last_seen_at" not in payload["user"]
    assert _timestamps(user_id) == (initial, initial)
    clock[0] = START + timedelta(seconds=599)
    early = client.post(activity.HEARTBEAT_PATH, headers=headers)
    assert early.status_code == 204 and early.content == b""
    assert _timestamps(user_id) == (initial, initial)
    clock[0] = START + timedelta(seconds=600)
    pulse = client.post(activity.HEARTBEAT_PATH, headers=headers)
    assert pulse.status_code == 204 and "set-cookie" not in pulse.headers
    assert pulse.headers["cache-control"] == "no-store"
    assert _session_timestamps(token) == original_session
    assert _timestamps(user_id) == (initial, auth.encode_datetime(clock[0]))
    clock[0] += timedelta(seconds=600)
    assert client.get("/api/auth/me").status_code == 200
    assert _timestamps(user_id) == (initial, auth.encode_datetime(clock[0]))
    assert _session_timestamps(token) != original_session


def test_denied_and_public_requests_do_not_record_activity(activity_db):
    client, clock, ids = activity_db
    anonymous = client.post(activity.HEARTBEAT_PATH)
    assert anonymous.status_code == 401
    assert activity.AGE_HEADER not in anonymous.headers
    assert client.get("/api/admin/activity").status_code == 401
    _, headers = _login(client, "alice")
    original = _timestamps(ids["alice"])
    clock[0] += timedelta(seconds=601)
    denied = client.post(activity.HEARTBEAT_PATH)
    assert denied.status_code == 403
    assert activity.AGE_HEADER not in denied.headers
    assert client.get("/api/admin/activity").status_code == 403
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/nonexistent").status_code == 404
    assert _timestamps(ids["alice"]) == original
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    assert client.post(activity.HEARTBEAT_PATH, headers=headers).status_code == 401
    assert _timestamps(ids["alice"]) == original


def test_admin_snapshot_counts_unique_web_accounts_and_retains_activity(activity_db):
    client, clock, ids = activity_db
    _login(client, "alice")
    _login(client, "alice")
    clock[0] += timedelta(minutes=16)
    _login(client, "admin")
    response = client.get("/api/admin/activity")
    assert response.status_code == 200
    data = response.json()
    assert data["registered"] == 3  # excludes the local-only default profile owner
    assert data["active_15m"] == 1
    assert data["active_24h"] == data["active_7d"] == data["active_30d"] == 2
    rows = {row["user_id"]: row for row in data["users"]}
    assert rows[ids["bob"]]["last_seen_at"] is None
    assert not rows[ids["alice"]]["recent"]
    assert rows[ids["admin"]]["recent"]
    assert set(rows[ids["alice"]]) == {"user_id", "last_login_at", "last_seen_at", "recent"}
    with db.connect() as conn:
        conn.execute("DELETE FROM web_sessions WHERE user_id = ?", (ids["alice"],))
        conn.commit()
        assert activity.snapshot(conn)["active_24h"] == 2
        db.delete_user(conn, ids["alice"])
        conn.commit()
        assert activity.snapshot(conn)["active_24h"] == 1


def test_tracking_disabled_stops_recording_and_hides_activity(activity_db, monkeypatch):
    client, clock, ids = activity_db
    monkeypatch.setenv("FLUXTUNER_WEB_ACTIVITY_ENABLED", "false")
    payload, headers = _login(client, "admin")
    assert payload["activity_interval_seconds"] == 0
    clock[0] += timedelta(seconds=601)
    inactive = client.get("/api/auth/me")
    assert inactive.status_code == 200
    assert activity.AGE_HEADER not in inactive.headers
    assert client.post(activity.HEARTBEAT_PATH, headers=headers).status_code == 410
    assert _timestamps(ids["admin"]) == (None, None)
    data = client.get("/api/admin/activity").json()
    assert data["enabled"] is False and data["users"] == []
    assert data["active_24h"] is None


def test_concurrent_recording_is_throttled_and_revocation_rechecked(activity_db):
    client, clock, ids = activity_db
    _login(client, "alice")
    token = client.cookies.get(SESSION_COOKIE_NAME)
    user_id = ids["alice"]
    with db.connect() as conn:
        conn.execute("CREATE TABLE write_probe (n INTEGER)")
        conn.execute("""CREATE TRIGGER activity_probe AFTER UPDATE OF last_seen_at ON users
                        BEGIN INSERT INTO write_probe VALUES (1); END""")
        conn.commit()
    clock[0] += timedelta(seconds=600)
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: activity.record(token, user_id), range(16)))
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM write_probe").fetchone()[0] == 1
        auth.revoke_session(conn, token)
        conn.commit()
    original = _timestamps(user_id)
    clock[0] += timedelta(seconds=600)
    activity.record(token, user_id)
    assert _timestamps(user_id) == original


def test_activity_write_failure_is_best_effort(activity_db):
    client, clock, ids = activity_db
    _login(client, "alice")
    token = client.cookies.get(SESSION_COOKIE_NAME)
    original = _timestamps(ids["alice"])
    clock[0] += timedelta(seconds=600)
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        activity.record(token, ids["alice"])
        conn.rollback()
    assert _timestamps(ids["alice"]) == original
    activity.record(token, ids["alice"])
    assert _timestamps(ids["alice"]) != original


def test_adaptive_browser_heartbeat():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not installed")
    result = subprocess.run(
        [node, "tests/web_activity.mjs"],
        cwd=ROOT,
        env={**os.environ, "WORK": str(ROOT)},
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "BEHAVIOR_GATE=PASS" in result.stdout


def test_persisted_age_and_observational_endpoint(activity_db):
    client, clock, ids = activity_db
    _, headers = _login(client, "admin")
    clock[0] += timedelta(seconds=599)
    early = client.get("/api/auth/me")
    assert early.headers[activity.AGE_HEADER] == "599"
    before = _timestamps(ids["admin"])
    clock[0] += timedelta(seconds=1)
    snapshot = client.get("/api/admin/activity")
    assert activity.AGE_HEADER not in snapshot.headers
    assert _timestamps(ids["admin"]) == before
    pulse = client.post(activity.HEARTBEAT_PATH, headers=headers)
    assert pulse.headers[activity.AGE_HEADER] == "0"
    assert _timestamps(ids["admin"])[1] == auth.encode_datetime(clock[0])
    assert activity.AGE_HEADER not in client.get("/api/health").headers


def test_expired_and_disabled_accounts_cannot_record(activity_db):
    client, clock, ids = activity_db
    _, headers = _login(client, "alice")
    token = client.cookies.get(SESSION_COOKIE_NAME)
    before = _timestamps(ids["alice"])
    clock[0] += timedelta(days=91)
    assert client.post(activity.HEARTBEAT_PATH, headers=headers).status_code == 401
    assert activity.record(token, ids["alice"]) is None
    assert _timestamps(ids["alice"]) == before
    _, headers = _login(client, "alice")
    token = client.cookies.get(SESSION_COOKIE_NAME)
    before = _timestamps(ids["alice"])
    with db.connect() as conn:
        db.set_user_approval_status(conn, ids["alice"], db.APPROVAL_DISABLED)
        conn.commit()
    clock[0] += timedelta(seconds=601)
    assert client.post(activity.HEARTBEAT_PATH, headers=headers).status_code == 401
    assert activity.record(token, ids["alice"]) is None
    assert _timestamps(ids["alice"]) == before


def test_failed_persistence_never_acknowledges_activity(activity_db):
    client, clock, ids = activity_db
    _, headers = _login(client, "alice")
    before = _timestamps(ids["alice"])
    clock[0] += timedelta(seconds=600)
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        response = client.post(activity.HEARTBEAT_PATH, headers=headers)
        assert response.status_code == 204
        assert activity.AGE_HEADER not in response.headers
        conn.rollback()
    assert _timestamps(ids["alice"]) == before
    response = client.post(activity.HEARTBEAT_PATH, headers=headers)
    assert response.headers[activity.AGE_HEADER] == "0"


def test_multiple_sessions_share_one_write_budget(activity_db):
    client, clock, ids = activity_db
    _login(client, "alice")
    first = client.cookies.get(SESSION_COOKIE_NAME)
    _login(client, "alice")
    second = client.cookies.get(SESSION_COOKIE_NAME)
    assert first != second
    clock[0] += timedelta(seconds=600)
    assert activity.record(first, ids["bob"]) is None
    assert _timestamps(ids["bob"]) == (None, None)
    with db.connect() as conn:
        conn.execute("CREATE TABLE write_probe (n INTEGER)")
        conn.execute("""CREATE TRIGGER activity_probe AFTER UPDATE OF last_seen_at ON users
                        BEGIN INSERT INTO write_probe VALUES (1); END""")
        conn.commit()
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda token: activity.record(token, ids["alice"]), [first, second] * 8))
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM write_probe").fetchone()[0] == 1


def test_activity_age_rejects_unconfirmed_timestamps():
    assert activity.age_seconds(None, now=START) is None
    assert activity.age_seconds("invalid", now=START) is None
    assert (
        activity.age_seconds(auth.encode_datetime(START + timedelta(seconds=1)), now=START) is None
    )
    assert (
        activity.age_seconds(auth.encode_datetime(START - timedelta(milliseconds=1)), now=START)
        == 1
    )


def test_activity_snapshot_sanitizes_and_coarsens_timestamps(activity_db):
    _client, clock, ids = activity_db
    old = clock[0] - timedelta(days=1, minutes=23, seconds=17)
    future = clock[0] + timedelta(hours=2)
    with db.connect() as conn:
        conn.execute(
            "UPDATE users SET last_login_at=?, last_seen_at=? WHERE id=?",
            (auth.encode_datetime(future), auth.encode_datetime(old), ids["alice"]),
        )
        conn.execute(
            "UPDATE users SET last_login_at=?, last_seen_at=? WHERE id=?",
            ("invalid", auth.encode_datetime(future), ids["bob"]),
        )
        conn.commit()
        snapshot = activity.snapshot(conn, now=clock[0])
    rows = {row["user_id"]: row for row in snapshot["users"]}
    assert rows[ids["alice"]]["last_login_at"] is None
    assert rows[ids["alice"]]["last_seen_at"] == auth.encode_datetime(
        old.replace(minute=0, second=0, microsecond=0)
    )
    assert rows[ids["bob"]]["last_login_at"] is None
    assert rows[ids["bob"]]["last_seen_at"] is None
    assert snapshot["active_24h"] == 0 and snapshot["active_7d"] == 1
    assert _timestamps(ids["alice"]) == (auth.encode_datetime(future), auth.encode_datetime(old))


def test_login_activity_shares_session_transaction(activity_db):
    _client, clock, ids = activity_db
    with db.connect() as conn:
        token = auth.create_session(conn, ids["alice"], now=clock[0])
        activity.record_login(conn, ids["alice"])
        assert auth.get_session(conn, token, now=clock[0]) is not None
        assert conn.execute(
            "SELECT last_login_at FROM users WHERE id=?", (ids["alice"],)
        ).fetchone()[0] == auth.encode_datetime(clock[0])
        conn.rollback()
    assert _timestamps(ids["alice"]) == (None, None)
    with db.connect() as conn:
        assert auth.get_session(conn, token, now=clock[0]) is None


def test_recoverable_login_activity_failure_does_not_break_login(activity_db):
    client, _clock, ids = activity_db
    with db.connect() as conn:
        conn.execute("""CREATE TRIGGER reject_login_activity BEFORE UPDATE OF last_login_at ON users
                        BEGIN SELECT RAISE(ABORT, 'synthetic activity failure'); END""")
        conn.commit()
    _login(client, "alice")
    assert _timestamps(ids["alice"]) == (None, None)
    assert client.get("/api/auth/me").status_code == 200


def test_concurrent_activity_avoids_redundant_writer_reservations(activity_db, monkeypatch):
    client, clock, ids = activity_db
    _login(client, "alice")
    token = client.cookies.get(SESSION_COOKIE_NAME)
    clock[0] += timedelta(seconds=600)
    trace = []
    original_connect = db.connect

    def traced_connect(*args, **kwargs):
        conn = original_connect(*args, **kwargs)
        conn.set_trace_callback(trace.append)
        return conn

    monkeypatch.setattr(db, "connect", traced_connect)
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: activity.record(token, ids["alice"]), range(128)))
    assert sum(stmt.strip() == "BEGIN IMMEDIATE" for stmt in trace) == 1
    assert sum("UPDATE users SET last_seen_at" in stmt for stmt in trace) == 1
    assert _timestamps(ids["alice"])[1] == auth.encode_datetime(clock[0])


def test_expected_sqlite_contention_is_not_a_warning(activity_db, caplog):
    client, clock, ids = activity_db
    _login(client, "alice")
    token = client.cookies.get(SESSION_COOKIE_NAME)
    clock[0] += timedelta(seconds=600)
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        with caplog.at_level(logging.DEBUG, logger=activity.__name__):
            assert activity.record(token, ids["alice"]) is None
        conn.rollback()
    records = [r for r in caplog.records if r.name == activity.__name__]
    assert records and all(r.levelno < logging.WARNING and not r.exc_info for r in records)
