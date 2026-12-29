from __future__ import annotations

import asyncio
from types import MethodType, SimpleNamespace
from unittest.mock import Mock

import pytest

from fluxtuner import tui
from fluxtuner.core.local_playback import LocalPlaybackCoordinator
from fluxtuner.tui_metadata import MetadataLifecycle


def _metadata_harness(*, mounted: bool = False) -> SimpleNamespace:
    widget = Mock()
    harness = SimpleNamespace(
        playing_station=None,
        current_artist="Old artist",
        current_track="Old track",
        metadata_lifecycle=MetadataLifecycle(),
        is_running=mounted,
        query_one=Mock(return_value=widget),
        station_url=Mock(return_value="https://radio.example/stream"),
    )
    harness._playback_widget = harness.query_one
    harness.metadata_lifecycle.last_raw = "old raw"
    harness.metadata_widget = widget
    harness._cancel_metadata_request = MethodType(
        tui.FluxTunerTUI._cancel_metadata_request,
        harness,
    )
    return harness


def test_metadata_poll_does_not_schedule_without_playing_station(monkeypatch) -> None:
    harness = _metadata_harness()
    create_task = Mock()
    monkeypatch.setattr(asyncio, "create_task", create_task)

    tui.FluxTunerTUI._maybe_fetch_metadata(harness)

    create_task.assert_not_called()
    assert harness.metadata_lifecycle.last_fetch_at == 0.0


def test_metadata_poll_respects_fifteen_second_throttle(monkeypatch) -> None:
    harness = _metadata_harness()
    harness.playing_station = {"name": "Flux FM"}
    harness.metadata_lifecycle.last_fetch_at = 100.0
    create_task = Mock()

    monkeypatch.setattr(tui.time, "monotonic", lambda: 114.9)
    monkeypatch.setattr(asyncio, "create_task", create_task)

    tui.FluxTunerTUI._maybe_fetch_metadata(harness)

    create_task.assert_not_called()
    assert harness.metadata_lifecycle.last_fetch_at == 100.0


def test_metadata_poll_does_not_overlap_active_task(monkeypatch) -> None:
    harness = _metadata_harness()
    harness.playing_station = {"name": "Flux FM"}
    harness.metadata_lifecycle.task = SimpleNamespace(done=lambda: False)
    create_task = Mock()

    monkeypatch.setattr(tui.time, "monotonic", lambda: 20.0)
    monkeypatch.setattr(asyncio, "create_task", create_task)

    tui.FluxTunerTUI._maybe_fetch_metadata(harness)

    create_task.assert_not_called()
    assert harness.metadata_lifecycle.last_fetch_at == 0.0


def test_metadata_poll_does_not_schedule_without_station_url(monkeypatch) -> None:
    harness = _metadata_harness()
    harness.playing_station = {"name": "Flux FM"}
    harness.station_url.return_value = None
    create_task = Mock()

    monkeypatch.setattr(tui.time, "monotonic", lambda: 20.0)
    monkeypatch.setattr(asyncio, "create_task", create_task)

    tui.FluxTunerTUI._maybe_fetch_metadata(harness)

    create_task.assert_not_called()
    assert harness.metadata_lifecycle.last_fetch_at == 0.0


def test_successful_playback_resets_metadata_and_allows_immediate_poll(monkeypatch) -> None:
    station = {"name": "Flux FM", "url_resolved": "https://radio.example/stream"}
    result = SimpleNamespace(
        success=True,
        station=station,
        status="Playing Flux FM",
        error_notification=None,
    )
    clear_metadata = Mock()
    harness = SimpleNamespace(
        player=Mock(),
        _local_playback=LocalPlaybackCoordinator(),
        _podcast_playback=None,
        _podcast_intent=0,
        _playback_timer=None,
        player_backend_name="mpv",
        profile_name="default",
        station_supported=Mock(),
        station_url=Mock(),
        _start_usage_tracking=Mock(),
        apply_restored_playback_preferences=Mock(),
        persist_player_state=Mock(),
        playing_station={"name": "Old station"},
        last_station={"name": "Old station"},
        _clear_metadata=clear_metadata,
        metadata_lifecycle=MetadataLifecycle(),
        _cancel_metadata_request=Mock(),
        update_now_playing=Mock(),
        refresh_active_station_marker=Mock(),
        _refresh_current_station_view_after_marker_change=Mock(),
        update_play_button=Mock(),
        set_status=Mock(),
        notify=Mock(),
    )

    harness.metadata_lifecycle.last_fetch_at = 99.0
    monkeypatch.setattr(tui, "coordinate_playback_start", lambda *_args, **_kwargs: result)

    played = tui.FluxTunerTUI.play_station(harness, station)

    assert played is True
    assert harness.playing_station is station
    assert harness.last_station is station
    harness._cancel_metadata_request.assert_called_once_with()
    clear_metadata.assert_called_once_with()
    assert harness.metadata_lifecycle.last_fetch_at == 0.0


def test_metadata_poll_records_schedule_time_and_stores_task(monkeypatch) -> None:
    harness = _metadata_harness()
    harness.playing_station = {"name": "Flux FM"}
    scheduled_task = Mock()
    create_task = Mock(return_value=scheduled_task)

    async def fake_fetch(_url, _request_id):
        return None

    harness._fetch_metadata = fake_fetch

    monkeypatch.setattr(tui.time, "monotonic", lambda: 42.0)
    monkeypatch.setattr(asyncio, "create_task", create_task)

    tui.FluxTunerTUI._maybe_fetch_metadata(harness)

    assert harness.metadata_lifecycle.last_fetch_at == 42.0
    assert harness.metadata_lifecycle.task is scheduled_task
    create_task.assert_called_once()
    create_task.call_args.args[0].close()


@pytest.mark.parametrize(
    ("metadata", "expected_artist", "expected_track"),
    [
        ({"artist": "Artist", "title": "Track", "raw": "Artist - Track"}, "Artist", "Track"),
        ({"artist": "", "title": "", "raw": "Raw title"}, "—", "Raw title"),
        ({"artist": None, "title": None, "raw": ""}, "—", "—"),
    ],
)
def test_metadata_fetch_projects_artist_and_track_fallbacks(
    monkeypatch,
    metadata,
    expected_artist: str,
    expected_track: str,
) -> None:
    harness = _metadata_harness(mounted=True)
    harness.playing_station = {"name": "Flux FM"}
    harness.metadata_lifecycle.last_raw = None

    async def run_inline(function, *args):
        return function(*args)

    monkeypatch.setattr(asyncio, "to_thread", run_inline)
    monkeypatch.setattr(tui, "fetch_stream_metadata", lambda _url: metadata)

    asyncio.run(
        tui.FluxTunerTUI._fetch_metadata(
            harness,
            "https://radio.example/stream",
            harness.metadata_lifecycle.request_id,
        )
    )

    assert harness.current_artist == expected_artist
    assert harness.current_track == expected_track
    assert harness.metadata_lifecycle.last_raw == (metadata.get("raw") or "")
    harness.metadata_widget.update.assert_called_once_with(
        f"[b]Metadata[/b]\nArtist: {expected_artist}\nTrack: {expected_track}"
    )


def test_empty_metadata_does_not_change_projection(monkeypatch) -> None:
    harness = _metadata_harness(mounted=True)
    harness.playing_station = {"name": "Flux FM"}

    async def run_inline(function, *args):
        return function(*args)

    monkeypatch.setattr(asyncio, "to_thread", run_inline)
    monkeypatch.setattr(tui, "fetch_stream_metadata", lambda _url: None)

    asyncio.run(
        tui.FluxTunerTUI._fetch_metadata(
            harness,
            "https://radio.example/stream",
            harness.metadata_lifecycle.request_id,
        )
    )

    assert harness.current_artist == "Old artist"
    assert harness.current_track == "Old track"
    assert harness.metadata_lifecycle.last_raw == "old raw"
    harness.metadata_widget.update.assert_not_called()


def test_duplicate_raw_metadata_does_not_reproject(monkeypatch) -> None:
    harness = _metadata_harness(mounted=True)
    harness.playing_station = {"name": "Flux FM"}
    harness.metadata_lifecycle.last_raw = "Same metadata"

    async def run_inline(function, *args):
        return function(*args)

    monkeypatch.setattr(asyncio, "to_thread", run_inline)
    monkeypatch.setattr(
        tui,
        "fetch_stream_metadata",
        lambda _url: {
            "artist": "New artist",
            "title": "New track",
            "raw": "Same metadata",
        },
    )

    asyncio.run(
        tui.FluxTunerTUI._fetch_metadata(
            harness,
            "https://radio.example/stream",
            harness.metadata_lifecycle.request_id,
        )
    )

    assert harness.current_artist == "Old artist"
    assert harness.current_track == "Old track"
    harness.metadata_widget.update.assert_not_called()


def test_clear_metadata_resets_projection_and_widget() -> None:
    harness = _metadata_harness(mounted=True)

    tui.FluxTunerTUI._clear_metadata(harness)

    assert harness.current_artist == "—"
    assert harness.current_track == "—"
    assert harness.metadata_lifecycle.last_raw is None
    harness.metadata_widget.update.assert_called_once_with("[b]Metadata[/b]\nArtist: —\nTrack: —")


def test_unmount_cancels_active_metadata_task() -> None:
    task = Mock()
    task.done.return_value = False
    harness = SimpleNamespace(
        metadata_lifecycle=MetadataLifecycle(),
        _local_playback=LocalPlaybackCoordinator(),
        _podcast_playback=None,
        _podcast_intent=0,
        _playback_timer=None,
        _cancel_metadata_request=Mock(),
        usage_tracker=Mock(),
        player=Mock(),
        cancel_pending_search=Mock(),
    )

    tui.FluxTunerTUI.on_unmount(harness)

    harness.cancel_pending_search.assert_called_once_with()
    harness._cancel_metadata_request.assert_called_once_with()
    task.cancel.assert_not_called()
    harness.usage_tracker.stop.assert_called_once_with()
    harness.player.stop.assert_called_once_with()


def test_stale_metadata_result_is_rejected(monkeypatch) -> None:
    harness = _metadata_harness(mounted=True)
    harness.playing_station = {"name": "Station B"}
    harness.metadata_lifecycle.request_id = 2
    harness.station_url.return_value = "https://radio.example/station-b"

    async def run_inline(function, *args):
        return function(*args)

    monkeypatch.setattr(asyncio, "to_thread", run_inline)
    monkeypatch.setattr(
        tui,
        "fetch_stream_metadata",
        lambda _url: {
            "artist": "Station A artist",
            "title": "Station A track",
            "raw": "Station A artist - Station A track",
        },
    )

    asyncio.run(
        tui.FluxTunerTUI._fetch_metadata(
            harness,
            "https://radio.example/station-a",
            1,
        )
    )

    assert harness.current_artist == "Old artist"
    assert harness.current_track == "Old track"
    assert harness.metadata_lifecycle.last_raw == "old raw"
    harness.metadata_widget.update.assert_not_called()


def test_previous_request_for_same_station_is_rejected(monkeypatch) -> None:
    harness = _metadata_harness(mounted=True)
    harness.playing_station = {"name": "Flux FM"}
    harness.metadata_lifecycle.request_id = 2
    harness.station_url.return_value = "https://radio.example/stream"

    async def run_inline(function, *args):
        return function(*args)

    monkeypatch.setattr(asyncio, "to_thread", run_inline)
    monkeypatch.setattr(
        tui,
        "fetch_stream_metadata",
        lambda _url: {
            "artist": "Old request artist",
            "title": "Old request track",
            "raw": "Old request artist - Old request track",
        },
    )

    asyncio.run(
        tui.FluxTunerTUI._fetch_metadata(
            harness,
            "https://radio.example/stream",
            1,
        )
    )

    assert harness.current_artist == "Old artist"
    assert harness.current_track == "Old track"
    assert harness.metadata_lifecycle.last_raw == "old raw"
    harness.metadata_widget.update.assert_not_called()


def test_metadata_fetch_exception_is_contained(monkeypatch) -> None:
    harness = _metadata_harness(mounted=True)
    harness.playing_station = {"name": "Flux FM"}
    harness.metadata_lifecycle.request_id = 1

    async def run_inline(function, *args):
        return function(*args)

    def fail(_url):
        raise RuntimeError("metadata unavailable")

    monkeypatch.setattr(asyncio, "to_thread", run_inline)
    monkeypatch.setattr(tui, "fetch_stream_metadata", fail)

    asyncio.run(
        tui.FluxTunerTUI._fetch_metadata(
            harness,
            "https://radio.example/stream",
            1,
        )
    )

    assert harness.current_artist == "Old artist"
    assert harness.current_track == "Old track"
    harness.metadata_widget.update.assert_not_called()


def test_stop_invalidates_and_cancels_metadata_request(monkeypatch) -> None:
    task = Mock()
    task.done.return_value = False
    harness = SimpleNamespace(
        metadata_lifecycle=MetadataLifecycle(),
        _local_playback=LocalPlaybackCoordinator(),
        _podcast_playback=None,
        _podcast_intent=0,
        _playback_timer=None,
        playing_station={"name": "Flux FM"},
        player=Mock(),
        usage_tracker=Mock(),
        update_now_playing=Mock(),
        refresh_active_station_marker=Mock(),
        _refresh_current_station_view_after_marker_change=Mock(),
        update_play_button=Mock(),
        set_status=Mock(),
    )
    harness.metadata_lifecycle.task = task
    harness.metadata_lifecycle.request_id = 4
    harness._cancel_metadata_request = lambda: tui.FluxTunerTUI._cancel_metadata_request(harness)
    result = SimpleNamespace(status="Playback stopped.")
    monkeypatch.setattr(tui, "coordinate_playback_stop", lambda **_kwargs: result)

    tui.FluxTunerTUI.stop_playback(harness)

    assert harness.metadata_lifecycle.request_id == 5
    assert harness.metadata_lifecycle.task is None
    assert harness.playing_station is None
    task.cancel.assert_called_once_with()


def test_metadata_lifecycle_accepts_projection_and_deduplicates_raw() -> None:
    lifecycle = MetadataLifecycle()
    request_id = lifecycle.begin_request(now=20.0)

    projection = lifecycle.accept(
        request_id,
        "https://radio.example/stream",
        {"artist": "Artist", "title": "Track", "raw": "Artist - Track"},
        current_stream_url="https://radio.example/stream",
    )

    assert projection is not None
    assert projection.artist == "Artist"
    assert projection.track == "Track"
    assert lifecycle.last_raw == "Artist - Track"

    duplicate = lifecycle.accept(
        request_id,
        "https://radio.example/stream",
        {"artist": "Artist", "title": "Track", "raw": "Artist - Track"},
        current_stream_url="https://radio.example/stream",
    )
    assert duplicate is None


def test_metadata_lifecycle_rejects_previous_request_for_same_url() -> None:
    lifecycle = MetadataLifecycle()
    old_request = lifecycle.begin_request(now=20.0)
    lifecycle.begin_request(now=40.0)

    projection = lifecycle.accept(
        old_request,
        "https://radio.example/stream",
        {"artist": "Old", "title": "Result", "raw": "Old - Result"},
        current_stream_url="https://radio.example/stream",
    )

    assert projection is None
    assert lifecycle.last_raw is None


# N9_TUI_RUNNING_CONTRACTS


def test_clear_metadata_without_running_app_does_not_touch_widget() -> None:
    harness = _metadata_harness(mounted=False)

    tui.FluxTunerTUI._clear_metadata(harness)

    assert harness.current_artist == "—"
    assert harness.current_track == "—"
    assert harness.metadata_lifecycle.last_raw is None
    harness.query_one.assert_not_called()


def test_usage_display_without_running_app_does_not_query_widget() -> None:
    harness = _metadata_harness(mounted=False)

    tui.FluxTunerTUI._update_usage_display(harness)

    harness.query_one.assert_not_called()


def test_player_display_without_running_app_does_not_query_widget() -> None:
    harness = _metadata_harness(mounted=False)

    tui.FluxTunerTUI._update_player_state_display(harness)

    harness.query_one.assert_not_called()


def test_missing_bitrate_only_updates_widget_while_running() -> None:
    for running in (False, True):
        harness = _metadata_harness(mounted=running)
        harness.usage_tracker = Mock()

        tui.FluxTunerTUI._start_usage_tracking(harness, {"name": "Unknown bitrate", "bitrate": 0})

        harness.usage_tracker.stop.assert_called_once_with()
        if running:
            harness.metadata_widget.update.assert_called_once_with(
                "[b]Data usage[/b]\nUnavailable · missing bitrate"
            )
        else:
            harness.query_one.assert_not_called()
