# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""PUBLIC-M2/M3: sparse community statistics, consent and counter scope."""

from datetime import UTC, datetime, timedelta

from test_web_public_stats_api import create_user, make_client

from fluxtuner.core import db
from fluxtuner.core.public_station_visibility import set_station_publication


def test_public_overview_and_counter_scope(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    users = [create_user(name) for name in ("alice", "bob", "carol", "disabled")]
    yesterday = datetime.now(UTC).date() - timedelta(days=1)
    with db.connect() as conn:
        stations = []
        for index, user in enumerate(users):
            profile = db.ensure_default_profile(conn, user_id=user)
            record = {"name": f"Station {index}", "url": f"https://example.com/{index}"}
            db.add_favorite_record(conn, record, profile_id=profile)
            sid = int(
                conn.execute(
                    "SELECT id FROM stations WHERE station_key=?", (record["url"],)
                ).fetchone()[0]
            )
            stations.append(sid)
            conn.execute(
                "INSERT INTO playlists(profile_id,name,created_at,updated_at) VALUES (?,?,?,?)",
                (profile, f"List {index}", db.utc_now(), db.utc_now()),
            )
            if index in (0, 3):
                set_station_publication(
                    conn, user_id=user, profile_id=profile, station_id=sid, published=True
                )
            for day in (
                yesterday,
                yesterday - timedelta(days=6),
                yesterday + timedelta(days=1),
                yesterday - timedelta(days=7),
            ):
                conn.execute(
                    "INSERT INTO web_public_play_contributions VALUES (?,?,?,?,?)",
                    (user, sid, day.isoformat(), 1, db.utc_now()),
                )
        db.set_user_approval_status(conn, users[3], db.APPROVAL_DISABLED)
        conn.commit()
    stats = client.get("/api/public/stats").json()
    assert stats["totals"]["favorites"] == 3
    assert stats["totals"]["playlists"] == 3
    assert stats["top_stations"] == []
    response = client.get("/api/public/overview")
    assert response.status_code == 200
    assert response.json() == {
        "community_picks": [{"name": "Station 0"}],
        "week": {"plays": 6, "stations": 3, "active_days": 2},
    }
    assert "example.com" not in response.text
    assert "Station 1" not in response.text and "Station 3" not in response.text
    with db.connect() as conn:
        set_station_publication(
            conn,
            user_id=users[0],
            profile_id=db.ensure_default_profile(conn, user_id=users[0]),
            station_id=stations[0],
            published=False,
        )
        db.set_user_approval_status(conn, users[2], db.APPROVAL_DISABLED)
        conn.commit()
    assert client.get("/api/public/overview").json() == {"community_picks": [], "week": None}
    assert client.get("/api/public/stats").json()["totals"]["favorites"] == 2
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM favorites").fetchone()[0] == 4
        assert conn.execute("SELECT COUNT(*) FROM playlists").fetchone()[0] == 4
        db.set_user_approval_status(conn, users[2], db.APPROVAL_APPROVED)
        conn.commit()
    assert client.get("/api/public/stats").json()["totals"]["playlists"] == 3
