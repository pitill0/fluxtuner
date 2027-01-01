# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
from __future__ import annotations

import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier

import pytest

from fluxtuner.core import db, podcast_store
from fluxtuner.core.podcast_rss import PodcastEpisode, PodcastFeed
from fluxtuner.network.podcast_feed import PodcastSnapshot
from fluxtuner.web import auth
from fluxtuner.web import podcast_playback as web

NOW = datetime(2026, 12, 29, tzinfo=UTC)
URL = "https://media.example/audio.mp3"


def seed(conn):
    user = db.get_or_create_user(conn, "pod-web")
    profile = db.get_or_create_profile(conn, "first", user_id=user)
    other = db.get_or_create_profile(conn, "second", user_id=user)
    outsider = db.get_or_create_user(conn, "pod-other")
    own = auth.create_session(conn, user, now=NOW)
    second = auth.create_session(conn, user, now=NOW)
    foreign = auth.create_session(conn, outsider, now=NOW)
    episode = PodcastEpisode("guid:episode", "episode", "Episode", URL, "audio/mpeg", None, 100)
    feed = PodcastSnapshot("https://feed.example/rss", PodcastFeed("Podcast", (episode,), 0))
    sub = podcast_store.follow(conn, profile, feed)
    item = podcast_store.list_episodes(conn, profile, sub)[0]["id"]
    token, _ = podcast_store.begin_session(conn, profile, item)
    assert podcast_store.save_progress(conn, profile, item, token, 60, finish=True)
    conn.commit()
    return profile, other, item, own, second, foreign


@pytest.fixture
def library(tmp_path):
    path = tmp_path / "podcasts.db"
    db.init_db(path)
    with closing(db.connect(path)) as conn:
        data = seed(conn)
    return path, data


def start(conn, data, **kwargs):
    profile, _, item, own, *_ = data
    prepared = web.prepare_play(conn, own, profile, item, now=NOW)
    return web.start_after_probe(conn, own, prepared, now=NOW, **kwargs)["token"]


def event(sequence, kind="sample", position=0, duration=100, seekable=True):
    return dict(
        sequence=sequence, kind=kind, position=position, duration=duration, seekable=seekable
    )


def send(conn, data, token, payload, seconds=0):
    return web.apply_event(
        conn, data[3], data[0], token, payload, now=NOW + timedelta(seconds=seconds)
    )


def progress(conn, data):
    return conn.execute(
        "SELECT position_seconds, listened, session_id FROM podcast_progress "
        "WHERE profile_id=? AND episode_id=?",
        (data[0], data[2]),
    ).fetchone()


def test_reopen_and_reordered_samples_preserve_floor(library):
    path, data = library
    with closing(db.connect(path)) as conn:
        token = start(conn, data)
        ready = event(1, "ready", 0)
        assert send(conn, data, token, ready)["seek_to"] == 60
    with closing(db.connect(path)) as conn:
        retry = send(conn, data, token, ready, 1)
        assert retry["replayed"] and retry["seek_to"] == 60
        assert send(conn, data, token, event(2, position=5), 2)["position"] == 60
        assert progress(conn, data)[0] == 60
        with pytest.raises(web.PlaybackConflict):
            send(conn, data, token, event(1, position=2), 3)
        with pytest.raises(web.PlaybackConflict):
            send(conn, data, token, event(2, position=99), 3)
        with pytest.raises(web.PlaybackConflict):
            send(conn, data, token, event(4, position=99), 3)
        assert send(conn, data, token, event(3, "pause", 6), 4)["position"] == 60
        assert send(conn, data, token, event(4, "stop", 7), 5)["closed"]
        assert tuple(progress(conn, data)) == (60, 0, None)
        assert send(conn, data, token, event(4, "stop", 7), 6)["replayed"]
        with pytest.raises(web.PlaybackConflict):
            send(conn, data, token, event(5, position=90), 7)


def test_manual_seek_confirmation_and_supersession(library):
    path, data = library
    with closing(db.connect(path)) as conn:
        token = start(conn, data)
        send(conn, data, token, event(1, "ready"))
        assert (
            send(conn, data, token, {"sequence": 2, "kind": "seek", "target": 20})["seek_to"] == 20
        )
        send(conn, data, token, {"sequence": 3, "kind": "seek", "target": 10})
        with pytest.raises(web.PlaybackConflict):
            send(
                conn,
                data,
                token,
                dict(sequence=4, kind="seek_result", command_sequence=2, outcome="accepted"),
            )
        ack = dict(sequence=4, kind="seek_result", command_sequence=3, outcome="accepted")
        assert send(conn, data, token, ack)["position"] == 60
        assert send(conn, data, token, event(5, position=30))["position"] == 60
        assert send(conn, data, token, event(6, "pause", 11))["position"] == 11
        assert progress(conn, data)[0] == 11


@pytest.mark.parametrize(
    "kind,position,duration,expected",
    [
        ("ended", 99, 100, True),
        ("ended", 15, 100, False),
        ("ended", 99, None, False),
        ("interrupted", 99, 100, False),
        ("ended", None, 100, False),
    ],
)
def test_terminal_observation(library, kind, position, duration, expected):
    path, data = library
    with closing(db.connect(path)) as conn:
        token = start(conn, data, restart=True)
        reply = send(conn, data, token, event(1, kind, position, duration))
        assert reply["closed"] and reply["completed"] is expected
        assert progress(conn, data)[1] == int(expected)
        assert progress(conn, data)[2] is None


def test_auth_profile_token_and_invalid_destination(library):
    path, data = library
    profile, other, item, own, second, foreign = data
    with closing(db.connect(path)) as conn:
        token = start(conn, data)
        for cookie, pid, error in (
            (foreign, profile, web.PlaybackUnauthorized),
            (own, other, web.PlaybackConflict),
            (second, profile, web.PlaybackConflict),
            (None, profile, web.PlaybackUnauthorized),
        ):
            with pytest.raises(error):
                web.apply_event(conn, cookie, pid, token, event(1), now=NOW)
        prepared = web.prepare_play(conn, own, profile, item, now=NOW)
        with pytest.raises(ValueError):
            web.start_after_probe(
                conn, own, replace(prepared, url="https://other.example/changed"), now=NOW
            )
        assert progress(conn, data)[2] == token
        replacement = web.start_after_probe(
            conn, second, web.prepare_play(conn, second, profile, item, now=NOW), now=NOW
        )["token"]
        assert replacement != token
        with pytest.raises(web.PlaybackConflict):
            send(conn, data, token, event(1))
        assert progress(conn, data)[2] == replacement
        auth.revoke_session(conn, second, now=NOW)
        conn.commit()
        assert progress(conn, data)[2] is None
        assert conn.execute("SELECT COUNT(*) FROM web_podcast_sessions").fetchone()[0] == 0
        with pytest.raises(web.PlaybackUnauthorized):
            web.apply_event(conn, second, profile, replacement, event(1), now=NOW)


@pytest.mark.parametrize("seconds", [web.IDLE_SECONDS, -1])
def test_expiry_prunes_only_old_owner(library, seconds):
    path, data = library
    with closing(db.connect(path)) as conn:
        token = start(conn, data)
        with pytest.raises(web.PlaybackConflict):
            send(conn, data, token, event(1), seconds)
        new, _ = podcast_store.begin_session(conn, data[0], data[2])
        conn.commit()
        web.prune_owned(conn, data[3], data[0], now=NOW + timedelta(seconds=seconds))
        assert progress(conn, data)[2] == new
        assert conn.execute("SELECT COUNT(*) FROM web_podcast_sessions").fetchone()[0] == 0


def test_concurrent_exact_retry_one_mutation(library):
    path, data = library
    with closing(db.connect(path)) as conn:
        token = start(conn, data, restart=True)
    barrier = Barrier(2)

    def submit():
        with closing(db.connect(path)) as conn:
            barrier.wait(timeout=5)
            return send(conn, data, token, event(1, "pause", 30))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(submit), pool.submit(submit)]
        assert sorted(f.result(timeout=10)["replayed"] for f in results) == [False, True]
    with closing(db.connect(path)) as conn:
        assert progress(conn, data)[0] == 30


@pytest.mark.parametrize(
    "field,value",
    [
        ("position", True),
        ("position", float("nan")),
        ("position", float("inf")),
        ("position", -1),
        ("position", 10**400),
        ("duration", "100"),
        ("seekable", 1),
        ("sequence", True),
        ("sequence", 2**53),
        ("listened", True),
    ],
)
def test_invalid_event_rejected_without_mutation(library, field, value):
    path, data = library
    with closing(db.connect(path)) as conn:
        token = start(conn, data)
        payload = event(1)
        payload[field] = value
        with pytest.raises(ValueError):
            send(conn, data, token, payload)
        assert conn.execute("SELECT last_seq FROM web_podcast_sessions").fetchone()[0] == 0
        assert tuple(progress(conn, data)) == (60, 0, token)


def _legacy_rows(conn):
    return {
        table: [tuple(row) for row in conn.execute(f'SELECT * FROM "{table}" ORDER BY rowid')]
        for table in sorted(
            db.table_names(conn)
            - {
                "web_podcast_sessions",
                "web_podcast_previews",
                "web_podcast_network_limits",
                "web_community_stats_opt_outs",
                "web_public_catalog_stations",
            }
        )
    }


@pytest.fixture
def schema16(tmp_path):
    path = tmp_path / "schema16.db"
    supplied = os.getenv("FLUXTUNER_PODCAST_SCHEMA16_FIXTURE")
    if supplied:
        shutil.copyfile(Path(supplied), path)
    else:
        db.init_db(path)
        with closing(db.connect(path)) as conn, conn:
            seed(conn)
            conn.execute("DROP TRIGGER web_podcast_session_revoke")
            conn.execute("DROP TRIGGER web_podcast_preview_revoke")
            conn.execute("DROP TABLE web_podcast_sessions")
            conn.execute("DROP TABLE web_podcast_previews")
            conn.execute("DROP TABLE web_podcast_network_limits")
            conn.execute("DROP TABLE web_community_stats_opt_outs")
            conn.execute("DROP TABLE web_public_catalog_stations")
            conn.execute("PRAGMA user_version=16")
    return path


def test_schema16_additive_concurrent_migration(schema16, tmp_path):
    with closing(db.connect(schema16)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 16
        assert "web_podcast_sessions" not in db.table_names(conn)
        original = _legacy_rows(conn)
        assert original["podcast_progress"] and original["web_sessions"]
    barrier = Barrier(2)

    def migrate():
        barrier.wait(timeout=5)
        db.init_db(schema16)

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(migrate), pool.submit(migrate)]
        for job in jobs:
            job.result(timeout=10)
    fresh = tmp_path / "fresh.db"
    db.init_db(fresh)
    with closing(db.connect(schema16)) as conn, closing(db.connect(fresh)) as other:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 18
        assert _legacy_rows(conn) == original
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        sql = (
            "SELECT type,name,sql FROM sqlite_master WHERE name LIKE '%web_podcast_%' ORDER BY name"
        )
        assert [tuple(r) for r in conn.execute(sql)] == [tuple(r) for r in other.execute(sql)]


def test_schema16_ddl_rollback(schema16, monkeypatch):
    original = db._create_web_podcast_session_schema

    def fail(conn):
        original(conn)
        raise RuntimeError("injected migration failure")

    monkeypatch.setattr(db, "_create_web_podcast_session_schema", fail)
    with pytest.raises(RuntimeError, match="injected"):
        db.init_db(schema16)
    with closing(db.connect(schema16)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 16
        assert "web_podcast_sessions" not in db.table_names(conn)
        assert not conn.execute(
            "SELECT name FROM sqlite_master WHERE name LIKE '%web_podcast_%'"
        ).fetchall()
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_slow_probe_cannot_replace_newer_generation(library):
    path, data = library
    profile, _, item, own, second, _ = data
    with closing(db.connect(path)) as first, closing(db.connect(path)) as other:
        slow = web.prepare_play(first, own, profile, item, now=NOW)
        newer = web.prepare_play(other, second, profile, item, now=NOW)
        token = web.start_after_probe(other, second, newer, now=NOW)["token"]
        with pytest.raises(web.PlaybackConflict, match="superseded"):
            web.start_after_probe(first, own, slow, now=NOW)
        web.apply_event(other, second, profile, token, event(1, "stop", 12), now=NOW)
        # Even after stop the closed Web generation prevents an ABA replacement.
        with pytest.raises(web.PlaybackConflict, match="superseded"):
            web.start_after_probe(first, own, slow, now=NOW)
        assert progress(first, data)[2] is None


def test_revocation_and_cleanup_preserve_native_owner(library):
    path, data = library
    with closing(db.connect(path)) as conn:
        start(conn, data)
        native, _ = podcast_store.begin_session(conn, data[0], data[2])
        conn.commit()
        auth.revoke_session(conn, data[3], now=NOW)
        conn.commit()
        assert progress(conn, data)[2] == native
        assert conn.execute("SELECT COUNT(*) FROM web_podcast_sessions").fetchone()[0] == 0


def test_expired_preparation_and_disabled_user(library):
    path, data = library
    with closing(db.connect(path)) as conn:
        prepared = web.prepare_play(conn, data[3], data[0], data[2], now=NOW)
        with pytest.raises(web.PlaybackConflict):
            web.start_after_probe(conn, data[3], prepared, now=NOW + timedelta(seconds=120))
        token = web.start_after_probe(conn, data[3], prepared, now=NOW)["token"]
        conn.execute(
            "UPDATE users SET is_active=0, approval_status='disabled' "
            "WHERE id=(SELECT user_id FROM profiles WHERE id=?)",
            (data[0],),
        )
        conn.commit()
        with pytest.raises(web.PlaybackUnauthorized):
            send(conn, data, token, event(1))
        assert conn.execute("SELECT last_seq FROM web_podcast_sessions").fetchone()[0] == 0
