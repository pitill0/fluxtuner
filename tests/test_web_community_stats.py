# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Account-wide public statistics participation; personal history is independent."""

from fastapi.testclient import TestClient
from test_web_public_stats_api import create_user, csrf_headers, login, make_client, station_payload

from fluxtuner.core import db

PATH = "/api/auth/community-stats"


def test_community_stats_preference(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    alice, bob = create_user("alice"), create_user("bob")
    assert client.get(PATH).status_code == 401
    assert client.put(PATH, json={"enabled": False}).status_code == 401
    csrf = login(client, "alice")
    headers = csrf_headers(csrf)
    assert client.get(PATH).json() == {"enabled": True}
    assert client.put(PATH, json={"enabled": False}).status_code == 403
    assert client.put(PATH, json={"enabled": "false"}, headers=headers).status_code == 422
    assert (
        client.put(PATH, json={"enabled": False, "user_id": bob}, headers=headers).status_code
        == 422
    )
    station = station_payload("Radio", "https://example.com/stream")
    assert client.post("/api/history", json=station, headers=headers).status_code == 200
    assert client.get("/api/public/stats").json()["totals"]["plays"] == 1
    assert client.put(PATH, json={"enabled": False}, headers=headers).json() == {"enabled": False}
    assert client.get(PATH).json() == {"enabled": False}
    assert client.get("/api/public/stats").json()["totals"]["plays"] == 0
    assert client.post("/api/history", json=station, headers=headers).status_code == 200
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM web_public_play_contributions").fetchone()[0] == 0
        assert conn.execute("SELECT SUM(play_count) FROM history_entries").fetchone()[0] == 2
        assert (
            conn.execute("SELECT user_id FROM web_community_stats_opt_outs").fetchone()[0] == alice
        )
    # Separate sessions, separate preferences; no change to other accounts.
    other = TestClient(client.app)
    login(other, "bob")
    assert other.get(PATH).json() == {"enabled": True}
    second = TestClient(client.app)
    login(second, "alice")
    assert second.get(PATH).json() == {"enabled": False}
    assert client.put(PATH, json={"enabled": True}, headers=headers).json() == {"enabled": True}
    assert client.get("/api/public/stats").json()["totals"]["plays"] == 0
    assert client.post("/api/history", json=station, headers=headers).status_code == 200
    assert client.get("/api/public/stats").json()["totals"]["plays"] == 1


def test_migration_17_preserves_account_and_enables_by_default(tmp_path):
    path = tmp_path / "migration.db"
    db.init_db(path)
    with db.connect(path) as conn:
        user = db.get_or_create_user(conn, "legacy", password_hash="fixture")
        conn.execute("DROP TABLE web_community_stats_opt_outs")
        conn.execute("DROP TABLE web_public_catalog_stations")
        conn.execute("PRAGMA user_version=17")
        conn.commit()
    db.init_db(path)
    with db.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 18
        assert conn.execute("SELECT id FROM users WHERE username='legacy'").fetchone()[0] == user
        assert conn.execute("SELECT COUNT(*) FROM web_community_stats_opt_outs").fetchone()[0] == 0
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
