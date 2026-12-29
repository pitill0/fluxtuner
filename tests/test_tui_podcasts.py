# SPDX-License-Identifier: MIT
"""Real Textual, synthetic SQLite and a controlled native-player boundary."""

from __future__ import annotations

import asyncio
from contextlib import closing
from threading import Event, get_ident
from unittest.mock import Mock

from textual.widgets import Button, DataTable, Input

from fluxtuner import tui, tui_podcasts
from fluxtuner.core import db, podcast_store
from fluxtuner.core.local_audio import LocalTrack
from fluxtuner.core.local_queue import LocalQueue
from fluxtuner.core.podcast_rss import PodcastEpisode, PodcastFeed
from fluxtuner.network.podcast_feed import PodcastSnapshot
from fluxtuner.players.capabilities import PlayerCapabilities
from fluxtuner.players.mpv import MpvController
from fluxtuner.tui_podcast_transport import PodcastTransportPanel
from fluxtuner.tui_podcasts import PodcastPanel

URL = "https://feed.example/rss"
MEDIA = "https://media.example/episode.mp3"


def snapshot():
    return PodcastSnapshot(
        URL,
        PodcastFeed(
            "[bold]Podcast",
            (PodcastEpisode("guid:one", "one", "[bold]Episode", MEDIA, "audio/mpeg", None, 100),),
            0,
        ),
        '"one"',
    )


def setup_app(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_FILE", tmp_path / "podcasts.db")
    db.init_db()
    with closing(db.connect()) as conn:
        profile = int(conn.execute("SELECT id FROM profiles WHERE name = 'default'").fetchone()[0])
    player = Mock(spec=MpvController)
    player.capabilities.return_value = PlayerCapabilities(
        general_purpose=True,
        supports_local_audio=True,
        supports_local_seek=True,
        supports_pause=True,
        supports_volume=True,
        supports_mute=True,
    )
    player.is_playing.return_value = False
    player.get_state.return_value = {
        "playing": True,
        "position": 1.0,
        "duration": 100.0,
        "seekable": True,
        "paused": False,
    }
    player.play_podcast.side_effect = lambda *_a, **_kw: setattr(
        player.is_playing, "return_value", True
    )
    player.stop.side_effect = lambda: setattr(player.is_playing, "return_value", False)
    monkeypatch.setattr(tui, "create_player", lambda _: player)
    monkeypatch.setattr(tui, "selected_player_name", lambda _: "mpv")
    monkeypatch.setattr(tui, "resolve_effective_profile_name", lambda: "default")
    monkeypatch.setattr(tui, "get_playback_state", dict)
    monkeypatch.setattr(tui, "save_playback_state", Mock())
    monkeypatch.setattr(tui, "apply_theme_runtime", lambda *_: None)
    monkeypatch.setattr(tui, "add_history", Mock())
    monkeypatch.setattr(tui, "DataUsageTracker", Mock(return_value=Mock()))
    monkeypatch.setattr(tui.FluxTunerTUI, "_custom_station_profile_id", lambda _: profile)
    monkeypatch.setattr(tui.FluxTunerTUI, "_maybe_fetch_metadata", lambda _: None)
    monkeypatch.setattr(tui.FluxTunerTUI, "station_supported", lambda *_: True)
    return player, profile


def seed(profile, progress=0):
    with closing(db.connect()) as conn, conn:
        sub = podcast_store.follow(conn, profile, snapshot())
        item = podcast_store.list_episodes(conn, profile, sub)[0]["id"]
        if progress:
            token, _ = podcast_store.begin_session(conn, profile, item)
            assert podcast_store.save_progress(conn, profile, item, token, progress, finish=True)
        return sub, item


def test_textual_podcast_follow_seek_transitions_and_stop(tmp_path, monkeypatch):
    player, profile = setup_app(tmp_path, monkeypatch)
    owner = get_ident()
    calls = []

    def fetch(url, **kwargs):
        calls.append((url, get_ident(), kwargs))
        return PodcastSnapshot(URL, None) if kwargs.get("etag") else snapshot()

    def probe(url):
        assert get_ident() != owner
        assert url == MEDIA
        return "mp3"

    monkeypatch.setattr(tui_podcasts, "fetch_podcast_feed", fetch)
    monkeypatch.setattr(tui_podcasts, "probe_podcast_media", probe)

    async def scenario():
        app = tui.FluxTunerTUI()
        async with app.run_test(size=(120, 40)) as pilot:
            app._playback_timer.stop()
            app.action_open_podcasts()
            await pilot.pause()
            panel = app.query_one(PodcastPanel)
            table = panel.query_one(DataTable)
            assert panel.display and not app.query_one("#stations", DataTable).display
            panel.query_one(Input).value = URL
            await pilot.pause()
            panel.preview()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert calls[0][0] == URL and calls[0][1] != owner
            assert not panel.query_one("#podcast-follow", Button).disabled
            panel.follow()
            await pilot.pause()
            assert table.row_count == 1
            row = panel._selected()
            assert row is not None
            sub, item = row["subscription_id"], row["id"]
            assert "[bold]Episode" in str(table.get_row(str(item))[0])
            panel.toggle_listened()
            assert panel._selected()["listened"]
            panel.toggle_listened()
            panel.refresh_feed()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert calls[-1][2]["etag"] == '"one"'
            with closing(db.connect()) as conn, conn:
                token, _ = podcast_store.begin_session(conn, profile, item)
                assert podcast_store.save_progress(conn, profile, item, token, 45, finish=True)
            panel.reload_episodes()
            panel.activate_cursor()
            await app.workers.wait_for_complete()
            await pilot.pause()
            player.play_podcast.assert_called_once_with(MEDIA, demuxer="mp3")
            assert app._podcast_playback.session is not None
            assert app.query_one(PodcastTransportPanel).display
            await pilot.pause()
            for name in ("backward", "pause", "forward", "restart"):
                button = app.query_one(f"#podcast-{name}", Button)
                assert button.region.height == 1 and button.region.width >= len(str(button.label))
            assert not app.query_one("#record", Button).display
            app._playback_tick()
            player.seek_podcast.assert_called_once_with(45.0)
            app._playback_tick()
            assert app._podcast_playback.session.resume_floor == 45
            app.podcast_forward()
            assert player.seek_podcast.call_args.args == (11.0,)
            player.get_state.return_value["position"] = 11.0
            app._playback_tick()
            assert app._podcast_playback.session.resume_floor is None
            app.podcast_pause()
            player.toggle_pause.assert_called_once_with()
            app.action_close_local_library()
            await pilot.pause()
            assert not panel.display and app._podcast_playback.session is not None
            assert app.query_one(PodcastTransportPanel).display
            app.stop_playback()
            assert app._podcast_playback.session is None
            assert not app.query_one(PodcastTransportPanel).display
            with closing(db.connect()) as conn:
                assert podcast_store.list_episodes(conn, profile, sub)[0]["position_seconds"] == 11
                assert (
                    conn.execute(
                        "SELECT COUNT(*) FROM podcast_progress WHERE session_id IS NOT NULL"
                    ).fetchone()[0]
                    == 0
                )
            # Valid source changes consume the current podcast owner first.
            assert app.start_podcast(profile, item, MEDIA, "mp3", False)
            assert app.play_station({"name": "Radio", "url": "https://radio.example/live"})
            assert app._podcast_playback.session is None
            player.play.assert_called_once_with("https://radio.example/live")
            audio = tmp_path / "track.mp3"
            audio.write_bytes(b"MP3 fixture")
            queue = LocalQueue.start(tmp_path, (LocalTrack(audio, "Track"),), 0)
            assert app.start_podcast(profile, item, MEDIA, "mp3", False)
            assert app.play_local_queue(queue)
            assert app._podcast_playback.session is None
            assert app._local_playback.session is not None
            assert app.start_podcast(profile, item, MEDIA, "mp3", False)
            assert app._local_playback.session is None
            assert app._podcast_playback.session is not None
            player.get_state.return_value.update(position=99.0, duration=100.0, eof=False)
            app._playback_tick()  # initial resume command, not a confirmed sample
            app._playback_tick()  # real observed position
            player.get_state.return_value["eof"] = True
            app._playback_tick()
            assert app._podcast_playback.session is None
            with closing(db.connect()) as conn:
                assert podcast_store.list_episodes(conn, profile, sub)[0]["listened"]
            player.get_state.return_value.update(position=1.0, duration=None, eof=True)
            assert app.start_podcast(profile, item, MEDIA, "mp3", True)
            # Explicitly reset the listened flag for the unknown-duration case.
            with closing(db.connect()) as conn, conn:
                podcast_store.set_listened(conn, profile, item, False)
            app._playback_tick()
            assert app._podcast_playback.session is None
            with closing(db.connect()) as conn:
                assert not podcast_store.list_episodes(conn, profile, sub)[0]["listened"]
        with closing(db.connect()) as conn:
            assert (
                conn.execute(
                    "SELECT COUNT(*) FROM podcast_progress WHERE session_id IS NOT NULL"
                ).fetchone()[0]
                == 0
            )

    asyncio.run(scenario())


def test_pending_probe_does_not_override_stop_or_start_second_worker(tmp_path, monkeypatch):
    player, profile = setup_app(tmp_path, monkeypatch)
    seed(profile)
    started, release = Event(), Event()
    calls = []

    def probe(url):
        calls.append(url)
        started.set()
        assert release.wait(5)
        return "mp3"

    monkeypatch.setattr(tui_podcasts, "probe_podcast_media", probe)

    async def scenario():
        app = tui.FluxTunerTUI()
        async with app.run_test(size=(120, 40)) as pilot:
            app._playback_timer.stop()
            app.action_open_podcasts()
            await pilot.pause()
            panel = app.query_one(PodcastPanel)
            panel.activate_cursor()
            try:
                assert await asyncio.to_thread(started.wait, 3)
                panel.activate_cursor()
                app.stop_playback()
                await pilot.pause()
                assert calls == [MEDIA]
            finally:
                release.set()
            await app.workers.wait_for_complete()
            await pilot.pause()
            player.play_podcast.assert_not_called()
            assert app._podcast_playback.session is None

    asyncio.run(scenario())
