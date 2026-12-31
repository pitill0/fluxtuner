"""Real Textual event coverage for discovery-source selection."""

import asyncio
from pathlib import Path

from textual.app import App
from textual.widgets import Select

from fluxtuner.players.capabilities import PlayerCapabilities
from fluxtuner.tui import FluxTunerTUI
from fluxtuner.tui_local_library import LocalLibraryScanner


class DiscoveryEventProbe(App[None]):
    CSS = FluxTunerTUI.CSS
    discovery_source_changed = FluxTunerTUI.discovery_source_changed

    def __init__(self):
        css_path = Path(__file__).resolve().parents[1] / "fluxtuner/themes/default.tcss"
        super().__init__(css_path=str(css_path))
        self.player_capabilities = PlayerCapabilities(supports_local_audio=True)
        self._local_library_scanner = LocalLibraryScanner()
        self._podcast_playback = None
        self._podcast_intent = 0
        self._search_generation = 0
        self._search_task = None
        self.view_mode = "favorites"
        self.selected_station = {"name": "Previous result"}
        self.playing_station = {"name": "Playing station"}
        self.cleared = 0
        self.messages = []

    def _episode_timing(self, _profile_id, row):
        return row["position_seconds"], row["duration_seconds"], False

    def compose(self):
        yield from FluxTunerTUI.compose(self)

    def play_local_queue(self, _queue):
        raise AssertionError("Discovery event probe must not start local playback")

    def start_podcast(self, *_args):
        raise AssertionError("Discovery event probe must not start podcasts")

    def action_close_local_library(self):
        raise AssertionError("Discovery event probe must not change local view")

    def cancel_pending_search(self):
        self._search_generation += 1
        self._search_task = None

    def _set_view_mode(self, mode):
        self.view_mode = mode

    def _clear_station_view_selection(self):
        self.selected_station = None
        self.cleared += 1

    def update_mode_title(self, title):
        self.messages.append(("title", title))

    def set_status(self, message):
        self.messages.append(("status", message))


def test_real_textual_select_events_invalidate_without_stopping_playback():
    async def scenario():
        app = DiscoveryEventProbe()

        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            selector = app.query_one("#source-filter", Select)
            assert selector.value == "radio-browser"

            for source in ("local", "all", "independent", "radio-browser"):
                app.selected_station = {"name": "Previous result"}
                previous_generation = app._search_generation
                previous_cleared = app.cleared

                selector.value = source
                await pilot.pause()

                assert selector.value == source
                assert app._search_generation > previous_generation
                assert app.cleared > previous_cleared
                assert app.selected_station is None
                assert app.view_mode == "search"
                assert app.playing_station == {"name": "Playing station"}

            assert any(
                kind == "status" and "Discovery source changed" in message
                for kind, message in app.messages
            )

    asyncio.run(scenario())


def test_real_textual_select_accepts_registered_provider(monkeypatch):
    from fluxtuner.core import discovery_registry
    from fluxtuner.core.discovery_registry import DiscoverySource

    source = DiscoverySource(
        id="example", label="Example", label_key="search.example", running_key="search.running"
    )
    monkeypatch.setattr(
        discovery_registry, "DISCOVERY_SOURCES", (*discovery_registry.DISCOVERY_SOURCES, source)
    )

    async def scenario():
        app = DiscoveryEventProbe()
        async with app.run_test(size=(80, 24)) as pilot:
            selector = app.query_one("#source-filter", Select)
            selector.value = "example"
            await pilot.pause()
            assert FluxTunerTUI._selected_discovery_source(app) == "example"

    asyncio.run(scenario())
