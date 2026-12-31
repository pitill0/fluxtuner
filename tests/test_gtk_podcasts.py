from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from fluxtuner.core import db, podcast_rss, podcast_store
from fluxtuner.core.podcast_playback import PodcastSession, completed_episode
from fluxtuner.core.podcast_status import request_reason
from fluxtuner.gui.gtk_podcasts import GtkPodcasts
from fluxtuner.network.podcast_discovery import SearchHit, SearchResult, SearchStatus
from fluxtuner.network.podcast_feed import PodcastSnapshot
from fluxtuner.players.base import LocalIPCTimeout, PlayerError


@pytest.mark.parametrize(
    ("position", "duration", "expected"),
    [
        (10, 100, False),
        (98, 100, True),
        (99, 100, True),
        (0, 0, False),
        (100, None, False),
        (None, 100, False),
    ],
)
def test_eof_requires_confirmed_completion(position, duration, expected):
    assert completed_episode(position, duration) is expected


def panel():
    parent = SimpleNamespace(
        profile_name="default",
        _shutdown_controller=SimpleNamespace(shutting_down=False),
        status_label=Mock(),
        play_button=Mock(),
        on_stop_clicked=Mock(),
        _render_player_state=Mock(),
    )
    control = GtkPodcasts(parent, Mock(), Mock(), Mock())
    control.profile_name = "default"
    control.transport = Mock()
    control._sync_buttons = Mock()
    control._render_transport = Mock()
    return control


def test_cancelled_worker_never_applies_result():
    control = panel()
    control.dialog = Mock()
    control.status = Mock()
    control.busy = True
    control.generation = 1
    control.cancel_pending()
    apply = Mock()
    assert control._complete(1, apply, "result", None) is False
    apply.assert_not_called()
    assert not control.busy


def test_worker_runtime_error_is_reported_without_committing():
    control = panel()
    control.dialog = Mock()
    control.status = Mock()
    action = Mock(side_effect=RuntimeError("private detail"))
    done = Mock()
    control._worker(0, action, done)
    callback, generation, callback_done, result, error = control.glib.idle_add.call_args.args
    assert error == "RuntimeError"
    callback(generation, callback_done, result, error)
    done.assert_not_called()
    assert "private detail" not in control.status.set_text.call_args.args[0]


def test_early_eof_preserves_progress_and_does_not_mark_listened(tmp_path, monkeypatch):
    path = tmp_path / "podcasts.db"
    monkeypatch.setattr(db, "DB_FILE", path)
    db.init_db(path)
    control = panel()
    feed = podcast_rss.parse_podcast_feed(
        [
            b'<rss><channel><title>Test</title><item><guid>a</guid><enclosure url="https://media.example/a" type="audio/mpeg"/></item></channel></rss>'
        ]
    )
    with db.connect(path) as conn:
        profile = db.ensure_default_profile(conn)
        sub = podcast_store.follow(conn, profile, PodcastSnapshot("https://feed.example/rss", feed))
        episode = podcast_store.list_episodes(conn, profile, sub)[0]["id"]
        token, _ = podcast_store.begin_session(conn, profile, episode)
    control.playback.session = PodcastSession(profile, episode, "Test", token, 0, None)
    control.player.get_state.return_value = {
        "playing": True,
        "position": 12.0,
        "duration": 100.0,
        "eof": True,
    }
    assert not control.poll()
    assert not control.active
    with db.connect(path) as conn:
        row = podcast_store.list_episodes(conn, profile, sub)[0]
        assert row["position_seconds"] == 12
        assert not row["listened"]
    control.parent.on_stop_clicked.assert_called_once()


def test_poll_allows_one_read_timeout_without_retrying_mutations():
    control = panel()
    control.playback.session = PodcastSession(1, 2, "Test", "token", 10, None)
    control.player.get_state.side_effect = LocalIPCTimeout("fixture")
    control.playback.persist = Mock(return_value=True)
    assert control.poll()
    assert control.player.get_state.call_count == 1
    assert not control.poll()
    assert control.player.get_state.call_count == 2
    assert not control.active


def test_native_podcast_widgets_open_and_close_without_changing_source(tmp_path, monkeypatch):
    from test_gtk_orchestration import window

    if not hasattr(window.Gtk, "init_check"):
        pytest.skip("Real GTK bindings are required for podcast widgets")
    from gi.repository import Gio, Gtk

    from fluxtuner.players.mpv import MpvController

    monkeypatch.delenv("FLUXTUNER_PODCAST_DISCOVERY_APPLE", raising=False)
    path = tmp_path / "podcasts.db"
    monkeypatch.setattr(db, "DB_FILE", path)
    db.init_db(path)
    app = Gtk.Application(
        application_id="io.github.pitill0.Fluxtuner.PodcastContract",
        flags=Gio.ApplicationFlags.NON_UNIQUE,
    )
    app.register(None)
    player = MpvController()
    monkeypatch.setattr(window, "selected_player_name", lambda _name: "mpv")
    monkeypatch.setattr(window, "create_player", lambda _name: player)
    monkeypatch.setattr(window, "resolve_effective_profile_name", lambda: "default")
    monkeypatch.setattr(window.RippingController, "probe_availability", lambda self: None)
    actual = window.MainWindow(app)
    try:
        from fluxtuner.core.native_navigation import Library
        from fluxtuner.gui.gtk_local_library import LocalLibraryDialog

        stack = actual.library_stack
        assert actual.library_switcher.has_css_class("library-navigation")
        assert stack.is_ancestor(actual.library_workspace)
        assert not actual.now_playing_label.is_ancestor(actual.library_workspace)

        def checked_tab():
            # StackSwitcher owns its button content; get_label() may be None.
            # Match the visual button order to the public Stack page model.
            pages = stack.get_pages()
            buttons = []
            child = actual.library_switcher.get_first_child()
            while child is not None:
                if isinstance(child, Gtk.ToggleButton):
                    buttons.append(child)
                child = child.get_next_sibling()
            assert len(buttons) == pages.get_n_items()
            checked = []
            for index, button in enumerate(buttons):
                active = button.get_active()
                assert active == bool(button.get_state_flags() & Gtk.StateFlags.CHECKED)
                assert active == pages.is_selected(index)
                if active:
                    checked.append(pages.get_item(index).get_name())
            return checked

        assert checked_tab() == ["radio"]
        assert stack.get_visible_child_name() == "radio"
        assert stack.get_child_by_name("music") is actual._music_page
        assert stack.get_child_by_name("podcasts") is actual._podcast_page
        assert not actual.now_playing_label.is_ancestor(stack)
        radio_page = stack.get_child_by_name("radio")
        assert actual.search_entry.is_ancestor(radio_page)
        monkeypatch.setattr(window, "get_local_audio_directory", lambda _profile: tmp_path)
        monkeypatch.setattr(LocalLibraryDialog, "scan", Mock())
        stop = Mock()
        monkeypatch.setattr(player, "stop", stop)
        actual.selected_station = {"name": "Radio", "url": "https://example.org/radio"}
        actual._update_record_button()
        assert actual.record_button.get_visible()
        stack.set_visible_child_name("music")
        assert checked_tab() == ["music"]
        music = actual._local_library_dialog
        assert music.dialog is None and music.content.get_parent() is actual._music_page
        assert not actual.local_transport.get_visible()
        assert not actual.record_button.get_visible()
        stack.set_visible_child_name("podcasts")
        assert checked_tab() == ["podcasts"]
        panel = actual._podcasts
        assert panel is not None and panel.dialog is not None
        assert isinstance(panel.dialog, Gtk.Box)
        assert panel.dialog.get_parent() is actual._podcast_page
        assert panel.add_expander.get_expanded()
        assert not actual.record_button.get_visible()
        assert actual._visible_library is Library.PODCASTS
        generation = panel.generation
        content = panel.dialog
        stack.set_visible_child_name("radio")
        stack.set_visible_child_name("music")
        assert actual._local_library_dialog is music
        stack.set_visible_child_name("podcasts")
        assert panel.dialog is content and panel.generation == generation
        stop.assert_not_called()
        from fluxtuner.core.local_audio import LocalTrack

        track = LocalTrack(tmp_path / "example.mp3", "Example")
        actual.current_local_track = track
        actual._sync_local_transport({"playing": True, "duration": 100, "position": 12})
        assert actual.local_transport.get_visible()
        stack.set_visible_child_name("radio")
        assert actual.current_local_track is track and actual.local_transport.get_visible()
        assert not actual.record_button.get_visible()
        stack.set_visible_child_name("podcasts")
        assert actual.current_local_track is track and actual.local_transport.get_visible()
        actual.current_local_track = None
        actual._sync_local_transport()
        assert not actual.local_transport.get_visible()
        actual.current_station = actual.selected_station
        stack.set_visible_child_name("radio")
        assert actual.record_button.get_visible()
        stack.set_visible_child_name("podcasts")
        assert actual.current_station is actual.selected_station
        assert not actual.record_button.get_visible()
        actual.current_station = None
        stop.assert_not_called()
        assert not panel.transport.get_visible()
        assert not panel.follow_button.get_sensitive()
        assert not hasattr(panel, "paste_button")
        assert panel.entry.get_editable()
        assert panel.catalog_row is None
        assert not panel.refresh_label.get_visible()
        panel._update_refresh_label({"refreshed_at": "2020-01-01T00:00:00+00:00"})
        assert panel.refresh_label.get_visible()
        assert panel.refresh_label.get_text() == "Last updated: 2020-01-01 00:00 UTC · Stale"
        panel._update_refresh_label(None)
        assert not panel.refresh_label.get_visible()
        assert actual.player is player
        # Real GTK change-value signal must schedule a seek without a second button.
        original_glib = panel.glib
        panel.glib = Mock()
        panel.glib.timeout_add.return_value = 41
        session = PodcastSession(1, 2, "Episode", "token", 12.0, None, duration=600.0)
        panel.playback.session = session
        try:
            panel.transport.set_visible(True)
            panel._render_transport(session, {"seekable": True})
            stack.set_visible_child_name("radio")
            assert panel.transport.get_visible()
            assert not actual.record_button.get_visible()
            stack.set_visible_child_name("music")
            stack.set_visible_child_name("podcasts")
            assert panel.session is session and panel.transport.get_visible()
            stop.assert_not_called()
            assert panel.slider.emit("change-value", Gtk.ScrollType.JUMP, 480.0)
            panel.glib.timeout_add.assert_called_once_with(120, panel._commit_seek, session)
            assert panel.slider.get_value() == 480.0
        finally:
            panel._cancel_seek()
            panel.playback.session = None
            panel.transport.set_visible(False)
            panel.glib = original_glib
        panel.close()
        assert panel.dialog is None
        assert not player.is_playing()
        monkeypatch.setenv("FLUXTUNER_PODCAST_DISCOVERY_APPLE", "1")
        stack.set_visible_child_name("radio")
        stack.set_visible_child_name("podcasts")
        panel = actual._podcasts
        assert panel is not None and panel.dialog is not None and panel.catalog_row is not None
        panel.catalog_query.set_text("linux")
        panel.catalog_country.set_text("ES")
        from fluxtuner.gui import gtk_podcasts

        search = Mock(
            return_value=SearchResult(
                (SearchHit("apple", "<b>Example</b>", "Author", "https://example.org/rss"),),
                SearchStatus.OK,
            )
        )
        monkeypatch.setattr(gtk_podcasts, "search_native", search)
        # Exercise the actual widget wiring without waiting for physical network I/O.
        monkeypatch.setattr(panel, "_run", lambda action, done: done(action()))
        panel.search_catalog()
        assert search.call_args.args[0].country == "ES"
        assert panel.catalog_results.get_model().get_string(0) == "<b>Example</b> — Author"
        panel.catalog_results.set_selected(0)
        panel.use_catalog_hit()
        assert panel.entry.get_text() == "https://example.org/rss"
        assert panel.preview is None and not panel.follow_button.get_sensitive()
        panel.catalog_query.set_text("different")
        assert not panel.catalog_hits
        assert not panel.catalog_use_button.get_sensitive()
        assert not player.is_playing()
        panel.close()
    finally:
        actual.shutdown()
        actual.destroy()


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Remote collection returned HTTP 404.", "HTTP 404 — check the URL or try again later"),
        ("Remote collection exceeds 32 MiB.", "RSS exceeds the download size limit"),
        ("Stream hostname resolution failed.", "DNS resolution failed"),
        ("https://example.invalid/private?token=secret", "ValueError"),
    ],
)
def test_request_reason_never_exposes_untrusted_text(message, expected):
    assert request_reason(ValueError(message)) == expected


def test_playback_start_failure_reports_safe_reason():
    control = panel()
    control.dialog = Mock()
    control.status = Mock()
    done = Mock(side_effect=RuntimeError("Podcast mpv IPC socket was not ready."))
    assert control._complete(0, done, None, None) is False
    assert "mpv playback control socket was not ready" in control.status.set_text.call_args.args[0]


def test_playback_start_failure_does_not_expose_private_details():
    control = panel()
    control.dialog = Mock()
    control.status = Mock()
    done = Mock(side_effect=RuntimeError("https://example.invalid/?token=private"))
    assert control._complete(0, done, None, None) is False
    assert "RuntimeError" in control.status.set_text.call_args.args[0]
    assert "private" not in control.status.set_text.call_args.args[0]


def test_episode_text_distinguishes_duration_and_progress():
    row = {
        "title": "Episode",
        "published": "",
        "duration_seconds": 4584,
        "mime_type": "audio/mpeg",
        "position_seconds": 0,
        "listened": False,
        "present": True,
    }
    label = GtkPodcasts._episode_text(row)
    assert "Duration: 76:24" in label
    assert "Progress: 0:00" in label


def seek_panel():
    control = panel()
    control.playback.session = PodcastSession(1, 2, "Episode", "token", 12.0, None, duration=600.0)
    control.slider = Mock()
    control.slider.get_sensitive.return_value = True
    control.timing = Mock()
    control.glib.timeout_add.side_effect = [11, 12, 13]
    return control


def test_podcast_slider_automatically_commits_latest_target():
    control = seek_panel()
    session = control.session
    assert control._seek_changed(control.slider, None, 100.0)
    assert control._seek_changed(control.slider, None, 480.0)
    control.glib.source_remove.assert_called_once_with(11)
    control.glib.timeout_add.assert_called_with(120, control._commit_seek, session)
    control.player.seek_podcast.assert_not_called()
    assert control._commit_seek(session) is False
    control.player.seek_podcast.assert_called_once_with(480.0)
    assert session.position == 12.0  # IPC acceptance is not a confirmed playback sample
    assert control._pending_seek is None
    assert control._seek_timer is None


def test_podcast_seek_cannot_cross_episode_session():
    control = seek_panel()
    session = control.session
    control._seek_changed(control.slider, None, 480.0)
    control.playback.session = PodcastSession(1, 3, "Next", "new-token", 0.0, None, duration=600.0)
    control._seek_changed(control.slider, None, 90.0)
    assert control._commit_seek(session) is False
    control.player.seek_podcast.assert_not_called()
    assert control._pending_seek == 90.0
    assert control._commit_seek(control.session) is False
    control.player.seek_podcast.assert_called_once_with(90.0)


def test_podcast_finish_cancels_pending_seek():
    control = seek_panel()
    session = control.session
    control.playback.persist = Mock()
    control._seek_changed(control.slider, None, 480.0)
    control.finish(sample=False)
    control.glib.source_remove.assert_called_once_with(11)
    assert control._commit_seek(session) is False
    control.player.seek_podcast.assert_not_called()


def test_podcast_slider_disabled_when_not_seekable():
    control = seek_panel()
    control.slider.get_sensitive.return_value = False
    assert control._seek_changed(control.slider, None, 480.0)
    control.glib.timeout_add.assert_not_called()
    control.player.seek_podcast.assert_not_called()


def test_podcast_seek_failure_restores_confirmed_position():
    control = seek_panel()
    session = control.session
    control.player.seek_podcast.side_effect = RuntimeError("rejected")
    control._seek_changed(control.slider, None, 480.0)
    assert control._commit_seek(session) is False
    control.slider.set_value.assert_called_with(12.0)
    assert session.position == 12.0
    assert "not confirmed" in control.parent.status_label.set_text.call_args.args[0]


def test_podcast_poll_does_not_replace_pending_slider_target():
    control = seek_panel()
    control.pause_button = Mock()
    control._seek_changed(control.slider, None, 480.0)
    GtkPodcasts._render_transport(control, control.session, {"seekable": True})
    control.slider.set_value.assert_called_with(480.0)
    assert control.session.position == 12.0
    control._cancel_seek()
    GtkPodcasts._render_transport(control, control.session, {"seekable": True})
    control.slider.set_value.assert_called_with(12.0)


@pytest.mark.parametrize("error_type", [PlayerError, LocalIPCTimeout])
def test_resume_failure_keeps_playback_without_retry(error_type):
    control = panel()
    session = PodcastSession(1, 2, "Episode", "token", 120.0, 120.0)
    control.playback.session = session
    control.player.is_playing.return_value = True
    control.player.get_state.return_value = {
        "playing": True,
        "position": 1.0,
        "duration": 600.0,
        "seekable": True,
    }
    control.player.seek_podcast.side_effect = error_type("fixture")
    control.playback.persist = Mock(return_value=True)
    assert control.poll()
    assert control.active
    assert session.resume is None
    assert session.position == 120.0  # no unconfirmed seek position saved
    control.playback.persist.assert_not_called()
    assert control.playback.timed_out is (error_type is LocalIPCTimeout)
    if error_type is PlayerError:
        assert "resume failed" in control.parent.status_label.set_text.call_args.args[0]
    assert control.poll()
    assert session.position == 1.0
    assert not control.playback.timed_out
    control.player.seek_podcast.assert_called_once_with(120.0)
    control.parent.on_stop_clicked.assert_not_called()


def test_resume_failure_with_dead_player_is_interruption():
    control = panel()
    control.playback.session = PodcastSession(1, 2, "Episode", "token", 120.0, 120.0)
    control.player.get_state.return_value = {
        "playing": True,
        "position": 1.0,
        "duration": 600.0,
        "seekable": True,
    }
    control.player.seek_podcast.side_effect = PlayerError("fixture")
    control.player.is_playing.return_value = False
    control.playback.persist = Mock(return_value=True)
    assert not control.poll()
    assert not control.active
    control.parent.on_stop_clicked.assert_called_once()
    assert control.parent.status_label.set_text.call_args.args[0] == "Podcast playback interrupted."


@pytest.mark.parametrize(
    ("age", "stale"),
    [(0, False), (3599, False), (3600, True), (7200, True)],
)
def test_refresh_label_shows_timestamp_and_staleness(monkeypatch, age, stale):
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    clock = Mock(wraps=datetime)
    clock.now.return_value = now
    monkeypatch.setattr("fluxtuner.gui.gtk_podcasts.datetime", clock)
    stamp = now - timedelta(seconds=age)
    control = panel()
    control.refresh_label = Mock()
    control._update_refresh_label({"refreshed_at": stamp.isoformat()})
    expected = f"Last updated: {stamp:%Y-%m-%d %H:%M UTC}"
    if stale:
        expected += " · Stale"
    control.refresh_label.set_text.assert_called_once_with(expected)
    control.refresh_label.set_visible.assert_called_once_with(True)


@pytest.mark.parametrize("stamp", ["invalid", "2026-12-28T12:00:00", None])
def test_refresh_label_unknown_timestamp_and_empty_selection(stamp):
    control = panel()
    control.refresh_label = Mock()
    control._update_refresh_label({"refreshed_at": stamp})
    control.refresh_label.set_text.assert_called_with("Last updated: unknown · Stale")
    control._update_refresh_label(None)
    control.refresh_label.set_visible.assert_called_with(False)
    control.refresh_label.set_text.assert_called_with("")


@pytest.fixture
def protected_resume(tmp_path, monkeypatch):
    path = tmp_path / "podcasts.db"
    monkeypatch.setattr(db, "DB_FILE", path)
    db.init_db(path)
    feed = podcast_rss.parse_podcast_feed(
        [
            b'<rss><channel><title>Test</title><item><guid>a</guid><enclosure url="https://media.example/a" type="audio/mpeg"/></item></channel></rss>'
        ]
    )
    with db.connect(path) as conn:
        profile = db.ensure_default_profile(conn)
        sub = podcast_store.follow(conn, profile, PodcastSnapshot("https://feed.example/rss", feed))
        episode = podcast_store.list_episodes(conn, profile, sub)[0]["id"]
        token, _ = podcast_store.begin_session(conn, profile, episode)
        assert podcast_store.save_progress(conn, profile, episode, token, 1200, finish=True)
        token, resume = podcast_store.begin_session(conn, profile, episode)
    control = seek_panel()
    session = PodcastSession(profile, episode, "Test", token, resume, resume, duration=3600)
    control.playback.session = session
    control.player.is_playing.return_value = True
    state = {"playing": True, "position": 2.0, "duration": 3600.0, "seekable": True}
    control.player.get_state.return_value = state

    def stored():
        with db.connect(path) as conn:
            row = conn.execute(
                "SELECT position_seconds, session_id, listened FROM podcast_progress "
                "WHERE profile_id = ? AND episode_id = ?",
                (profile, episode),
            ).fetchone()
            return tuple(row)

    return control, session, state, stored


@pytest.mark.parametrize("mode", ["rejected", "timeout", "nonseekable", "unconfirmed"])
def test_resume_bookmark_survives_periodic_pause_and_finish(protected_resume, mode):
    control, session, state, stored = protected_resume
    if mode == "rejected":
        control.player.seek_podcast.side_effect = PlayerError("fixture")
    elif mode == "timeout":
        control.player.seek_podcast.side_effect = LocalIPCTimeout("fixture")
    elif mode == "nonseekable":
        state.update(seekable=False, position=5.0)
    assert control.poll()
    assert control.poll()
    assert session.position == state["position"]
    assert stored() == (1200.0, session.token, 0)
    assert session.last_saved_position == 1200.0
    control.pause()
    assert stored() == (1200.0, session.token, 0)
    control.finish()
    assert stored() == (1200.0, None, 0)
    assert control.player.seek_podcast.call_count == (0 if mode == "nonseekable" else 1)


def test_resume_bookmark_releases_on_actual_progress(protected_resume):
    control, session, state, stored = protected_resume
    assert control.poll()
    assert control.poll()  # accepted seek but old sample; still protected
    assert stored()[0] == 1200.0
    state["position"] = 1201.0
    session.last_write = -100.0
    assert control.poll()
    assert session.resume_floor is None
    assert stored()[0] == 1201.0
    # Once released, an ordinary backward seek is not clamped to the old bookmark.
    state["position"] = 300.0
    control.finish()
    assert stored() == (300.0, None, 0)


@pytest.mark.parametrize("timeout", [False, True])
def test_manual_seek_requires_sample_before_releasing_bookmark(protected_resume, timeout):
    control, session, state, stored = protected_resume
    control.player.seek_podcast.side_effect = PlayerError("resume rejected")
    assert control.poll()
    assert control.poll()
    control.player.seek_podcast.side_effect = LocalIPCTimeout("fixture") if timeout else None
    assert control._seek_changed(control.slider, None, 300.0)
    assert control._commit_seek(session) is False
    assert session.resume_floor == 1200.0
    control.pause()  # old sample, not the requested target
    assert stored()[0] == 1200.0
    state["position"] = 300.5
    control.pause()
    assert session.resume_floor is None
    assert stored()[0] == 300.5
    control.finish()
    assert stored() == (300.5, None, 0)
    assert control.player.seek_podcast.call_count == 2


def test_rejected_manual_seek_cannot_release_bookmark(protected_resume):
    control, session, state, stored = protected_resume
    control.player.seek_podcast.side_effect = PlayerError("fixture")
    assert control.poll()
    assert control.poll()
    # Reject even if a later sample happens to be near this target.
    control._seek_changed(control.slider, None, 300.0)
    control._commit_seek(session)
    state["position"] = 300.0
    control.finish()
    assert stored() == (1200.0, None, 0)


def test_resume_bookmark_does_not_block_explicit_replay(protected_resume):
    control, session, state, stored = protected_resume
    control.playback.session = PodcastSession(
        session.profile_id, session.episode_id, session.title, session.token, 1200.0, None
    )
    control.finish()
    assert stored() == (state["position"], None, 0)
    control.player.seek_podcast.assert_not_called()


def test_resume_bookmark_keeps_stale_owner_detection(protected_resume):
    control, session, _, stored = protected_resume
    control.player.seek_podcast.side_effect = PlayerError("fixture")
    assert control.poll()
    with db.connect() as conn:
        token, _ = podcast_store.begin_session(conn, session.profile_id, session.episode_id)
    assert not control.poll()
    assert not control.active
    assert stored() == (1200.0, token, 0)


def test_resume_bookmark_keeps_early_eof_but_allows_verified_completion(protected_resume):
    control, session, state, stored = protected_resume
    control.player.seek_podcast.side_effect = PlayerError("fixture")
    assert control.poll()
    state.update(eof=True)
    assert not control.poll()
    assert stored() == (1200.0, None, 0)
    # A shorter replacement enclosure can actually finish below the old bookmark.
    with db.connect() as conn:
        token, resume = podcast_store.begin_session(conn, session.profile_id, session.episode_id)
    control.playback.session = PodcastSession(
        session.profile_id, session.episode_id, session.title, token, resume, resume
    )
    state.update(eof=False, duration=600.0, position=2.0)
    assert control.poll()
    state.update(eof=True, position=599.0)
    assert not control.poll()
    assert stored() == (599.0, None, 1)


def test_live_episode_label_updates_without_replacing_model_or_other_rows():
    control = panel()
    control.profile_id = 1
    control.dialog = Mock()
    control.selection = Mock()
    control.episodes = [
        {
            "id": key,
            "title": f"Episode {key}",
            "published": "",
            "duration_seconds": 4592,
            "mime_type": "audio/mpeg",
            "position_seconds": 0,
            "listened": False,
            "present": True,
        }
        for key in (2, 3)
    ]
    first, second = Mock(), Mock()
    first.get_position.return_value = 0
    second.get_position.return_value = 1
    control._bind_row(None, first)
    control._bind_row(None, second)
    assert "Duration: 76:32" in first.get_child().set_text.call_args.args[0]
    assert "Progress: 0:00" in first.get_child().set_text.call_args.args[0]
    second.get_child().reset_mock()
    session = PodcastSession(1, 2, "Episode 2", "token", 0, None)
    control.playback.session = session
    control.playback._sample(session, {"position": 16.0, "duration": 4331.0})
    control._render_sample(session, {})
    text = first.get_child().set_text.call_args.args[0]
    assert "Duration: 72:11" in text and "Progress: 0:16" in text
    second.get_child().set_text.assert_not_called()
    control.selection.assert_not_called()
    control._unbind_row(None, first)
    first.get_child().reset_mock()
    session.sample(position=25.0, duration=4331.0)
    control._update_active_episode(session)
    first.get_child().set_text.assert_not_called()
    control._bind_row(None, first)
    assert "Progress: 0:25" in first.get_child().set_text.call_args.args[0]


def test_native_shared_artwork_does_not_change_transport_geometry():
    from test_gtk_orchestration import window

    if not hasattr(window.Gtk, "init_check"):
        pytest.skip("Real GTK bindings are required for artwork geometry")
    from pathlib import Path

    from gi.repository import Gdk, GLib, Gtk

    provider = Gtk.CssProvider()
    errors = []
    provider.connect("parsing-error", lambda _provider, _section, error: errors.append(str(error)))
    provider.load_from_path(str(Path(window.__file__).with_name("style.css")))
    assert not errors
    harness = SimpleNamespace(
        player_backend_name="mpv",
        _make_value_label=lambda text, **_kwargs: Gtk.Label(label=text),
    )
    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    window.MainWindow._build_shared_now_playing(harness, root)
    slot = harness.now_playing_artwork_slot
    artwork_box = harness.now_playing_artwork_box

    def geometry(widget):
        return tuple(
            tuple(widget.measure(orientation, -1)[:2])
            for orientation in (Gtk.Orientation.HORIZONTAL, Gtk.Orientation.VERTICAL)
        )

    before = geometry(root)
    assert not slot.get_hexpand() and not slot.get_vexpand()
    assert geometry(slot) == ((64, 64), (64, 64))
    picture = Gtk.Picture()
    artwork_box.append(picture)
    assert geometry(root) == before
    for width, height in ((512, 512), (1024, 128), (128, 1024)):
        pixels = GLib.Bytes.new(bytes(width * height * 4))
        texture = Gdk.MemoryTexture.new(width, height, Gdk.MemoryFormat.R8G8B8A8, pixels, width * 4)
        picture.set_can_shrink(False)
        picture.set_paintable(texture)
        assert geometry(slot) == ((64, 64), (64, 64))
        assert geometry(root) == before
    artwork_box.remove(picture)
    assert geometry(root) == before


def test_native_library_workspace_bounds_lazy_pages():
    from test_gtk_orchestration import window

    if not hasattr(window.Gtk, "init_check"):
        pytest.skip("Real GTK bindings are required for workspace geometry")
    from gi.repository import Gtk

    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    harness = SimpleNamespace(
        player_capabilities=SimpleNamespace(supports_local_audio=True),
        _podcasts=object(),
        _build_search_bar=lambda _page: None,
        _build_content=lambda _page: None,
    )
    window.MainWindow._build_library_pages(harness, root)
    stack = harness.library_stack
    workspace = harness.library_workspace
    assert stack.is_ancestor(workspace)
    assert workspace.get_hexpand() and workspace.get_vexpand()
    assert workspace.get_policy() == (Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
    assert not workspace.get_propagate_natural_width()
    assert not workspace.get_propagate_natural_height()

    def geometry(widget):
        return tuple(
            tuple(widget.measure(orientation, -1)[:2])
            for orientation in (Gtk.Orientation.HORIZONTAL, Gtk.Orientation.VERTICAL)
        )

    baseline = geometry(workspace)
    # Deliberately larger than the normal window, as with a lazily mounted
    # library or a form that expands after the user has resized the window.
    for name, page, width, height in (
        ("music", harness._music_page, 1600, 900),
        ("podcasts", harness._podcast_page, 2000, 1200),
    ):
        stack.set_visible_child_name(name)
        large = Gtk.Box()
        large.set_size_request(width, height)
        page.append(large)
        assert geometry(stack)[0][0] >= width
        assert geometry(stack)[1][0] >= height
        assert geometry(workspace) == baseline
        stack.set_visible_child_name("radio")
        assert geometry(workspace) == baseline
        stack.set_visible_child_name(name)
        assert geometry(workspace) == baseline
        page.remove(large)
        assert geometry(workspace) == baseline
    assert geometry(root)[0][0] < 1600
    assert geometry(root)[1][0] < 900
