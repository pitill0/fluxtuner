"""TUI ownership of local playback, with the real shared coordinator."""

from __future__ import annotations

import asyncio
from types import MethodType, SimpleNamespace
from unittest.mock import Mock

from textual.app import App
from textual.widgets import Button, DataTable, Static

from fluxtuner import tui
from fluxtuner.core.local_audio import LocalTrack
from fluxtuner.core.local_playback import LocalPlaybackCoordinator
from fluxtuner.core.local_queue import LocalQueue
from fluxtuner.players.base import LocalIPCTimeout, PlayerAdapter
from fluxtuner.players.capabilities import PlayerCapabilities
from fluxtuner.tui_local_library import LocalLibraryPanel
from fluxtuner.tui_local_transport import LocalTransportPanel, PlayerDock, local_timing
from fluxtuner.tui_metadata import MetadataLifecycle


def make_queue(root):
    tracks = tuple(LocalTrack(root / name, name[:-4]) for name in ("[bold]first.mp3", "second.mp3"))
    for track in tracks:
        track.path.write_bytes(b"MP3 candidate")
    return LocalQueue.start(root, tracks, 0)


def fake_player():
    player = Mock(spec=PlayerAdapter)
    player.capabilities.return_value = PlayerCapabilities(
        general_purpose=True,
        supports_local_audio=True,
        supports_local_seek=True,
        supports_pause=True,
        supports_volume=True,
        supports_mute=True,
    )
    player.is_playing.return_value = True
    player.local_eof_reached.return_value = False
    player.get_state.return_value = {"playing": True, "volume": 32, "muted": False}
    return player


def harness(tmp_path, monkeypatch):
    queue = make_queue(tmp_path)
    player = fake_player()
    widgets = {
        name: Mock()
        for name in (
            "now-playing",
            "status",
            "data-usage",
            "player-state",
            "play",
            "record",
            "record-stop",
            "radio-context",
            "metadata",
            "local-transport",
        )
    }
    add_history = Mock()
    save_state = Mock()
    monkeypatch.setattr(tui, "add_history", add_history)
    monkeypatch.setattr(tui, "save_playback_state", save_state)
    usage = Mock()
    usage.snapshot.return_value = {"session_mb": 1, "today_mb": 1, "mb_per_hour": 0}
    radio = {"name": "Radio", "url": "https://example.org/radio"}
    app = SimpleNamespace(
        view_mode="search",
        _local_shutdown=False,
        _local_playback=LocalPlaybackCoordinator(),
        _podcast_playback=None,
        _podcast_intent=0,
        _playback_timer=None,
        _local_snapshot={},
        _local_shuffle=False,
        _local_repeat="off",
        _playback_widget=lambda selector, _: widgets[selector[1:]],
        player=player,
        player_capabilities=player.capabilities(),
        player_backend_name="mpv",
        profile_name="default",
        playing_station=radio,
        selected_station=radio,
        last_station=radio,
        metadata_lifecycle=MetadataLifecycle(),
        usage_tracker=usage,
        recording_available=True,
        recording_manager=Mock(active_session=None),
        restored_volume=32,
        restored_muted=False,
        is_running=True,
        volume_bar=tui.FluxTunerTUI.volume_bar,
        station_url=lambda station: station.get("url") if station else None,
        station_supported=Mock(return_value=True),
        apply_restored_playback_preferences=Mock(),
        refresh_active_station_marker=Mock(),
        _refresh_current_station_view_after_marker_change=Mock(),
        _start_usage_tracking=Mock(),
        _maybe_fetch_metadata=Mock(),
        set_status=Mock(),
        notify=Mock(),
        cancel_pending_search=Mock(),
        stop_recording=Mock(),
        play_selected_station=Mock(),
    )
    for name in (
        "play_local_queue",
        "_finish_local_playback",
        "_playback_tick",
        "_render_local_playback",
        "local_previous",
        "local_next",
        "local_navigate",
        "local_pause",
        "local_backward",
        "local_forward",
        "local_restart",
        "local_seek_relative",
        "local_seek",
        "local_toggle_shuffle",
        "local_cycle_repeat",
        "local_set_modes",
        "_local_status",
        "_render_player_state",
        "_update_usage_display",
        "_clear_metadata",
        "_cancel_metadata_request",
        "update_now_playing",
        "_update_player_state_display",
        "_player_state_snapshot",
        "_player_state_text",
        "update_play_button",
        "_native_presentation",
        "update_record_button",
        "persist_player_state",
        "play_station",
        "stop_playback",
        "action_play_stop",
        "action_stop",
        "toggle_recording",
        "on_unmount",
    ):
        setattr(app, name, MethodType(getattr(tui.FluxTunerTUI, name), app))
    return app, queue, widgets, add_history, save_state


def test_local_start_isolates_radio_and_uses_literal_projection(tmp_path, monkeypatch):
    app, queue, widgets, add_history, save_state = harness(tmp_path, monkeypatch)
    radio = app.last_station
    task = Mock()
    task.done.return_value = False
    app.metadata_lifecycle.task = task
    assert app.play_local_queue(queue)
    assert app._local_playback.queue is queue
    assert app.playing_station is None and app.last_station is radio
    app.player.stop.assert_called_once_with()
    app.player.play_queued_file.assert_called_once_with(queue.current.path, root=queue.root)
    app.player.play.assert_not_called()
    task.cancel.assert_called_once_with()
    app.usage_tracker.stop.assert_called_once_with()
    add_history.assert_not_called()
    save_state.assert_not_called()
    app._maybe_fetch_metadata.assert_not_called()
    app._start_usage_tracking.assert_not_called()
    assert "[bold]first" in widgets["now-playing"].update.call_args.args[0].plain
    assert widgets["record"].disabled is True
    app.player.get_state.assert_not_called()


def test_poll_consumes_one_snapshot_and_retry_preserves_projection(tmp_path, monkeypatch):
    app, queue, widgets, _, _ = harness(tmp_path, monkeypatch)
    assert app.play_local_queue(queue)
    app._playback_tick()
    app.player.get_state.assert_called_once_with()
    app.update_now_playing()
    app.player.get_state.assert_called_once_with()
    old_session = app._local_playback.session
    old_snapshot = app._local_snapshot
    rendered = widgets["now-playing"].update.call_count
    app.player.local_eof_reached.side_effect = LocalIPCTimeout("stall")
    app._playback_tick()
    assert app._local_playback.session is old_session
    assert app._local_snapshot is old_snapshot
    assert widgets["now-playing"].update.call_count == rendered
    app.player.local_eof_reached.side_effect = None
    app._playback_tick()
    app.player.local_eof_reached.side_effect = LocalIPCTimeout("stall again")
    app._playback_tick()
    assert app._local_playback.session is old_session
    app._playback_tick()
    assert app._local_playback.session is None
    assert app.player.play_queued_file.call_count == 1
    assert "Local playback failed" in widgets["status"].update.call_args.args[0].plain


def test_confirmed_eof_advances_then_stops(tmp_path, monkeypatch):
    app, queue, widgets, add_history, save_state = harness(tmp_path, monkeypatch)
    assert app.play_local_queue(queue)
    old_session = app._local_playback.session
    app.player.local_eof_reached.return_value = True
    app._playback_tick()
    assert app._local_playback.session is not old_session
    assert app._local_playback.queue.current == queue.tracks[1]
    app.player.play_queued_file.assert_called_with(queue.tracks[1].path, root=queue.root)
    app._playback_tick()
    assert app._local_playback.session is None
    assert "Local queue finished" in widgets["status"].update.call_args.args[0].plain
    add_history.assert_not_called()
    save_state.assert_not_called()
    assert app.player.play_queued_file.call_count == 2


def test_deleted_next_track_stops_without_opening_it(tmp_path, monkeypatch):
    app, queue, widgets, _, _ = harness(tmp_path, monkeypatch)
    assert app.play_local_queue(queue)
    queue.tracks[1].path.unlink()
    app.player.local_eof_reached.return_value = True
    app._playback_tick()
    assert app._local_playback.session is None
    assert app.player.play_queued_file.call_count == 1
    assert app.player.stop.call_count == 2
    assert "Invalid or unauthorized" in widgets["status"].update.call_args.args[0].plain


def test_invalid_selection_preserves_radio(tmp_path, monkeypatch):
    app, queue, _, _, _ = harness(tmp_path, monkeypatch)
    radio = app.playing_station
    queue.current.path.unlink()
    assert not app.play_local_queue(queue)
    assert app.playing_station is radio
    assert app._local_playback.session is None
    app.player.stop.assert_not_called()
    app.player.play_queued_file.assert_not_called()


def test_partial_local_start_failure_cleans_up(tmp_path, monkeypatch):
    app, queue, widgets, _, _ = harness(tmp_path, monkeypatch)
    app.player.play_queued_file.side_effect = RuntimeError("could not start")
    assert not app.play_local_queue(queue)
    assert app._local_playback.session is None and app.playing_station is None
    assert app.player.stop.call_count == 2
    assert "could not start" in widgets["status"].update.call_args.args[0].plain


def test_dead_process_and_explicit_stop_never_advance(tmp_path, monkeypatch):
    app, queue, _, _, _ = harness(tmp_path, monkeypatch)
    assert app.play_local_queue(queue)
    app.player.is_playing.return_value = False
    app._playback_tick()
    assert app._local_playback.session is None
    app.player.local_eof_reached.assert_not_called()
    assert app.play_local_queue(queue)
    app.action_play_stop()
    assert app._local_playback.session is None
    app.play_selected_station.assert_not_called()
    assert app.player.play_queued_file.call_count == 2


def test_radio_switch_preserves_invalid_selection_and_commits_valid_radio(tmp_path, monkeypatch):
    app, queue, widgets, add_history, save_state = harness(tmp_path, monkeypatch)
    assert app.play_local_queue(queue)
    session = app._local_playback.session
    assert not app.play_station({"name": "No URL"})
    assert app._local_playback.session is session
    app.player.play.assert_not_called()
    station = {"name": "Radio Two", "url": "https://example.org/two"}
    assert app.play_station(station)
    assert app._local_playback.session is None and app.playing_station is station
    assert app.last_station is station
    app.player.play.assert_called_once_with(station["url"])
    add_history.assert_called_once_with(station, profile_name="default")
    save_state.assert_called_once_with(last_station=station, volume=32, muted=False)
    app._maybe_fetch_metadata.assert_called_once_with()
    app._start_usage_tracking.assert_called_once_with(station)
    assert widgets["record"].disabled is False


def test_radio_start_failure_after_local_never_commits_station(tmp_path, monkeypatch):
    app, queue, widgets, add_history, save_state = harness(tmp_path, monkeypatch)
    assert app.play_local_queue(queue)
    app.player.play.side_effect = RuntimeError("radio failed")
    assert not app.play_station({"name": "Radio Two", "url": "https://example.org/two"})
    assert app._local_playback.session is None and app.playing_station is None
    assert app.player.stop.call_count == 3
    add_history.assert_not_called()
    save_state.assert_not_called()
    assert "radio failed" in widgets["status"].update.call_args.args[0].plain


def test_recording_and_preferences_remain_source_specific(tmp_path, monkeypatch):
    app, queue, widgets, add_history, save_state = harness(tmp_path, monkeypatch)
    assert app.play_local_queue(queue)
    app.toggle_recording()
    app.recording_manager.start.assert_not_called()
    app.recording_manager.active_session = object()
    app.update_record_button()
    assert widgets["record"].disabled is True
    assert widgets["record-stop"].display is True
    assert widgets["record-stop"].disabled is False
    app.toggle_recording()
    app.stop_recording.assert_called_once_with()
    previous_station = app.last_station
    app.persist_player_state()
    save_state.assert_called_once_with(last_station=None, volume=32, muted=False)
    assert app.last_station is previous_station
    add_history.assert_not_called()


def test_unsupported_backend_and_shutdown_reject_start(tmp_path, monkeypatch):
    app, queue, _, _, _ = harness(tmp_path, monkeypatch)
    app.player_capabilities = PlayerCapabilities()
    assert not app.play_local_queue(queue)
    app.player.stop.assert_not_called()
    app.player_capabilities = app.player.capabilities()
    assert app.play_local_queue(queue)
    app.on_unmount()
    assert app._local_playback.session is None
    assert app._local_shutdown
    assert not app.play_local_queue(queue)
    app._playback_tick()
    assert app.player.stop.call_count == 2
    assert app.player.play_queued_file.call_count == 1


def test_real_textual_app_selection_and_poll_while_browser_open(tmp_path, monkeypatch):
    queue = make_queue(tmp_path)
    player = fake_player()
    monkeypatch.setattr(tui, "create_player", lambda _: player)
    monkeypatch.setattr(tui, "selected_player_name", lambda _: "mpv")
    monkeypatch.setattr(tui, "resolve_effective_profile_name", lambda: "default")
    monkeypatch.setattr(tui, "get_playback_state", dict)
    monkeypatch.setattr(tui, "save_playback_state", Mock())
    monkeypatch.setattr(tui, "get_local_audio_directory", lambda _: tmp_path)
    monkeypatch.setattr(tui, "load_favorites", lambda **_: [])
    monkeypatch.setattr(tui, "all_favorite_tags", lambda **_: [])
    monkeypatch.setattr(tui, "set_local_audio_directory", lambda *_: None)
    monkeypatch.setattr(tui, "apply_theme_runtime", lambda *_: None)
    monkeypatch.setattr(tui, "DataUsageTracker", Mock(return_value=Mock()))
    monkeypatch.setattr(tui.FluxTunerTUI, "_custom_station_profile_id", lambda _: 1)

    async def scenario():
        app = tui.FluxTunerTUI()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("ctrl+l")
            await app.workers.wait_for_complete()
            await pilot.pause()
            screen = app.screen
            panel = app.query_one(LocalLibraryPanel)
            table = panel.query_one(DataTable)
            assert panel.display and not app.query_one("#stations", DataTable).display
            assert app.view_mode == "local"
            dock = app.query_one(PlayerDock)
            transport = dock.query_one(LocalTransportPanel)
            assert dock.display and not transport.display
            assert app.query_one("#content").region.bottom <= dock.region.y
            assert dock.region.bottom <= app.query_one("#status").region.y
            assert dock.query_one("#now-playing") is app.query_one("#now-playing")
            assert dock.query_one("#play") is app.query_one("#play")
            table.focus()
            await pilot.press("enter")
            await pilot.pause()
            assert app.screen is screen and panel.display and table.has_focus
            assert app._local_playback.queue.current == queue.current
            assert table.get_cell(panel._row_by_path[queue.tracks[0].path], "active") == "▶"
            assert app.selected_station is None
            assert transport.display
            assert not app.query_one("#metadata", Static).display
            assert not app.query_one("#record", Button).display
            player.local_eof_reached.return_value = True
            app._playback_tick()
            player.local_eof_reached.return_value = False
            assert app._local_playback.queue.current == queue.tracks[1]
            assert app.screen is screen and panel.display
            assert table.get_cell(panel._row_by_path[queue.tracks[0].path], "active") == ""
            assert table.get_cell(panel._row_by_path[queue.tracks[1].path], "active") == "▶"
            assert table.cursor_row == 0
            session = app._local_playback.session
            await app.show_favorites()
            await pilot.pause()
            assert not panel.display and app.query_one("#stations", DataTable).display
            assert app.view_mode == "favorites" and app._local_playback.session is session
            assert transport.display

            def pause_backend():
                player.get_state.return_value = {"playing": True, "paused": True, "volume": 32}

            player.toggle_pause.side_effect = pause_backend
            pause = app.query_one("#local-pause", Button)
            pause.focus()
            await pilot.press("enter")
            await pilot.pause()
            player.toggle_pause.assert_called_once_with()
            assert str(pause.label) == "Resume"
            await pilot.press("ctrl+l")
            await pilot.pause()
            assert panel.display and app._local_playback.session is session
            assert table.get_cell(panel._row_by_path[queue.tracks[1].path], "active") == "▶"
            assert table.cursor_row == 0
            app.action_close_local_library()
            await pilot.pause()
            assert app.view_mode == "search" and not panel.display
            assert app._local_playback.session is session
            app.action_stop()
            assert app._local_playback.session is None
            assert dock.display and not transport.display
            assert not app.query_one("#metadata", Static).display
            assert app.query_one("#record", Button).display
            assert table.get_cell(panel._row_by_path[queue.tracks[1].path], "active") == ""
        assert app._local_shutdown

    asyncio.run(scenario())


def test_transport_navigation_and_previous_threshold(tmp_path, monkeypatch):
    app, queue, _, _, _ = harness(tmp_path, monkeypatch)
    assert app.play_local_queue(queue)
    app.local_next()
    assert app._local_playback.queue.current == queue.tracks[1]
    app.local_next()
    assert app.player.play_queued_file.call_count == 2
    app._local_snapshot = {"playing": True, "position": 3.0, "duration": 20.0}
    app.local_previous()
    app.player.seek_local.assert_called_once_with(0.0)
    assert app._local_playback.queue.current == queue.tracks[1]
    app.local_previous()
    assert app._local_playback.queue.current == queue.tracks[0]


def test_transport_seek_clamps_and_requires_timing(tmp_path, monkeypatch):
    app, queue, _, _, _ = harness(tmp_path, monkeypatch)
    assert app.play_local_queue(queue)
    app.local_forward()
    app.player.seek_local.assert_not_called()
    app._local_snapshot = {"playing": True, "position": 2.0, "duration": 8.0}
    app.local_backward()
    app.player.seek_local.assert_called_with(0.0)
    app.local_forward()
    app.player.seek_local.assert_called_with(8.0)
    app.local_restart()
    app.player.seek_local.assert_called_with(0.0)
    app.local_seek(float("nan"))
    assert app.player.seek_local.call_count == 3
    assert app._local_snapshot["position"] == 0.0


def test_transport_pause_and_seek_failure_not_retried(tmp_path, monkeypatch):
    app, queue, widgets, _, _ = harness(tmp_path, monkeypatch)
    assert app.play_local_queue(queue)
    app._local_snapshot = {"playing": True, "paused": False, "position": 2, "duration": 8}
    app.local_pause()
    assert app._local_snapshot["paused"] is True
    app.player.toggle_pause.side_effect = LocalIPCTimeout("stall")
    snapshot = app._local_snapshot
    app.local_pause()
    assert app.player.toggle_pause.call_count == 2
    assert app._local_snapshot is snapshot
    assert "Pause / resume not confirmed" in widgets["status"].update.call_args.args[0].plain
    app.player.seek_local.side_effect = LocalIPCTimeout("stall")
    app.local_forward()
    app.player.seek_local.assert_called_once_with(8.0)
    assert app._local_snapshot is snapshot
    assert "Seek not confirmed" in widgets["status"].update.call_args.args[0].plain


def test_transport_modes_share_coordinator_without_restarting(tmp_path, monkeypatch):
    app, queue, _, _, _ = harness(tmp_path, monkeypatch)
    assert app.play_local_queue(queue)
    session = app._local_playback.session
    app.local_toggle_shuffle()
    assert app._local_playback.queue.shuffle
    assert app._local_playback.session is not session
    assert app._local_playback.queue.current == queue.current
    app.local_cycle_repeat()
    assert app._local_playback.queue.repeat == "all"
    app.local_cycle_repeat()
    assert app._local_playback.queue.repeat == "one"
    assert app.player.play_queued_file.call_count == 1
    app.player.local_eof_reached.return_value = True
    app._playback_tick()
    assert app._local_playback.queue.current == queue.current
    assert app._local_playback.queue.repeat == "one"
    app.player.local_eof_reached.return_value = False
    app.local_next()  # Repeat one does not override explicit next.
    assert app._local_playback.queue.current == queue.tracks[1]
    app.local_cycle_repeat()
    assert app._local_playback.queue.repeat == "off"
    app.local_cycle_repeat()
    app.local_next()  # Repeat all wraps.
    assert app._local_playback.queue.current == queue.current
    app.action_stop()
    assert app.play_local_queue(queue)
    assert app._local_playback.queue.shuffle
    assert app._local_playback.queue.repeat == "all"


def test_transport_ignored_after_stop_and_for_radio(tmp_path, monkeypatch):
    app, queue, widgets, _, _ = harness(tmp_path, monkeypatch)
    assert app.play_local_queue(queue)
    app.action_stop()
    for action in (
        app.local_previous,
        app.local_next,
        app.local_pause,
        app.local_backward,
        app.local_forward,
        app.local_restart,
        app.local_toggle_shuffle,
        app.local_cycle_repeat,
    ):
        action()
    app.player.toggle_pause.assert_not_called()
    app.player.seek_local.assert_not_called()
    assert app.player.play_queued_file.call_count == 1
    assert widgets["local-transport"].project.call_args.args[0] is None
    assert widgets["metadata"].display is False
    assert widgets["record"].display is True


def test_transport_invalid_timing_is_not_seekable():
    for state in (
        {},
        {"position": True, "duration": 8},
        {"position": 2, "duration": 0},
        {"position": float("inf"), "duration": 8},
        {"position": -1, "duration": 8},
    ):
        assert local_timing(state) == (None, None)
    assert local_timing({"position": 12, "duration": 8}) == (8.0, 8.0)
    for position in (-0.999, -0.17, -0.01, 0):
        assert local_timing({"position": position, "duration": 8}) == (0.0, 8.0)
    for position in (-1.0, -2.0, float("nan"), float("-inf")):
        assert local_timing({"position": position, "duration": 8}) == (None, None)
    assert local_timing({"position": 0, "duration": -0.17}) == (None, None)


def test_paused_preroll_seek_remains_available(tmp_path, monkeypatch):
    app, queue, _, _, _ = harness(tmp_path, monkeypatch)
    assert app.play_local_queue(queue)
    app._local_snapshot = {"playing": True, "paused": True, "position": -0.17, "duration": 8}
    app.local_forward()
    app.player.seek_local.assert_called_once_with(8.0)
    assert app._local_snapshot["position"] == 8.0
    assert app._local_snapshot["paused"] is True


def test_real_textual_player_dock_layout(tmp_path):
    queue = make_queue(tmp_path)
    capabilities = PlayerCapabilities(
        supports_local_audio=True, supports_local_seek=True, supports_pause=True
    )

    class DockApp(App[None]):
        CSS = """
        #dummy-content { height: 1fr; }
        #dummy-status { height: 1; }
        """

        def compose(self):
            yield Static("Results", id="dummy-content")
            yield PlayerDock(capabilities)
            yield Static("Status", id="dummy-status")

    async def scenario():
        app = DockApp()
        async with app.run_test(size=(120, 40)) as pilot:
            dock = app.query_one(PlayerDock)
            dock.ensure_layout()
            transport = dock.query_one(LocalTransportPanel)
            assert not transport.display
            assert dock.query_one("#dock-mute", Button).disabled
            assert dock.query_one("#dock-volume-up", Button).disabled
            assert dock.query_one("#dock-volume-down", Button).disabled
            transport.project(
                queue, {"position": -0.17, "duration": 8, "paused": True}, capabilities
            )
            for control in ("#local-backward", "#local-restart", "#local-forward"):
                assert not dock.query_one(control, Button).disabled
            for width, height in (
                (120, 40),
                (80, 24),
                (64, 24),
                (50, 24),
                (40, 24),
                (80, 16),
                (120, 40),
            ):
                await pilot.resize_terminal(width, height)
                await pilot.pause()
                assert app.query_one("#dummy-content").region.height > 0
                assert app.query_one("#dummy-content").region.bottom <= dock.region.y
                assert dock.region.bottom <= app.query_one("#dummy-status").region.y
                assert dock.region.height <= (9 if width < 50 else 8)
                for button in dock.query(Button):
                    if (button.id or "").startswith("podcast-"):
                        continue
                    assert button.region.height == 1, button.id
                    assert button.region.width >= len(str(button.label)), button.id
                    assert button.region.right <= dock.region.right, button.id
                    assert button.region.bottom <= dock.region.bottom, button.id
                    widget, _ = app.screen.get_widget_at(
                        button.region.x + button.region.width // 2, button.region.y
                    )
                    assert widget is button, (width, height, button.id)
            # A runtime theme may override dimensions; layout must restore them.
            pause = dock.query_one("#local-pause", Button)
            pause.styles.height = 3
            pause.styles.min_width = 30
            dock.ensure_layout()
            await pilot.pause()
            assert pause.region.height == 1
            transport.project(None, {}, capabilities)
            await pilot.pause()
            assert dock.display and not transport.display

    asyncio.run(scenario())
