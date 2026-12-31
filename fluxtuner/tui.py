# SPDX-License-Identifier: MIT
from __future__ import annotations

import asyncio
import math
import secrets
import sqlite3
import textwrap
import time
from contextlib import closing, suppress
from pathlib import Path
from typing import Any, TypeVar

from rich.markup import escape
from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import Button, DataTable, Footer, Header, Input, Label, Select, Static

from fluxtuner.config import (
    get_local_audio_directory,
    get_playback_state,
    get_storage_directory,
    save_playback_state,
    set_config_value,
    set_local_audio_directory,
)
from fluxtuner.core import db, podcast_playback
from fluxtuner.core.compatibility import (
    filter_supported_stations,
    station_is_supported,
)
from fluxtuner.core.data_usage import DataUsageTracker, format_usage_line
from fluxtuner.core.discovery_execution import search_desktop_stations
from fluxtuner.core.discovery_registry import (
    discovery_result_stations,
    discovery_sources,
    provider_warnings,
    source_ids,
)
from fluxtuner.core.favorites import (
    add_favorite,
    all_favorite_tags,
    favorite_display_name,
    filter_favorites_by_tag,
    load_favorites,
    remove_favorite,
    update_favorite,
)
from fluxtuner.core.history import add_history, load_history
from fluxtuner.core.local_playback import LocalPlaybackCoordinator, LocalPollStatus
from fluxtuner.core.local_queue import LocalQueue, RepeatMode
from fluxtuner.core.manual_playlists import (
    add_station_to_playlist,
    create_playlist,
    delete_playlist,
    get_playlist_stations,
    playlist_counts,
    remove_station_from_playlist,
    summarize_playlist,
)
from fluxtuner.core.native_navigation import (
    AudioSource,
    Library,
    NativePresentation,
    project_native,
)
from fluxtuner.core.playlists import get_by_tag, get_tag_counts
from fluxtuner.core.podcast_playback import PodcastSession
from fluxtuner.core.podcast_status import request_reason
from fluxtuner.core.profiles import get_profile_by_name, resolve_effective_profile_name
from fluxtuner.core.recording import RecordingManager, RecordingRequest
from fluxtuner.core.recordings import SqliteRecordingStore, recording_output_path
from fluxtuner.core.ripping_paths import ripping_profile_directory
from fluxtuner.core.search_service import SearchRequest, SearchService
from fluxtuner.core.stations import (
    station_bitrate,
    station_codec,
    station_country,
    station_key,
)
from fluxtuner.core.stations import (
    station_short_id as core_station_short_id,
)
from fluxtuner.core.stations import (
    station_url as core_station_url,
)
from fluxtuner.core.stream_metadata import fetch_stream_metadata
from fluxtuner.logging_config import get_logger
from fluxtuner.paths import DATA_DIR
from fluxtuner.players import create_player, selected_player_name
from fluxtuner.players.base import LocalIPCTimeout
from fluxtuner.players.local_audio import resolve_local_mp3
from fluxtuner.players.mpv import MpvController
from fluxtuner.players.podcast_playback import NativePodcastPlayback
from fluxtuner.recorders.ffmpeg import FfmpegRecorder
from fluxtuner.theme_runtime import apply_theme_runtime
from fluxtuner.themes import DEFAULT_THEME, get_theme_path, list_themes, theme_exists
from fluxtuner.tui_custom_stations import CustomStationScreen
from fluxtuner.tui_details import (
    dynamic_playlist_details_text,
    empty_station_details_text,
    favorite_hint_text,
    favorite_status_text,
    favorite_tags_text,
    persistent_playlist_details_text,
    station_details_text,
    theme_details_text,
)
from fluxtuner.tui_local_library import LocalLibraryPanel, LocalLibraryScanner, literal_path
from fluxtuner.tui_local_transport import LocalTransportPanel, PlayerDock, local_timing
from fluxtuner.tui_m3u_import import M3UImportOutcome, M3UImportScreen
from fluxtuner.tui_metadata import MetadataLifecycle
from fluxtuner.tui_playback import coordinate_playback_start, coordinate_playback_stop
from fluxtuner.tui_podcast_transport import PodcastTransportPanel
from fluxtuner.tui_podcasts import PodcastPanel
from fluxtuner.tui_table import (
    add_playlist_columns,
    add_station_columns,
    ellipsize,
    next_table_key,
    reset_table_state,
    row_key_to_string,
    station_custom_tags,
    station_genre_tags,
)
from fluxtuner.tui_themes import (
    random_favorite_disabled_in_themes_message,
    theme_add_disabled_message,
    theme_apply_failed_message,
    theme_apply_status_message,
    theme_load_failed_message,
    theme_missing_status_message,
    theme_preview_failed_message,
    theme_preview_status_message,
    theme_remove_disabled_message,
    theme_saved_status_message,
)

logger = get_logger(__name__)
_WidgetT = TypeVar("_WidgetT", bound=Widget)


SHORTCUT_HELP_TEXT = """\
[b]Playback[/b]
  Space        Play / Stop
  x            Stop
  R            Record / Stop recording
  l            Play last station
  r            Random favorite
  + / -        Volume up / down
  m            Toggle mute
  Tab / Shift+Tab, Enter  Focus and activate local transport buttons

[b]Navigation[/b]
  ↑ / ↓        Move selection
  Enter        Play station / apply selected item
  Escape       Focus results
  /            Focus search

[b]Library[/b]
  f            Favorites
  h            History
  a            Add selected station to favorites
  Ctrl+N       Add station by name and URL
  Ctrl+R       Radio library
  Ctrl+K       Podcasts (Enter to play; Esc focuses episodes)
  Ctrl+L       Local MP3 view (Enter to play; Esc focuses tracks)
  Ctrl+O       Import M3U/M3U8/PLS station collection
  d            Delete favorite / remove playlist item
  e            Rename favorite
  g            Edit favorite tags
  u            Filter favorites by tag

[b]Playlists[/b]
  p            Playlists
  b            Add selected station to playlist
  n            New playlist

[b]Themes[/b]
  t            Themes
  y            Save current theme

[b]Application[/b]
  ?            Show / close this help
  q            Quit
"""


class ShortcutHelpScreen(ModalScreen[None]):
    """Modal help screen listing FluxTuner keyboard shortcuts."""

    BINDINGS = [
        Binding("escape", "close", "Close"),
        Binding("question_mark", "close", "Close", key_display="?"),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="shortcut-help-modal"):
            yield Static("Keyboard Shortcuts", id="shortcut-help-title")
            yield Static(SHORTCUT_HELP_TEXT, id="shortcut-help-body")
            yield Static("Press Esc or ? to close", id="shortcut-help-hint")
            yield Button("Close", id="close-shortcut-help", classes="primary-button")

    def action_close(self) -> None:
        self.dismiss()

    @on(Button.Pressed, "#close-shortcut-help")
    def close_from_button(self) -> None:
        self.dismiss()


class FluxTunerTUI(App[None]):
    """Textual application for FluxTuner."""

    view_mode = reactive("search", init=False)

    CSS = """
    #content { height: 1fr; }
    #library-navigation { height: 3; width: 100%; }
    #library-navigation Button { width: 1fr; min-width: 8; height: 3; }
    #library-navigation #themes { width: 12; }
    #radio-context { height: auto; width: 100%; }
    #radio-context #metadata {
        height: 1;
        min-height: 1;
        width: 100%;
        text-overflow: ellipsis;
        text-wrap: nowrap;
    }
    #record-stop { height: 1; min-height: 1; width: 100%; border: none; }
    #radio-context { display: none; }
    #record-stop { display: none; }
    #source-filter {
        width: 22;
        height: 3;
    }
    """

    BINDINGS = [
        Binding("space", "play_stop", "Play/Stop"),
        Binding("/", "focus_search", "Search"),
        Binding("f", "show_favorites", "Favorites"),
        Binding("question_mark", "show_shortcuts", "Help", key_display="?"),
        Binding("q", "quit", "Quit"),
        Binding("escape", "focus_station_list", "Results", show=False),
        Binding("enter", "activate_selected", "Play/apply", show=False),
        Binding("a", "add_selected", "Add", show=False),
        Binding("ctrl+n", "add_custom_station", "Add station", show=False),
        Binding("ctrl+r", "show_radio", "Radio", show=False),
        Binding("ctrl+k", "open_podcasts", "Podcasts", show=False),
        Binding("ctrl+l", "open_local_library", "Local library", show=False),
        Binding("ctrl+o", "import_stations", "Import stations", show=False),
        Binding("h", "show_history", "History", show=False),
        Binding("l", "play_last_station", "Last", show=False),
        Binding("d", "remove_selected", "Delete fav", show=False),
        Binding("e", "edit_favorite_name", "Rename fav", show=False),
        Binding("g", "edit_favorite_tags", "Tags", show=False),
        Binding("u", "filter_favorites_by_tag", "Filter tag", show=False),
        Binding("b", "add_to_playlist", "Add playlist", show=False),
        Binding("n", "new_playlist", "New playlist", show=False),
        Binding("r", "play_random_favorite", "Random", show=False),
        Binding("plus", "volume_up", "Vol+", show=False),
        Binding("minus", "volume_down", "Vol-", show=False),
        Binding("m", "toggle_mute", "Mute", show=False),
        Binding("x", "stop", "Stop", show=False),
        Binding("R", "toggle_recording", "Record", key_display="R", show=False),
        Binding("t", "show_themes", "Themes", show=False),
        Binding("p", "show_playlists", "Playlists", show=False),
        Binding("y", "save_theme", "Save theme", show=False),
    ]

    def __init__(self, theme: str | None = None, player_name: str = "mpv") -> None:
        self.active_theme = theme or DEFAULT_THEME
        self.theme_path = get_theme_path(self.active_theme)
        super().__init__(css_path=str(self.theme_path))
        self.player_backend_name = selected_player_name(player_name)
        self.profile_name = resolve_effective_profile_name()
        self.player = create_player(self.player_backend_name)
        self.player_capabilities = self.player.capabilities()
        self._local_library_scanner = LocalLibraryScanner()
        self._local_playback = LocalPlaybackCoordinator()
        self._podcast_playback = (
            NativePodcastPlayback(self.player) if isinstance(self.player, MpvController) else None
        )
        self._podcast_snapshot: dict[str, Any] = {}
        self._podcast_intent = 0
        self._local_snapshot: dict[str, Any] = {}
        self._local_shuffle = False
        self._local_repeat: RepeatMode = "off"
        self._local_shutdown = False
        self._playback_timer: Timer | None = None
        self.recording_backend = FfmpegRecorder()
        self.recording_available = self.recording_backend.is_available()
        self.recording_manager = RecordingManager(
            self.recording_backend,
            store=SqliteRecordingStore(profile_name=self.profile_name),
        )
        self.search_service = SearchService(capabilities=self.player_capabilities)
        self.usage_tracker = DataUsageTracker()
        self.current_artist = "—"
        self.current_track = "—"
        self.metadata_lifecycle = MetadataLifecycle()
        self.selected_station: dict[str, Any] | None = None
        self.selected_theme: str | None = None
        self.previewed_theme: str | None = None
        self.selected_tag: str | None = None
        self.selected_playlist: str | None = None
        self.active_playlist_name: str | None = None
        self.playing_station: dict[str, Any] | None = None
        self.last_station: dict[str, Any] | None = None
        self.restored_volume: int | None = None
        self.restored_muted: bool = False
        self.view_mode = "search"
        self._radio_context: (
            tuple[str, str, dict[str, Any] | None, str | None, str | None, str | None, str | None]
            | None
        ) = None
        self._mode_title = "Search"
        self._search_task: asyncio.Task[None] | None = None
        self._search_generation = 0
        self.pending_input_action: str | None = None
        self.favorite_tag_filter: str | None = None
        self.table_items: dict[str, tuple[str, Any]] = {}
        self.table_key_counter = 0

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="library-navigation"):
            yield Button("Radio", id="radio-open", classes="current-library")
            yield Button(
                "Music",
                id="music",
                disabled=not self.player_capabilities.supports_local_audio,
            )
            yield Button(
                "Podcasts",
                id="podcast-open",
                disabled=self._podcast_playback is None,
            )
            yield Button("Themes", id="themes")
        with Horizontal(id="toolbar"):
            yield Input(placeholder="Search by station name or genre/tag", id="query")
            yield Button("Search", id="search", classes="toolbar-button primary-button")
            yield Button("Favs", id="favorites", classes="toolbar-button")
            yield Button("History", id="history", classes="toolbar-button")
            yield Button("Random", id="random", classes="toolbar-button")
            yield Button("Playlists", id="playlists", classes="toolbar-button")
        with Horizontal(id="filters"):
            yield Label("Country", classes="filter-label")
            yield Input(placeholder="optional", id="country-filter")
            yield Label("Min kbps", classes="filter-label")
            yield Input(placeholder="0", id="bitrate-filter")
            yield Label("Source", classes="filter-label")
            yield Select(
                [(source.label, source.id) for source in discovery_sources()],
                value="radio-browser",
                allow_blank=False,
                id="source-filter",
            )
            yield Button(
                "Clear filters", id="clear-filters", classes="toolbar-button secondary-button"
            )
        with Horizontal(id="content"):
            yield DataTable(id="stations", cursor_type="row", zebra_stripes=True)
            yield LocalLibraryPanel(
                scanner=self._local_library_scanner,
                play=self.play_local_queue,
                back=self.action_close_local_library,
            )
            yield PodcastPanel(
                play=self.start_podcast,
                back=self.action_close_local_library,
                active=lambda: bool(self._podcast_playback and self._podcast_playback.session),
                intent=lambda: self._podcast_intent,
                timing=self._episode_timing,
            )
            with VerticalScroll(id="side-panel"):
                yield Static("Search", id="mode-title")
                yield Static(
                    "[b]Data usage[/b]\n0.0 MB session · 0.0 MB today · 0.0 MB/h est.",
                    id="data-usage",
                )
                yield Static("No station selected.", id="details")
                yield Button("● Record", id="record", classes="side-button warning-button")
                yield Button("Add fav", id="add-favorite", classes="side-button primary-button")
                yield Button(
                    "Remove fav", id="remove-favorite", classes="side-button warning-button"
                )
                yield Button(
                    "Rename fav", id="rename-favorite", classes="side-button secondary-button"
                )
                yield Button("Edit tags", id="edit-tags", classes="side-button secondary-button")
        with Vertical(id="radio-context"):
            yield Static("Artist: — · Track: —", id="metadata")
        yield Button("■ Stop recording", id="record-stop", classes="warning-button")
        yield PlayerDock(self.player_capabilities)
        yield Static(
            "Ready. Press Space play/stop, '/' search, 'f' favorites, '?' help, 'q' quit.",
            id="status",
        )
        yield Footer()

    def on_mount(self) -> None:
        # Apply the selected theme programmatically so runtime preview works reliably.
        try:
            apply_theme_runtime(self, self.active_theme)
            self.ensure_now_playing_layout()
        except Exception as exc:  # noqa: BLE001
            self.notify(theme_load_failed_message(exc), severity="warning", timeout=6)

        self.query_one("#local-back", Button).display = False
        self.query_one("#podcast-back", Button).display = False
        self.restore_playback_state()
        self.watch_view_mode(self.view_mode)
        self.query_one("#stations", DataTable).focus()
        self.update_now_playing()
        self.update_play_button()
        self.update_record_button()
        self._playback_timer = self.set_interval(1.5, self._playback_tick)
        self.set_status(f"Ready. Player backend: {self.player_backend_name}.")
        if self.last_station:
            self.update_details(self.last_station)
            self.set_status(
                f"Restored last station: {favorite_display_name(self.last_station)}. Press l to play it."
            )
        else:
            self.update_details(None)

    def on_unmount(self) -> None:
        self._local_shutdown = True
        if self._playback_timer is not None:
            self._playback_timer.stop()
            self._playback_timer = None
        if self._podcast_playback is not None:
            self._podcast_playback.finish()
        self._local_playback.clear()
        self.cancel_pending_search()
        self._cancel_metadata_request()
        with suppress(Exception):
            self.usage_tracker.stop()
        with suppress(Exception):
            if self.recording_manager.active_session is not None:
                self.recording_manager.stop()
        self.player.stop()

    def action_focus_search(self) -> None:
        if self.view_mode in ("local", "podcasts", "themes"):
            self.action_show_radio()
        self.query_one("#query", Input).focus()
        self.set_status(
            "Search focused. Type a query and press Enter. Press Escape to return to the main list."
        )

    def action_focus_station_list(self) -> None:
        if self.view_mode == "podcasts":
            self.query_one(PodcastPanel).focus_episodes()
            return
        if self.view_mode == "local":
            self.query_one("#local-tracks", DataTable).focus()
            self.set_status("Local library focused. Enter plays a track.")
            return
        self.query_one("#stations", DataTable).focus()
        if self.view_mode == "themes":
            self.set_status("Theme list focused. Use ↑/↓ to preview, Enter to apply, y to save.")
        elif self.view_mode == "history":
            self.set_status(
                "History focused. Use Enter to play, a to add again to favorites, f for favorites."
            )
        elif self.view_mode == "playlists":
            self.set_status(
                "Playlists focused. Enter/r smart plays, f opens playlist stations, n creates, d deletes persistent playlists."
            )
        elif self.view_mode == "playlist_stations":
            self.set_status(
                "Playlist stations focused. Enter plays, d removes from this persistent playlist, b adds selected to another playlist."
            )
        else:
            self.set_status(
                "Station list focused. Use Enter to play, f favorites, h history, p playlists, a add, r random."
            )

    def action_show_shortcuts(self) -> None:
        self.push_screen(ShortcutHelpScreen())
        self.set_status("Opened keyboard shortcuts help.")

    async def action_show_favorites(self) -> None:
        if self.view_mode == "playlists" and self.selected_playlist:
            await self.show_persistent_playlist_stations(self.selected_playlist)
            return
        if self.view_mode == "playlists" and self.selected_tag:
            await self.show_favorites(tag_filter=self.selected_tag)
            return
        await self.show_favorites()

    async def action_show_themes(self) -> None:
        await self.show_themes()

    async def action_show_history(self) -> None:
        await self.show_history()

    async def action_show_playlists(self) -> None:
        await self.show_playlists()

    def action_activate_selected(self) -> None:
        if self.view_mode == "podcasts":
            self.query_one(PodcastPanel).activate_cursor()
            return
        if self.view_mode == "local":
            self.query_one("#local-library", LocalLibraryPanel).activate_cursor()
            return
        if self.view_mode == "themes":
            self.apply_selected_theme()
            return
        if self.view_mode == "playlists":
            self.smart_play_selected_playlist_or_tag()
            return
        self.play_selected_station()

    def _custom_station_profile_id(self) -> int:
        db.init_db()
        name = self.profile_name
        if name is None:
            name = db.DEFAULT_PROFILE_NAME
        with db.connect() as conn:
            profile = get_profile_by_name(conn, name)
        if profile is None:
            raise ValueError("The current profile is unavailable.")
        return int(profile["id"])

    @on(Button.Pressed, "#music")
    def action_open_local_library(self) -> None:
        if self.view_mode == "local":
            self.action_focus_station_list()
            return
        if not self.player_capabilities.supports_local_audio:
            self.set_status("Local audio is not supported by this player backend.")
            return
        if self._local_shutdown:
            return
        try:
            profile_id = self._custom_station_profile_id()
            root = get_local_audio_directory(profile_id) or ripping_profile_directory(
                data_directory=DATA_DIR,
                profile_id=profile_id,
                rips_directory=get_storage_directory("rips_directory"),
            )
            profile_name = self.profile_name
            self.restore_active_theme_if_previewing()
            self.pending_input_action = None
            self._set_view_mode("local")
            self._clear_view_selection()
            self.active_playlist_name = None
            self.update_mode_title("Local audio library")
            panel = self.query_one("#local-library", LocalLibraryPanel)
            queue = self._local_playback.queue
            panel.mark_active(queue.current.path if queue else None)
            panel.open_library(
                root,
                profile_id,
                lambda: self.profile_name == profile_name and not self._local_shutdown,
                lambda directory: set_local_audio_directory(profile_id, directory),
            )
            self.set_status("Local library. Enter plays; radio navigation does not stop audio.")
        except Exception as exc:  # noqa: BLE001 - contained TUI profile failure.
            self.set_status(f"Could not open local library: {exc}")

    @on(Button.Pressed, "#podcast-open")
    def action_open_podcasts(self) -> None:
        if self.view_mode == "podcasts":
            self.action_focus_station_list()
            return
        if self._podcast_playback is None or self._local_shutdown:
            self.set_status("Podcasts require mpv.")
            return
        try:
            profile_id = self._custom_station_profile_id()
            profile_name = self.profile_name
            self.restore_active_theme_if_previewing()
            self.pending_input_action = None
            self._set_view_mode("podcasts")
            self._clear_view_selection()
            self.active_playlist_name = None
            self.update_mode_title("Podcasts")
            self.query_one(PodcastPanel).open_view(
                profile_id, lambda: self.profile_name == profile_name and not self._local_shutdown
            )
        except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
            self.set_status("Could not open podcasts: " + request_reason(exc))

    @on(Button.Pressed, "#radio-open")
    def action_show_radio(self) -> None:
        if self.view_mode == "themes":
            self.restore_active_theme_if_previewing()
            self.action_close_local_library()
            return
        if self.view_mode not in ("local", "podcasts"):
            self.action_focus_station_list()
            return
        saved = self._radio_context
        if saved is None or saved[0] == "themes":
            self.action_close_local_library()
            return
        mode, title, station, theme, tag, playlist, active_playlist = saved
        self._set_view_mode(mode)
        self.selected_station = station
        self.selected_theme = theme
        self.selected_tag = tag
        self.selected_playlist = playlist
        self.active_playlist_name = active_playlist
        self.update_mode_title(title)
        if station is not None:
            self.update_details(station)
        self.refresh_active_station_marker()
        self.update_record_button()
        self.action_focus_station_list()

    def action_close_local_library(self) -> None:
        self._set_view_mode("search")
        self.reset_station_table()
        self._clear_station_view_selection()
        self.update_mode_title("Search results")
        self.action_focus_search()

    def _native_presentation(self) -> NativePresentation:
        if self.view_mode == "podcasts":
            library = Library.PODCASTS
        elif self.view_mode == "local":
            library = Library.MUSIC
        else:
            library = Library.RADIO
        if self._podcast_playback is not None and self._podcast_playback.session is not None:
            source = AudioSource.PODCAST
        elif self._local_playback.session is not None:
            source = AudioSource.MUSIC
        elif self.playing_station is not None:
            source = AudioSource.RADIO
        else:
            source = AudioSource.IDLE
        return project_native(
            library,
            source,
            recording_active=self.recording_manager.active_session is not None,
            recording_available=self.recording_available,
            station_selected=self.selected_station is not None,
        )

    def watch_view_mode(self, mode: str) -> None:
        if not self.is_running:
            return
        local = mode == "local"
        podcasts = mode == "podcasts"
        presentation = self._native_presentation()
        radio = presentation.show_radio_tools
        radio_tools = radio and mode != "themes"
        for selector in ("#toolbar", "#filters"):
            self._playback_widget(selector, Widget).display = radio_tools
        self._playback_widget("#side-panel", Widget).display = radio
        self._playback_widget("#data-usage", Static).display = radio_tools
        for selector, active in (
            ("#radio-open", radio and mode != "themes"),
            ("#music", local),
            ("#podcast-open", podcasts),
            ("#themes", mode == "themes"),
        ):
            self._playback_widget(selector, Button).set_class(active, "current-library")
        self._playback_widget("#stations", DataTable).display = radio
        if not podcasts:
            self._playback_widget("#podcasts", PodcastPanel).leave_view()
        panel = self._playback_widget("#local-library", LocalLibraryPanel)
        if not local:
            panel.leave_library()
        self._playback_widget("#details", Static).display = radio
        for selector in ("#add-favorite", "#remove-favorite", "#rename-favorite", "#edit-tags"):
            self._playback_widget(selector, Button).display = radio_tools
        self.update_record_button()

    def action_import_stations(self) -> None:
        if getattr(self, "_m3u_import_open", False):
            return
        self.cancel_pending_search()
        try:
            profile_id = self._custom_station_profile_id()
        except Exception as exc:  # noqa: BLE001 - contained TUI profile failure.
            self.set_status(f"Could not import stations: {exc}")
            return

        self._m3u_import_open = True

        async def finished(outcome: M3UImportOutcome | None) -> None:
            self._m3u_import_open = False
            if outcome is None:
                return
            try:
                current = self._custom_station_profile_id() == profile_id
            except Exception:  # noqa: BLE001 - the captured import already completed.
                current = False
            result = outcome.result
            if current:
                await self.show_persistent_playlist_stations(outcome.name)
            self.set_status(
                f"Imported {result.added_to_playlist} station(s) into "
                f"'{outcome.name}'. {result.existing_favorites} already in favorites; "
                f"{result.already_in_playlist} already in playlist."
            )

        try:
            self.push_screen(
                M3UImportScreen(
                    profile_id=profile_id,
                    profile_is_current=lambda: self._custom_station_profile_id() == profile_id,
                ),
                finished,
            )
        except Exception:  # noqa: BLE001 - restore the dialog guard on mount failure.
            self._m3u_import_open = False
            raise

    def action_add_custom_station(self) -> None:
        self.cancel_pending_search()
        try:
            profile_id = self._custom_station_profile_id()
        except Exception as exc:  # noqa: BLE001 - contained TUI profile failure.
            self.set_status(f"Could not add station: {exc}")
            return

        async def finished(added: bool | None) -> None:
            if added is None:
                return
            await self.show_favorites()
            self.set_status(
                "Station added to favorites." if added else "Station is already in favorites."
            )

        self.push_screen(
            CustomStationScreen(
                profile_id=profile_id,
                profile_is_current=lambda: self._custom_station_profile_id() == profile_id,
            ),
            finished,
        )

    def action_add_selected(self) -> None:
        if self.view_mode == "themes":
            self.set_status(theme_add_disabled_message())
            return
        if self.view_mode == "playlists":
            self.set_status(
                "Playlist mode: press Enter/r to smart play, f to view stations, n to create a playlist."
            )
            return
        self.add_selected_to_favorites()

    async def action_remove_selected(self) -> None:
        if self.view_mode == "themes":
            self.set_status(theme_remove_disabled_message())
            return
        if self.view_mode == "playlists":
            await self.delete_selected_persistent_playlist()
            return
        if self.view_mode == "playlist_stations":
            await self.remove_selected_from_active_playlist()
            return
        await self.remove_selected_from_favorites()

    def action_edit_favorite_name(self) -> None:
        self.prepare_favorite_name_edit()

    def action_edit_favorite_tags(self) -> None:
        self.prepare_favorite_tags_edit()

    def action_filter_favorites_by_tag(self) -> None:
        self.prepare_favorites_tag_filter()

    def action_add_to_playlist(self) -> None:
        self.prepare_add_to_playlist()

    def action_new_playlist(self) -> None:
        self.prepare_new_playlist()

    def action_play_last_station(self) -> None:
        self.play_last_station()

    def action_play_random_favorite(self) -> None:
        if self.view_mode == "themes":
            self.set_status(random_favorite_disabled_in_themes_message())
            return
        if self.view_mode == "playlists":
            self.smart_play_selected_playlist_or_tag()
            return
        self.play_random_favorite()

    def action_play_stop(self) -> None:
        if (
            (self._podcast_playback is not None and self._podcast_playback.session is not None)
            or self._local_playback.session is not None
            or self.player.is_playing()
        ):
            self.stop_playback()
            return
        self.play_selected_station()

    def action_stop(self) -> None:
        self.stop_playback()

    def action_toggle_recording(self) -> None:
        self.toggle_recording()

    @on(Button.Pressed, "#dock-mute")
    def action_toggle_mute(self) -> None:
        if not self.player.supports_mute():
            self.set_status(f"{self.player_backend_name} does not support live mute.")
            return
        try:
            self.player.toggle_mute()
        except Exception as exc:  # noqa: BLE001
            self.set_status(f"Mute toggle failed: {exc}")
            return
        self.persist_player_state()
        self.update_now_playing()
        self.set_status("Toggled mute.")

    @on(Button.Pressed, "#dock-volume-up")
    def action_volume_up(self) -> None:
        try:
            self.player.volume_up()
        except Exception as exc:  # noqa: BLE001
            self.set_status(f"Volume up failed: {exc}")
            return
        self.persist_player_state()
        self.update_now_playing()
        self.set_status("Volume increased.")

    @on(Button.Pressed, "#dock-volume-down")
    def action_volume_down(self) -> None:
        try:
            self.player.volume_down()
        except Exception as exc:  # noqa: BLE001
            self.set_status(f"Volume down failed: {exc}")
            return
        self.persist_player_state()
        self.update_now_playing()
        self.set_status("Volume decreased.")

    def action_preview_theme(self) -> None:
        self.preview_selected_theme()

    def action_save_theme(self) -> None:
        self.save_active_theme()

    @on(Input.Submitted, "#query")
    async def search_from_input(self, event: Input.Submitted) -> None:
        self.cancel_pending_search()
        if self.pending_input_action:
            await self.handle_pending_input(event.value)
            return
        await self.search(event.value)

    @on(Input.Changed, "#query")
    def live_search_from_input(self, event: Input.Changed) -> None:
        if self.view_mode in ("local", "podcasts"):
            return
        if self.pending_input_action:
            return
        self.schedule_live_search(event.value)

    def _selected_discovery_source(self) -> str:
        selected = self.query_one("#source-filter", Select).value
        if isinstance(selected, str) and selected in source_ids():
            return selected
        raise ValueError("Unknown station discovery source.")

    @on(Select.Changed, "#source-filter")
    def discovery_source_changed(self, _event: Select.Changed) -> None:
        if self.view_mode in ("local", "podcasts"):
            return
        self.cancel_pending_search()
        self._set_view_mode("search")
        self.query_one("#stations", DataTable).clear(columns=True)
        self._clear_station_view_selection()
        self.update_mode_title("Search results")
        self.set_status("Discovery source changed. Search to refresh results.")

    @on(Input.Submitted, "#country-filter")
    async def search_from_country_filter(self, _event: Input.Submitted) -> None:
        if self.view_mode in ("local", "podcasts"):
            return
        self.cancel_pending_search()
        query = self.query_one("#query", Input).value
        await self.search(query)

    @on(Input.Submitted, "#bitrate-filter")
    async def search_from_bitrate_filter(self, _event: Input.Submitted) -> None:
        if self.view_mode in ("local", "podcasts"):
            return
        self.cancel_pending_search()
        query = self.query_one("#query", Input).value
        await self.search(query)

    @on(Button.Pressed, "#search")
    async def search_from_button(self) -> None:
        if self.view_mode in ("local", "podcasts"):
            return
        query = self.query_one("#query", Input).value
        self.cancel_pending_search()
        if self.pending_input_action:
            await self.handle_pending_input(query)
            return
        await self.search(query)

    @on(Button.Pressed, "#favorites")
    async def favorites_from_button(self) -> None:
        await self.show_favorites()

    @on(Button.Pressed, "#themes")
    async def themes_from_button(self) -> None:
        await self.show_themes()

    @on(Button.Pressed, "#history")
    async def history_from_button(self) -> None:
        await self.show_history()

    @on(Button.Pressed, "#playlists")
    async def playlists_from_button(self) -> None:
        await self.show_playlists()

    @on(Button.Pressed, "#clear-filters")
    def clear_filters_from_button(self) -> None:
        self.query_one("#country-filter", Input).value = ""
        self.query_one("#bitrate-filter", Input).value = ""
        self.favorite_tag_filter = None
        self.set_status("Filters cleared. Type or press Enter in search to refresh results.")

    @on(Button.Pressed, "#random")
    def random_from_button(self) -> None:
        self.play_random_favorite()

    @on(Button.Pressed, "#stop")
    def stop_from_button(self) -> None:
        self.stop_playback()

    @on(Button.Pressed, "#play")
    def play_from_button(self) -> None:
        self.action_play_stop()

    @on(Button.Pressed, "#record")
    def record_from_button(self) -> None:
        if self._native_presentation().enable_record_start:
            self.toggle_recording()

    @on(Button.Pressed, "#record-stop")
    def stop_recording_from_button(self) -> None:
        if self.recording_manager.active_session is not None:
            self.stop_recording()

    @on(Button.Pressed, "#add-favorite")
    def add_favorite_from_button(self) -> None:
        self.add_selected_to_favorites()

    @on(Button.Pressed, "#remove-favorite")
    async def remove_favorite_from_button(self) -> None:
        await self.remove_selected_from_favorites()

    @on(Button.Pressed, "#rename-favorite")
    def rename_favorite_from_button(self) -> None:
        self.prepare_favorite_name_edit()

    @on(Button.Pressed, "#edit-tags")
    def edit_tags_from_button(self) -> None:
        self.prepare_favorite_tags_edit()

    def _clear_view_selection(self) -> None:
        self.selected_station = None
        self.selected_theme = None
        self.selected_tag = None
        self.selected_playlist = None

    def _set_view_mode(self, mode: str) -> None:
        if mode in ("local", "podcasts") and self.view_mode not in ("local", "podcasts"):
            self._radio_context = (
                self.view_mode,
                self._mode_title,
                self.selected_station,
                self.selected_theme,
                self.selected_tag,
                self.selected_playlist,
                self.active_playlist_name,
            )
        elif mode not in ("local", "podcasts"):
            self._radio_context = None
        if mode != "search":
            self.cancel_pending_search()
        self.view_mode = mode

    def _clear_station_view_selection(self) -> None:
        self._clear_view_selection()
        self.active_playlist_name = None
        self.update_details(None)

    def _enter_playlists_view(self) -> None:
        self._set_view_mode("playlists")
        self.active_playlist_name = None

    def _enter_playlist_stations_view(self, playlist_name: str) -> None:
        self._set_view_mode("playlist_stations")
        self.active_playlist_name = playlist_name

    def _clear_playlist_station_selection(self, playlist_name: str) -> None:
        self.selected_station = None
        self.selected_theme = None
        self.selected_tag = None
        self.selected_playlist = playlist_name
        self.update_details(None)

    def _enter_themes_view(self) -> None:
        self._set_view_mode("themes")

    def _clear_theme_selection(self) -> None:
        self.selected_station = None
        self.selected_tag = None

    def _select_station(
        self,
        station: dict[str, Any],
        *,
        preserve_playlist: bool = False,
    ) -> None:
        self.selected_station = station
        self.selected_theme = None
        self.selected_tag = None
        if not preserve_playlist:
            self.selected_playlist = None

    def _select_theme(self, theme_name: str) -> None:
        self.selected_theme = theme_name
        self.selected_station = None
        self.selected_tag = None
        self.selected_playlist = None

    def _select_playlist(self, playlist_name: str) -> None:
        self.selected_playlist = playlist_name
        self.selected_tag = None
        self.selected_station = None
        self.selected_theme = None

    def _select_tag(self, tag: str) -> None:
        self.selected_tag = tag
        self.selected_playlist = None
        self.selected_station = None
        self.selected_theme = None

    @on(DataTable.RowHighlighted, "#stations")
    def item_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if self.view_mode in ("local", "podcasts"):
            return
        payload = self.selected_payload_from_event(event)
        if not payload:
            return
        kind, item_payload = payload
        if kind == "station":
            self._select_station(
                item_payload,
                preserve_playlist=self.view_mode == "playlist_stations",
            )
            self.update_details(item_payload)
            self.update_play_button()
        elif kind == "theme":
            self._select_theme(item_payload)
            self.update_theme_details(item_payload)
            self.preview_theme(item_payload, announce=False)
        elif kind == "playlist":
            self._select_playlist(item_payload["name"])
            self.update_persistent_playlist_details(item_payload["name"], item_payload["count"])
        elif kind == "tag":
            self._select_tag(item_payload["tag"])
            self.update_playlist_details(item_payload["tag"], item_payload["count"])
        self.update_record_button()

    @on(DataTable.RowSelected, "#stations")
    def item_selected(self, event: DataTable.RowSelected) -> None:
        if self.view_mode in ("local", "podcasts"):
            return
        payload = self.selected_payload_from_event(event)
        if not payload:
            return
        kind, item_payload = payload
        if kind == "station":
            self.selected_station = item_payload
            self.selected_theme = None
            self.update_details(item_payload)
            self.update_play_button()
            self.play_selected_station()
        elif kind == "theme":
            self.selected_theme = item_payload
            self.apply_selected_theme()
        elif kind == "playlist":
            self.selected_playlist = item_payload["name"]
            self.smart_play_selected_playlist_or_tag()
        elif kind == "tag":
            self.selected_tag = item_payload["tag"]
            self.smart_play_selected_playlist_or_tag()

    def cancel_pending_search(self) -> None:
        self._search_generation = getattr(self, "_search_generation", 0) + 1
        if self._search_task and not self._search_task.done():
            self._search_task.cancel()
        self._search_task = None

    def schedule_live_search(self, query: str) -> None:
        query = query.strip()
        self.cancel_pending_search()

        if not query:
            self.set_status(
                "Type at least 3 characters to search, or press Enter for an exact short search."
            )
            return

        if len(query) < 3:
            self.set_status("Keep typing... live search starts at 3 characters.")
            return

        self._search_task = asyncio.create_task(self._debounced_search(query))

    async def _debounced_search(self, query: str) -> None:
        try:
            await asyncio.sleep(0.55)
            current_query = self.query_one("#query", Input).value.strip()
            if current_query == query:
                await self.search(query, live=True)
        except asyncio.CancelledError:
            return

    async def search(self, query: str, live: bool = False) -> None:
        self.restore_active_theme_if_previewing()
        query = query.strip()
        country = self.query_one("#country-filter", Input).value.strip()
        min_bitrate_raw = self.query_one("#bitrate-filter", Input).value.strip()

        if not query and not country and not min_bitrate_raw:
            self.set_status("Type a station name/genre, or use country/min kbps filters.")
            return

        self._search_generation = getattr(self, "_search_generation", 0) + 1
        generation = self._search_generation
        self._set_view_mode("search")
        self._search_task = None
        self.update_mode_title("Search results")
        self.set_status(f"Live searching: {query} ..." if live else f"Searching: {query} ...")
        list_view = self.query_one("#stations", DataTable)
        list_view.clear(columns=True)
        self._clear_station_view_selection()

        try:
            min_bitrate = None
            if min_bitrate_raw:
                try:
                    min_bitrate = int(min_bitrate_raw)
                except ValueError:
                    self.set_status("Min kbps must be a number.")
                    return
            source = self._selected_discovery_source()
            request = SearchRequest(
                query=query,
                country=country or None,
                min_bitrate=min_bitrate,
                limit=50,
                source=source,
            )
            if source == "radio-browser":
                result = await asyncio.to_thread(self.search_service.search, request)
            else:
                result = await asyncio.to_thread(
                    search_desktop_stations,
                    request,
                    profile_name=self.profile_name,
                    capabilities=self.player_capabilities,
                )
            if generation != self._search_generation or self.view_mode != "search":
                return
            stations = discovery_result_stations(result)
        except Exception as exc:  # noqa: BLE001
            if generation != self._search_generation or self.view_mode != "search":
                return
            self.set_status(f"Search failed: {exc}")
            self.notify(f"Search failed: {exc}", severity="error")
            return

        await self.populate_station_list(stations)
        if generation != self._search_generation or self.view_mode != "search":
            return
        if not live:
            self.query_one("#stations", DataTable).focus()
        filters = []
        if country:
            filters.append(f"country={country}")
        if min_bitrate_raw:
            filters.append(f"min={min_bitrate_raw}kbps")
        suffix = f" ({', '.join(filters)})" if filters else ""
        prefix = "Live search" if live else "Found"
        compatibility_suffix = ""
        if result.unsupported_count:
            compatibility_suffix = (
                f" · filtered {result.unsupported_count} unsupported for {self.player_backend_name}"
            )
        warnings = provider_warnings(result)
        catalog_suffix = f" · {warnings}" if warnings else ""
        self.set_status(
            f"{prefix}: {len(stations)} station(s) for: {query}{suffix}"
            f"{compatibility_suffix}{catalog_suffix}"
        )

    async def show_favorites(self, tag_filter: str | None = None) -> None:
        self.restore_active_theme_if_previewing()
        self._set_view_mode("favorites")
        self.favorite_tag_filter = tag_filter
        title = "Favorites" if not tag_filter else f"Favorites · tag: {tag_filter}"
        self.update_mode_title(title)
        favorites = (
            filter_favorites_by_tag(tag_filter, profile_name=self.profile_name)
            if tag_filter
            else load_favorites(profile_name=self.profile_name)
        )
        favorites = sorted(favorites, key=lambda item: favorite_display_name(item).lower())
        list_view = self.query_one("#stations", DataTable)
        list_view.clear(columns=True)
        self._clear_station_view_selection()
        await self.populate_station_list(favorites)
        self.query_one("#stations", DataTable).focus()
        if tag_filter:
            self.set_status(f"Loaded {len(favorites)} favorite station(s) tagged '{tag_filter}'.")
        else:
            tags = all_favorite_tags(profile_name=self.profile_name)
            suffix = f" Tags: {', '.join(tags[:8])}" if tags else " Add tags with g."
            self.set_status(f"Loaded {len(favorites)} favorite station(s).{suffix}")

    async def show_history(self) -> None:
        self.restore_active_theme_if_previewing()
        self._set_view_mode("history")
        self.update_mode_title("Recently played")
        history = load_history(profile_name=self.profile_name)
        list_view = self.query_one("#stations", DataTable)
        list_view.clear(columns=True)
        self._clear_station_view_selection()
        await self.populate_station_list(history)
        self.query_one("#stations", DataTable).focus()
        self.set_status(f"Loaded {len(history)} recently played station(s).")

    async def show_playlists(self) -> None:
        self.restore_active_theme_if_previewing()
        self._enter_playlists_view()
        self.update_mode_title("Playlists")
        manual_counts = playlist_counts(profile_name=self.profile_name)
        tag_counts = get_tag_counts(profile_name=self.profile_name)
        table = self.reset_playlist_table()
        self._clear_view_selection()

        if not manual_counts and not tag_counts:
            table.add_row(
                "Info",
                "No playlists yet",
                "0",
                "Create persistent playlists with n, or add tags to favorites with g.",
                key="empty-playlists",
            )
            self.query_one("#details", Static).update(
                "[b]Playlists[/b]\n\n"
                "Create persistent playlists with [b]n[/b], or add tags to favorites with [b]g[/b] to get dynamic playlists."
            )
            table.focus()
            self.set_status("No playlists yet. Press n to create one, or tag favorites with g.")
            return

        first_actionable_key: str | None = None
        for name, count in manual_counts:
            key = self.next_table_key("playlist")
            self.add_table_payload(key, "playlist", {"name": name, "count": count})
            table.add_row(
                "Persistent",
                Text(str(name)),
                str(count),
                "Manual playlist saved in your library",
                key=key,
            )
            first_actionable_key = first_actionable_key or key

        for tag, count in tag_counts:
            key = self.next_table_key("tag")
            self.add_table_payload(key, "tag", {"tag": tag, "count": count})
            table.add_row(
                "Dynamic",
                Text(f"#{tag}"),
                str(count),
                "Generated automatically from favorite tags",
                key=key,
            )
            first_actionable_key = first_actionable_key or key

        if first_actionable_key:
            table.move_cursor(row=0)
            kind, payload = self.table_items[first_actionable_key]
            if kind == "playlist":
                self._select_playlist(payload["name"])
                self.update_persistent_playlist_details(payload["name"], payload["count"])
            elif kind == "tag":
                self._select_tag(payload["tag"])
                self.update_playlist_details(payload["tag"], payload["count"])

        table.focus()
        self.set_status(
            "Playlists loaded. Enter/r smart plays, f opens stations, n creates, d deletes persistent playlists."
        )

    async def show_themes(self) -> None:
        self._enter_themes_view()
        self.update_mode_title("Themes")
        table = self.reset_playlist_table()
        self._clear_theme_selection()
        themes = list_themes()

        for theme_name in themes:
            key = self.next_table_key("theme")
            self.add_table_payload(key, "theme", theme_name)
            status = "active" if theme_name == self.active_theme else "available"
            table.add_row(
                "Theme",
                Text(theme_name),
                status,
                Text(Path(get_theme_path(theme_name)).name),
                key=key,
            )

        if themes:
            table.move_cursor(row=0)
            self.selected_theme = themes[0]
            self.update_theme_details(themes[0])
        else:
            self.selected_theme = None
            self.query_one("#details", Static).update("[b]Themes[/b]\nNo themes found.")

        table.focus()
        self.set_status(
            "Theme selector. Highlight previews temporarily. Press Enter to apply, y to save active theme."
        )

    async def populate_station_list(self, stations: list[dict[str, Any]]) -> None:
        table = self.reset_station_table()
        if not stations:
            table.add_row("", "No stations available", "", "", "", "", "", "", key="empty-stations")
            return

        for station in stations:
            self.add_station_table_row(table, station)

        table.move_cursor(row=0)
        first_key = next(iter(self.table_items), None)
        if first_key:
            kind, payload = self.table_items[first_key]
            if kind == "station":
                self.selected_station = payload
                self.update_details(payload)

    def reset_station_table(self) -> DataTable:
        """Reset the main table for station-like rows."""
        table = self.query_one("#stations", DataTable)
        table.clear(columns=True)
        self.table_items, self.table_key_counter = reset_table_state()
        add_station_columns(table)
        return table

    def reset_playlist_table(self) -> DataTable:
        """Reset the main table for playlist/theme rows."""
        table = self.query_one("#stations", DataTable)
        table.clear(columns=True)
        self.table_items, self.table_key_counter = reset_table_state()
        add_playlist_columns(table)
        return table

    def next_table_key(self, prefix: str) -> str:
        key, self.table_key_counter = next_table_key(prefix, self.table_key_counter)
        return key

    def add_table_payload(self, key: str, kind: str, payload: Any) -> None:
        self.table_items[str(key)] = (kind, payload)

    def row_key_to_string(self, row_key: Any) -> str:
        return row_key_to_string(row_key)

    def selected_payload_from_event(self, event: Any) -> tuple[str, Any] | None:
        if self.view_mode in {"local", "podcasts"}:
            return None
        key = self.row_key_to_string(getattr(event, "row_key", ""))
        return self.table_items.get(key)

    def station_short_id(self, station: dict[str, Any]) -> str:
        return core_station_short_id(station)

    def station_genre_tags(self, station: dict[str, Any], max_length: int = 42) -> str:
        return station_genre_tags(station, max_length)

    def station_custom_tags(self, station: dict[str, Any], max_length: int = 28) -> str:
        return station_custom_tags(station, max_length)

    def station_marker(self, station: dict[str, Any]) -> str:
        marker_parts: list[str] = []
        if self.station_url(station) == self.current_station_url():
            marker_parts.append("▶")
        if self._favorite_for_station(station):
            marker_parts.append("★")
        if not self.station_supported(station):
            marker_parts.append("!")
        return "".join(marker_parts)

    def station_supported(self, station: dict[str, Any] | None) -> bool:
        return station_is_supported(station, self.player_capabilities)

    def supported_stations(self, stations: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return filter_supported_stations(stations, self.player_capabilities)

    def add_station_table_row(self, table: DataTable, station: dict[str, Any]) -> None:
        key = self.next_table_key("station")
        self.add_table_payload(key, "station", station)
        marker = self.station_marker(station)
        name = ellipsize(favorite_display_name(station), 40)
        table.add_row(
            Text(str(marker)),
            Text(str(name)),
            Text(str(self.station_short_id(station))),
            Text(str(ellipsize(station_country(station), 14))),
            Text(str(self.station_genre_tags(station, max_length=32))),
            Text(str(station_codec(station))),
            Text(str(station_bitrate(station) or "-")),
            Text(str(self.station_custom_tags(station, max_length=22))),
            key=key,
        )

    def refresh_active_station_marker(self) -> None:
        queue = self._local_playback.queue
        self._playback_widget("#local-library", LocalLibraryPanel).mark_active(
            queue.current.path if queue else None
        )
        try:
            table = self._playback_widget("#stations", DataTable)
            for key, (kind, payload) in self.table_items.items():
                if kind != "station":
                    continue
                marker = self.station_marker(payload)
                try:
                    table.update_cell(key, "marker", marker)
                except Exception:  # noqa: BLE001
                    return
        except Exception:  # noqa: BLE001
            return

    def _refresh_current_station_view_after_marker_change(self) -> None:
        if self.view_mode not in {"search", "favorites", "history", "playlist_stations"}:
            return

        async def refresh_view() -> None:
            selected_url = (
                self.station_url(self.selected_station) if self.selected_station else None
            )

            if self.view_mode == "favorites":
                await self.show_favorites(tag_filter=self.favorite_tag_filter)
            elif self.view_mode == "playlist_stations" and self.active_playlist_name:
                await self.show_persistent_playlist_stations(self.active_playlist_name)
            elif self.view_mode in {"search", "history"}:
                stations = [
                    payload for kind, payload in self.table_items.values() if kind == "station"
                ]
                await self.populate_station_list(stations)

            if selected_url:
                self._select_station_by_url(selected_url)

        self.call_later(lambda: asyncio.create_task(refresh_view()))

    def _select_station_by_url(self, station_url: str) -> None:
        table = self.query_one("#stations", DataTable)
        for row_index, (_unused_key, (kind, payload)) in enumerate(self.table_items.items()):
            if kind != "station":
                continue
            if self.station_url(payload) != station_url:
                continue
            self.selected_station = payload
            self.update_details(payload)
            self.update_play_button()
            with suppress(Exception):
                table.move_cursor(row=row_index)
            return

    def play_selected_station(self) -> None:
        if self.view_mode == "podcasts":
            self.query_one(PodcastPanel).activate_cursor()
            return
        if self.view_mode == "local":
            self.query_one("#local-library", LocalLibraryPanel).activate_cursor()
            return
        if self.view_mode == "themes":
            self.apply_selected_theme()
            return
        if self.view_mode == "playlists":
            self.smart_play_selected_playlist_or_tag()
            return

        if not self.selected_station:
            self.set_status("No station selected.")
            return

        self.play_station(self.selected_station)

    def play_station(self, station: dict[str, Any]) -> bool:
        # Do not discard an active source for an unsupported or empty station.
        if self.station_supported(station) and self.station_url(station):
            self._podcast_intent += 1
            if (
                self._podcast_playback is not None
                and self._podcast_playback.session is not None
                and not self._finish_podcast("Switching to radio…")
            ):
                return False
        # Do not discard local playback for an unsupported or empty station.
        switching_local = (
            self._local_playback.session is not None
            and self.station_supported(station)
            and bool(self.station_url(station))
        )
        if switching_local and not self._finish_local_playback("Switching to radio…"):
            return False
        result = coordinate_playback_start(
            station,
            player=self.player,
            player_backend_name=self.player_backend_name,
            profile_name=self.profile_name,
            station_supported=self.station_supported,
            station_url=self.station_url,
            start_usage_tracking=self._start_usage_tracking,
            add_history_entry=add_history,
            apply_restored_preferences=self.apply_restored_playback_preferences,
            persist_playback_state=self.persist_player_state,
        )
        if not result.success:
            if switching_local:
                self._finish_local_playback(result.status)
            else:
                self.set_status(result.status)
            if result.error_notification:
                self.notify(result.error_notification, severity="error")
            return False

        self._cancel_metadata_request()
        self.playing_station = result.station
        self.last_station = result.station
        self._clear_metadata()
        self.metadata_lifecycle.allow_immediate_poll()
        self.update_now_playing()
        self.refresh_active_station_marker()
        self._refresh_current_station_view_after_marker_change()
        self.update_play_button()
        self.set_status(result.status)
        return True

    def _playback_widget(self, selector: str, expected_type: type[_WidgetT]) -> _WidgetT:
        """Playback continues while a modal is the active Textual screen."""
        return self.screen_stack[0].query_one(selector, expected_type)

    def _local_status(self, message: str) -> None:
        self._playback_widget("#status", Static).update(Text(literal_path(message)))

    def play_local_queue(self, queue: LocalQueue, *, automatic: bool = False) -> bool:
        """Validate before switching; one synchronous event-loop owner of mpv."""
        if self._local_shutdown or not self.player_capabilities.supports_local_audio:
            return False
        try:
            resolve_local_mp3(queue.current.path, root=queue.root)
        except (OSError, RuntimeError) as exc:
            if automatic:
                self._finish_local_playback(f"Local playback failed: {exc}")
            else:
                self._local_status(f"Local playback failed: {exc}")
            return False

        if not automatic and (queue.shuffle, queue.repeat) != (
            self._local_shuffle,
            self._local_repeat,
        ):
            queue = queue.with_modes(self._local_shuffle, self._local_repeat)

        if not automatic:
            self._podcast_intent += 1
        if (
            self._podcast_playback is not None
            and self._podcast_playback.session is not None
            and not self._finish_podcast("Switching to local audio…")
        ):
            return False
        self._local_playback.clear()
        self._local_snapshot = {}
        self._cancel_metadata_request()
        self.playing_station = None
        self._clear_metadata()
        try:
            self.player.stop()
            self.usage_tracker.stop()
            self.player.play_queued_file(queue.current.path, root=queue.root)
            self.apply_restored_playback_preferences()
        except Exception as exc:  # noqa: BLE001 - clean up partial backend starts.
            self._finish_local_playback(f"Local playback failed: {exc}")
            return False

        self._local_playback.activate(queue)
        self._local_shuffle, self._local_repeat = queue.shuffle, queue.repeat
        self._local_snapshot = {"playing": True}
        self.refresh_active_station_marker()
        self._render_local_playback()
        self._local_status(f"Playing local audio: {queue.current.title}")
        return True

    def _finish_local_playback(self, status: str) -> bool:
        """Consume a local session before stopping; never advance on failure."""
        self._local_playback.clear()
        self._local_snapshot = {}
        self.playing_station = None
        self._cancel_metadata_request()
        stopped = True
        try:
            self.player.stop()
        except Exception as exc:  # noqa: BLE001 - expose cleanup failures.
            status = f"{status}; stop failed: {exc}"
            stopped = False
        with suppress(Exception):
            self.usage_tracker.stop()
        self._clear_metadata()
        self.refresh_active_station_marker()
        self._render_local_playback(stop_failed=not stopped)
        self._local_status(status)
        return stopped

    def start_podcast(
        self, profile_id: int, episode_id: int, url: str, demuxer: str, restart: bool
    ) -> bool:
        """The serialized application owns every source switch and player command."""
        playback = self._podcast_playback
        if self._local_shutdown or playback is None:
            return False
        try:
            if self._custom_station_profile_id() != profile_id:
                raise ValueError("Profile changed.")
            with closing(db.connect()) as conn:
                episode = podcast_playback.validate_episode(conn, profile_id, episode_id, url)
        except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
            self._local_status("Podcast unavailable: " + request_reason(exc))
            return False
        self._podcast_intent += 1
        if playback.session is not None:
            if not self._finish_podcast("Switching podcast…"):
                return False
        elif self._local_playback.session is not None:
            if not self._finish_local_playback("Switching to podcast…"):
                return False
        else:
            try:
                self.player.stop()
            except (ValueError, RuntimeError, OSError) as exc:
                self._local_status("Could not stop previous source: " + request_reason(exc))
                return False
        self._cancel_metadata_request()
        self.playing_station = None
        self._clear_metadata()
        with suppress(Exception):
            self.usage_tracker.stop()
        self.refresh_active_station_marker()
        self._podcast_snapshot = {"playing": True}
        try:
            playback.start(profile_id, episode_id, episode["title"], url, demuxer, restart=restart)
            self.apply_restored_playback_preferences()
        except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
            self._finish_podcast("Could not start podcast: " + request_reason(exc), sample=False)
            return False
        self._render_podcast()
        self._local_status("Starting podcast…")
        return True

    def _episode_timing(
        self, profile_id: int, row: sqlite3.Row
    ) -> tuple[float | None, float | None, bool]:
        playback = self._podcast_playback
        if playback is None:
            return row["position_seconds"], row["duration_seconds"], False
        return playback.episode_timing(profile_id, row)

    def _podcast_sample(self, session: PodcastSession, state: dict[str, Any]) -> None:
        if self._podcast_playback is None or self._podcast_playback.session is not session:
            return
        self._podcast_snapshot = dict(state)
        self._render_podcast()
        self._playback_widget("#podcasts", PodcastPanel).update_active_episode(
            session.profile_id, session.episode_id
        )

    def _render_podcast(self) -> None:
        playback = self._podcast_playback
        session = playback.session if playback is not None else None
        if session is None:
            return
        state = self._podcast_snapshot
        now = Text("Now Playing\n", style="bold")
        now.append(literal_path(session.title), style="not bold")
        now.append("\nPodcast · mpv", style="not bold")
        self._playback_widget("#now-playing", Static).update(now)
        self._playback_widget("#data-usage", Static).update(
            "[b]Data usage[/b]\nPodcast · not radio usage"
        )
        self._playback_widget("#podcast-transport", PodcastTransportPanel).project(session, state)
        self._render_player_state(state, "paused" if state.get("paused") else "playing")
        self._playback_widget("#play", Button).label = "■ Stop"
        self.update_record_button()

    def _finish_podcast(
        self, status: str, *, sample: bool = True, listened: bool | None = None
    ) -> bool:
        playback = self._podcast_playback
        if playback is None:
            return True
        saved = playback.finish(sample=sample, listened=listened)
        stopped = True
        try:
            self.player.stop()
        except (ValueError, RuntimeError, OSError):
            stopped = False
            status += " Player cleanup failed."
        if saved is False:
            status += " Could not save final podcast progress."
        self._podcast_snapshot = {}
        self._playback_widget("#podcast-transport", PodcastTransportPanel).project(None, {})
        self.update_now_playing()
        self._playback_widget("#play", Button).label = "▶ Play" if stopped else "■ Stop"
        self.update_record_button()
        panel = self._playback_widget("#podcasts", PodcastPanel)
        try:
            panel.reload_episodes()
        except (ValueError, RuntimeError, OSError, sqlite3.Error):
            status += " Could not refresh episode list."
        self._local_status(status)
        return stopped and saved is not False

    @on(Button.Pressed, "#podcast-pause")
    def podcast_pause(self) -> None:
        playback = self._podcast_playback
        if playback is not None and playback.session is not None and not playback.pause():
            self._local_status("Podcast pause/resume not confirmed.")

    @on(Button.Pressed, "#podcast-backward")
    def podcast_backward(self) -> None:
        self._podcast_seek(-10.0)

    @on(Button.Pressed, "#podcast-forward")
    def podcast_forward(self) -> None:
        self._podcast_seek(10.0)

    @on(Button.Pressed, "#podcast-restart")
    def podcast_restart(self) -> None:
        self._podcast_seek(None)

    def _podcast_seek(self, delta: float | None) -> None:
        playback = self._podcast_playback
        session = playback.session if playback is not None else None
        if playback is None or session is None or not self._podcast_snapshot.get("seekable"):
            return
        position, duration = session.last_sample, session.duration
        if position is None or duration is None:
            return
        target = 0.0 if delta is None else max(0.0, min(position + delta, duration))
        if not playback.seek(session, target):
            self._local_status("Podcast seek not confirmed; may still take effect.")

    def _playback_tick(self) -> None:
        """Keep the existing 1.5 s timer; poll local sessions only here."""
        if self._local_shutdown:
            return
        if self._podcast_playback is not None and self._podcast_playback.session is not None:
            pod = self._podcast_playback.poll(self._podcast_sample, self._local_status)
            if not pod.active and pod.message is not None:
                self._finish_podcast(
                    pod.message, sample=False, listened=True if pod.listened else None
                )
            return
        session = self._local_playback.session
        if session is None:
            self.update_now_playing()
            return
        result = self._local_playback.poll(session, self.player)
        if result.status is LocalPollStatus.PLAYING:
            self._local_snapshot = result.snapshot or {}
            self._render_local_playback()
        elif result.status is LocalPollStatus.ADVANCE:
            if result.next_queue is None:
                self._finish_local_playback("Local playback failed: missing next track.")
            else:
                self.play_local_queue(result.next_queue, automatic=True)
        elif result.status is LocalPollStatus.ENDED:
            self._finish_local_playback("Local queue finished.")
        elif result.status is LocalPollStatus.FAILED:
            self._finish_local_playback(result.error or "Local playback failed.")
        # STALE and RETRY preserve the last projection, without more IPC.

    def _render_local_playback(self, *, stop_failed: bool = False) -> None:
        """Project the last confirmed state without querying the player again."""
        queue = self._local_playback.queue
        now = Text("Now Playing\n", style="bold")
        if queue is None:
            now.append("Nothing playing yet.", style="not bold")
            self._update_usage_display()
        else:
            now.append(literal_path(queue.current.title), style="not bold")
            now.append(f"\nLocal MP3 · {queue.cursor + 1}/{len(queue.order)}", style="not bold")
            self._playback_widget("#data-usage", Static).update(
                "[b]Data usage[/b]\nLocal audio · no radio streaming"
            )
        now_widget = self._playback_widget("#now-playing", Static)
        now_widget.update(now)
        state = self._local_snapshot
        self._playback_widget("#local-transport", LocalTransportPanel).project(
            queue, state, self.player_capabilities
        )
        if queue is None:
            state_text = "stop failed" if stop_failed else "stopped"
        else:
            state_text = "paused" if state.get("paused") else "playing"
        self._render_player_state(state, state_text)
        self._playback_widget("#play", Button).label = (
            "■ Stop" if queue or stop_failed else "▶ Play"
        )
        self.update_record_button()

    @on(Button.Pressed, "#local-prev")
    def local_previous(self) -> None:
        if self._local_shutdown or self._local_playback.session is None:
            return
        position, _ = local_timing(self._local_snapshot)
        if position is not None and position >= 3 and self.player_capabilities.supports_local_seek:
            self.local_seek(0.0)
        else:
            self.local_navigate(-1)

    @on(Button.Pressed, "#local-next")
    def local_next(self) -> None:
        self.local_navigate(1)

    def local_navigate(self, direction: int) -> None:
        if self._local_shutdown:
            return
        target = self._local_playback.navigation_target(direction)
        if target is not None:
            self.play_local_queue(target, automatic=True)

    @on(Button.Pressed, "#local-pause")
    def local_pause(self) -> None:
        if (
            self._local_shutdown
            or self._local_playback.session is None
            or not self.player_capabilities.supports_pause
        ):
            return
        try:
            self.player.toggle_pause()
        except LocalIPCTimeout:
            self._local_status("Pause / resume not confirmed; may still take effect.")
            return
        except Exception as exc:  # noqa: BLE001 - do not retry an uncertain IPC command.
            self._local_status(f"Pause / resume failed: {exc}")
            return
        # Acknowledged command; the regular poll will reconcile the projection.
        self._local_snapshot = {
            **self._local_snapshot,
            "paused": not bool(self._local_snapshot.get("paused")),
        }
        self._render_local_playback()

    @on(Button.Pressed, "#local-backward")
    def local_backward(self) -> None:
        self.local_seek_relative(-10.0)

    @on(Button.Pressed, "#local-forward")
    def local_forward(self) -> None:
        self.local_seek_relative(10.0)

    @on(Button.Pressed, "#local-restart")
    def local_restart(self) -> None:
        self.local_seek(0.0)

    def local_seek_relative(self, delta: float) -> None:
        position, _ = local_timing(self._local_snapshot)
        if position is not None:
            self.local_seek(position + delta)

    def local_seek(self, seconds: float) -> None:
        position, duration = local_timing(self._local_snapshot)
        if (
            self._local_shutdown
            or self._local_playback.session is None
            or not self.player_capabilities.supports_local_seek
            or position is None
            or duration is None
            or not math.isfinite(seconds)
        ):
            return
        target = max(0.0, min(seconds, duration))
        try:
            self.player.seek_local(target)
        except LocalIPCTimeout:
            self._local_status("Seek not confirmed; may still take effect.")
            return
        except Exception as exc:  # noqa: BLE001 - no mutating IPC retry.
            self._local_status(f"Seek failed: {exc}")
            return
        self._local_snapshot = {**self._local_snapshot, "position": target}
        self._render_local_playback()

    @on(Button.Pressed, "#local-shuffle")
    def local_toggle_shuffle(self) -> None:
        queue = self._local_playback.queue
        if queue is not None:
            self.local_set_modes(not queue.shuffle, queue.repeat)

    @on(Button.Pressed, "#local-repeat")
    def local_cycle_repeat(self) -> None:
        queue = self._local_playback.queue
        if queue is not None:
            modes: tuple[RepeatMode, ...] = ("off", "all", "one")
            self.local_set_modes(queue.shuffle, modes[(modes.index(queue.repeat) + 1) % 3])

    def local_set_modes(self, shuffle: bool, repeat: RepeatMode) -> None:
        if self._local_shutdown or self._local_playback.session is None:
            return
        self._local_playback.set_modes(shuffle, repeat)
        self._local_shuffle, self._local_repeat = shuffle, repeat
        self._render_local_playback()

    def update_play_button(self) -> None:
        button = self._playback_widget("#play", Button)
        button.label = "■ Stop" if self.player.is_playing() else "▶ Play"

    def update_record_button(self) -> None:
        presentation = self._native_presentation()
        button = self._playback_widget("#record", Button)
        button.display = presentation.show_record_start and self.view_mode != "themes"
        button.disabled = not (presentation.enable_record_start and self.view_mode != "themes")
        stop = self._playback_widget("#record-stop", Button)
        stop.display = presentation.show_record_stop
        stop.disabled = not presentation.show_record_stop
        self._playback_widget("#radio-context", Widget).display = presentation.show_radio_metadata
        self._playback_widget("#metadata", Static).display = presentation.show_radio_metadata

    def toggle_recording(self) -> None:
        if self.recording_manager.active_session is not None:
            self.stop_recording()
            return

        if self._podcast_playback is not None and self._podcast_playback.session is not None:
            self.set_status("Start radio recording only outside podcast playback.")
            return
        if self._local_playback.session is not None:
            self.set_status("Start radio recording only outside local playback.")
            return
        if self.view_mode in ("local", "podcasts", "themes"):
            self.set_status("Start recording from the Radio library.")
            return
        if not self.recording_available:
            self.set_status("Recording unavailable: ffmpeg was not found in PATH.")
            return

        if not self.selected_station:
            self.set_status("No station selected to record.")
            return

        source_url = core_station_url(self.selected_station)
        if not source_url:
            self.set_status("Selected station has no stream URL.")
            return

        station_name = favorite_display_name(self.selected_station)
        output_path = recording_output_path(station_name)

        try:
            self.recording_manager.start(
                RecordingRequest(
                    station_name=station_name,
                    source_url=source_url,
                    output_path=output_path,
                )
            )
        except Exception as exc:  # noqa: BLE001
            self.update_record_button()
            self.set_status(f"Could not start recording: {exc}")
            self.notify(f"Could not start recording: {exc}", severity="error")
            return

        self.update_record_button()
        self.set_status(f"Recording: {station_name} → {output_path.name}")

    def stop_recording(self) -> None:
        session = self.recording_manager.active_session
        if session is None:
            self.update_record_button()
            self.set_status("No recording is active.")
            return

        try:
            completed = self.recording_manager.stop()
        except Exception as exc:  # noqa: BLE001
            self.update_record_button()
            self.set_status(f"Could not finalize recording: {exc}")
            self.notify(f"Could not finalize recording: {exc}", severity="error")
            return

        self.update_record_button()
        if completed is None:
            self.set_status("Recording stopped.")
            return

        self.set_status(
            f"Saved recording #{completed.recording_id}: "
            f"{completed.station_name} → {completed.output_path.name}"
        )

    def stop_playback(self) -> None:
        self._podcast_intent += 1
        if self._podcast_playback is not None and self._podcast_playback.session is not None:
            self._finish_podcast("Podcast stopped.")
            return
        if self._local_playback.session is not None:
            self._finish_local_playback("Local playback stopped.")
            return
        result = coordinate_playback_stop(
            player=self.player,
            usage_tracker=self.usage_tracker,
        )
        self._cancel_metadata_request()
        self.playing_station = None
        self.update_now_playing()
        self.refresh_active_station_marker()
        self._refresh_current_station_view_after_marker_change()
        self.update_play_button()
        self.set_status(result.status)

    def add_selected_to_favorites(self) -> None:
        if self.view_mode == "themes":
            self.set_status("Themes mode: use Enter to apply, y to save as default.")
            return
        if not self.selected_station:
            self.set_status("No station selected.")
            return
        saved = add_favorite(self.selected_station, profile_name=self.profile_name)
        name = favorite_display_name(self.selected_station)
        self.refresh_active_station_marker()
        self.update_details(self.selected_station)
        self.update_play_button()
        self.set_status(f"Saved favorite: {name}" if saved else f"Already in favorites: {name}")

    async def remove_selected_from_favorites(self) -> None:
        if self.view_mode == "themes":
            self.set_status("Themes cannot be removed from the app UI.")
            return
        if not self.selected_station:
            self.set_status("No station selected.")
            return

        key = self.station_url(self.selected_station)
        if not key:
            self.set_status("Selected station has no favorite key.")
            return

        removed = remove_favorite(key, profile_name=self.profile_name)
        name = favorite_display_name(self.selected_station)
        self.refresh_active_station_marker()
        self.update_details(self.selected_station)
        self.update_play_button()
        self.set_status(f"Removed favorite: {name}" if removed else f"Favorite not found: {name}")

        if self.view_mode == "favorites":
            await self.show_favorites(tag_filter=self.favorite_tag_filter)

    async def delete_selected_persistent_playlist(self) -> None:
        if not self.selected_playlist:
            self.set_status(
                "Select a persistent playlist to delete. Dynamic tag playlists are managed by favorite tags."
            )
            return
        name = self.selected_playlist
        deleted = delete_playlist(name, profile_name=self.profile_name)
        await self.show_playlists()
        self.set_status(f"Deleted playlist: {name}" if deleted else f"Playlist not found: {name}")

    async def remove_selected_from_active_playlist(self) -> None:
        if not self.active_playlist_name:
            self.set_status("No active persistent playlist.")
            return
        if not self.selected_station:
            self.set_status("No station selected.")
            return
        removed = remove_station_from_playlist(
            self.active_playlist_name,
            self.selected_station,
            profile_name=self.profile_name,
        )
        name = favorite_display_name(self.selected_station)
        playlist = self.active_playlist_name
        await self.show_persistent_playlist_stations(playlist)
        self.set_status(
            f"Removed {name} from playlist: {playlist}"
            if removed
            else f"Station not found in playlist: {playlist}"
        )

    def play_last_station(self) -> None:
        if not self.last_station:
            self.set_status("No last station saved yet.")
            return
        self.selected_station = self.last_station
        self.selected_theme = None
        self.update_details(self.selected_station)
        self.play_selected_station()

    def play_random_favorite(self) -> None:
        favorites = self.supported_stations(load_favorites(profile_name=self.profile_name))
        if not favorites:
            self.set_status(f"No compatible favorites for {self.player_backend_name}.")
            return
        self.selected_station = secrets.choice(favorites)
        self.selected_theme = None
        self.selected_tag = None
        self.update_details(self.selected_station)
        self.play_selected_station()

    def smart_play_selected_playlist_or_tag(self) -> None:
        if self.selected_playlist:
            stations = self.supported_stations(
                get_playlist_stations(self.selected_playlist, profile_name=self.profile_name)
            )
            station = secrets.choice(stations) if stations else None
            if not station:
                self.set_status(
                    f"Persistent playlist '{self.selected_playlist}' has no compatible stations for {self.player_backend_name}."
                )
                return
            self.selected_station = station
            self.selected_theme = None
            self.update_details(station)
            if self.play_station(station):
                self.set_status(
                    f"Smart Play {self.selected_playlist}: {favorite_display_name(station)}"
                )
            return

        if self.selected_tag:
            stations = self.supported_stations(get_by_tag(self.selected_tag))
            station = secrets.choice(stations) if stations else None
            if not station:
                self.set_status(
                    f"No compatible stations tagged '{self.selected_tag}' for {self.player_backend_name}."
                )
                return
            self.selected_station = station
            self.selected_theme = None
            self.update_details(station)
            if self.play_station(station):
                self.set_status(
                    f"Smart Play #{self.selected_tag}: {favorite_display_name(station)}"
                )
            return

        self.set_status("No playlist selected.")

    async def show_selected_playlist_favorites(self) -> None:
        if self.selected_playlist:
            await self.show_persistent_playlist_stations(self.selected_playlist)
            return
        if self.selected_tag:
            await self.show_favorites(tag_filter=self.selected_tag)
            return
        self.set_status("No playlist selected.")

    async def show_persistent_playlist_stations(self, playlist_name: str) -> None:
        self._enter_playlist_stations_view(playlist_name)
        self.update_mode_title(f"Playlist · {playlist_name}")
        stations = get_playlist_stations(playlist_name, profile_name=self.profile_name)
        self._clear_playlist_station_selection(playlist_name)
        await self.populate_station_list(stations)
        self.query_one("#stations", DataTable).focus()
        self.set_status(
            f"Loaded {len(stations)} station(s) in playlist '{playlist_name}'. Press d to remove selected from this playlist."
        )

    def preview_selected_theme(self) -> None:
        if not self.selected_theme:
            self.set_status("No theme selected.")
            return
        self.preview_theme(self.selected_theme, announce=True)

    def apply_selected_theme(self) -> None:
        if not self.selected_theme:
            self.set_status("No theme selected.")
            return
        self.apply_theme(self.selected_theme, save=False, announce=True)

    def save_active_theme(self) -> None:
        set_config_value("theme", self.active_theme)
        self.previewed_theme = None
        message = theme_saved_status_message(self.active_theme)
        self.set_status(message)
        self.notify(message, severity="information")

    def preview_theme(self, theme_name: str, announce: bool = True) -> None:
        if not theme_exists(theme_name):
            self.notify(f"Saved default theme: {self.active_theme}", severity="information")
            return

        try:
            apply_theme_runtime(self, theme_name)
            self.ensure_now_playing_layout()
        except Exception as exc:  # noqa: BLE001
            message = theme_preview_failed_message(exc)
            self.set_status(message)
            self.notify(message, severity="error")
            return

        self.previewed_theme = theme_name
        if announce:
            self.set_status(theme_preview_status_message(theme_name))

    def restore_active_theme_if_previewing(self) -> None:
        if not self.previewed_theme or self.previewed_theme == self.active_theme:
            self.previewed_theme = None
            return
        try:
            apply_theme_runtime(self, self.active_theme)
            self.ensure_now_playing_layout()
        except Exception:
            return
        self.previewed_theme = None

    def apply_theme(self, theme_name: str, save: bool = False, announce: bool = True) -> None:
        if not theme_exists(theme_name):
            self.set_status(theme_missing_status_message(theme_name))
            return

        try:
            apply_theme_runtime(self, theme_name)
            self.ensure_now_playing_layout()
        except Exception as exc:  # noqa: BLE001
            message = theme_apply_failed_message(exc)
            self.set_status(message)
            self.notify(message, severity="error")
            return

        self.active_theme = theme_name
        self.theme_path = get_theme_path(theme_name)
        self.previewed_theme = None

        if save:
            set_config_value("theme", theme_name)

        self.update_theme_details(theme_name)

        if announce:
            self.set_status(theme_apply_status_message(theme_name, saved=save))

    def _favorite_for_station(self, station: dict[str, Any] | None) -> dict[str, Any] | None:
        if not station:
            return None
        key = station_key(station)
        if not key:
            return None
        for favorite in load_favorites(profile_name=self.profile_name):
            if station_key(favorite) == key:
                return favorite
        return None

    def _favorite_tags_text(self, station: dict[str, Any] | None) -> str:
        return favorite_tags_text(self._favorite_for_station(station))

    def _favorite_status_text(self, station: dict[str, Any] | None) -> str:
        return favorite_status_text(self._favorite_for_station(station))

    def _favorite_hint_text(self, station: dict[str, Any] | None) -> str:
        return favorite_hint_text(self._favorite_for_station(station))

    def update_details(self, station: dict[str, Any] | None) -> None:
        details = self.query_one("#details", Static)
        if not station:
            details.update(empty_station_details_text())
            return

        details.update(
            station_details_text(
                station,
                favorite=self._favorite_for_station(station),
            )
        )

    def update_theme_details(self, theme_name: str) -> None:
        self.query_one("#details", Static).update(
            theme_details_text(
                theme_name,
                active_theme=self.active_theme,
                previewed_theme=self.previewed_theme,
                path=get_theme_path(theme_name),
            )
        )

    def update_playlist_details(self, tag: str, count: int) -> None:
        stations = get_by_tag(tag)
        names = [favorite_display_name(item) for item in stations[:6]]
        self.query_one("#details", Static).update(
            dynamic_playlist_details_text(
                tag,
                count=count,
                preview_names=names,
                total_count=len(stations),
            )
        )

    def update_persistent_playlist_details(self, playlist_name: str, count: int) -> None:
        self.query_one("#details", Static).update(
            persistent_playlist_details_text(
                playlist_name,
                count=count,
                preview=summarize_playlist(playlist_name),
            )
        )

    def ensure_favorite_selected(self) -> bool:
        if self.view_mode != "favorites":
            self.set_status("Open favorites first with f to edit favorite metadata.")
            return False
        if not self.selected_station:
            self.set_status("No favorite selected.")
            return False
        if not self.station_url(self.selected_station):
            self.set_status("Selected favorite has no stable URL key.")
            return False
        return True

    def prepare_favorite_name_edit(self) -> None:
        if not self.ensure_favorite_selected():
            return
        query = self.query_one("#query", Input)
        query.value = favorite_display_name(self.selected_station or {})
        query.focus()
        self.pending_input_action = "rename_favorite"
        self.set_status(
            "Rename favorite: edit the search field and press Enter. Leave empty to clear custom name."
        )

    def prepare_favorite_tags_edit(self) -> None:
        if not self.ensure_favorite_selected():
            return
        query = self.query_one("#query", Input)
        tags = self.selected_station.get("favorite_tags", []) if self.selected_station else []
        query.value = ", ".join(tags)
        query.focus()
        self.pending_input_action = "edit_favorite_tags"
        self.set_status(
            "Edit favorite tags: comma-separated values, then press Enter. Leave empty to clear tags."
        )

    def prepare_favorites_tag_filter(self) -> None:
        self._set_view_mode("favorites")
        query = self.query_one("#query", Input)
        query.value = self.favorite_tag_filter or ""
        query.focus()
        self.pending_input_action = "filter_favorites_by_tag"
        tags = all_favorite_tags(profile_name=self.profile_name)
        suffix = f" Existing tags: {', '.join(tags)}" if tags else " No favorite tags yet."
        self.set_status(
            f"Filter favorites by tag: type a tag and press Enter. Empty clears filter.{suffix}"
        )

    def prepare_new_playlist(self) -> None:
        query = self.query_one("#query", Input)
        query.value = ""
        query.focus()
        self.pending_input_action = "create_playlist"
        self.set_status("Create playlist: type a playlist name and press Enter.")

    def prepare_add_to_playlist(self) -> None:
        if self.view_mode in {"themes", "playlists"}:
            self.set_status("Select a station first, then press b to add it to a playlist.")
            return
        if not self.selected_station:
            self.set_status("No station selected to add to a playlist.")
            return
        query = self.query_one("#query", Input)
        query.value = ""
        query.focus()
        self.pending_input_action = "add_to_playlist"
        names = [name for name, _count in playlist_counts(profile_name=self.profile_name)]
        suffix = (
            f" Existing: {', '.join(names[:8])}" if names else " Type a new name to create one."
        )
        self.set_status(
            f"Add selected station to playlist: type playlist name and press Enter.{suffix}"
        )

    async def handle_pending_input(self, value: str) -> None:
        action = self.pending_input_action
        self.pending_input_action = None
        value = value.strip()

        if action == "filter_favorites_by_tag":
            await self.show_favorites(tag_filter=value or None)
            return

        if action == "create_playlist":
            if not value:
                self.set_status("Playlist creation cancelled: empty name.")
                return
            created = create_playlist(value, profile_name=self.profile_name)
            await self.show_playlists()
            self.set_status(
                f"Created playlist: {value}" if created else f"Playlist already exists: {value}"
            )
            return

        if action == "add_to_playlist":
            if not self.selected_station:
                self.set_status("No station selected to add to a playlist.")
                return
            if not value:
                self.set_status("Add to playlist cancelled: empty playlist name.")
                return
            added = add_station_to_playlist(
                value,
                self.selected_station,
                profile_name=self.profile_name,
            )
            name = favorite_display_name(self.selected_station)
            self.set_status(
                f"Added {name} to playlist: {value}"
                if added
                else f"{name} is already in playlist: {value}"
            )
            return

        if not self.selected_station:
            self.set_status("No favorite selected.")
            return

        key = self.station_url(self.selected_station)
        if not key:
            self.set_status("Selected favorite has no stable URL key.")
            return

        if action == "rename_favorite":
            update_favorite(key, custom_name=value or None)
            await self.show_favorites(tag_filter=self.favorite_tag_filter)
            self.set_status("Favorite renamed." if value else "Favorite custom name cleared.")
            return

        if action == "edit_favorite_tags":
            tags = [tag.strip() for tag in value.split(",") if tag.strip()]
            update_favorite(key, favorite_tags=tags)
            await self.show_favorites(tag_filter=self.favorite_tag_filter)
            self.set_status(
                f"Favorite tags updated: {', '.join(tags)}" if tags else "Favorite tags cleared."
            )
            return

        self.set_status("Unknown input action.")

    def restore_playback_state(self) -> None:
        """Load normalized persisted playback metadata and preferences."""
        state = get_playback_state()

        last_station = state.get("last_station")
        self.last_station = last_station if isinstance(last_station, dict) else None
        self.selected_station = self.last_station

        volume = state.get("volume")
        self.restored_volume = volume if isinstance(volume, int) else None
        self.restored_muted = bool(state.get("muted", False))

    def apply_restored_playback_preferences(self) -> None:
        """Apply saved volume and mute values to a newly started player session."""
        if self.restored_volume is not None:
            with suppress(Exception):
                self.player.set_volume(self.restored_volume)

        if self.player.supports_mute():
            with suppress(Exception):
                self.player.set_mute(self.restored_muted)

    def persist_player_state(self, last_station: dict[str, Any] | None = None) -> None:
        """Persist last station, volume and mute state when available."""
        volume = None
        muted = None
        try:
            state = self.player.get_state()
            if self._podcast_playback is not None and self._podcast_playback.session is not None:
                self._podcast_snapshot = {
                    **self._podcast_snapshot,
                    **{k: state[k] for k in ("volume", "muted") if k in state},
                }
            if self._local_playback.session is not None and state.get("playing"):
                self._local_snapshot = dict(state)
            state_volume = state.get("volume")
            if isinstance(state_volume, (int, float)):
                volume = state_volume
                self.restored_volume = int(round(state_volume))
            state_muted = state.get("muted")
            if isinstance(state_muted, bool):
                muted = state_muted
                self.restored_muted = state_muted
        except Exception:  # noqa: BLE001
            logger.debug("Could not read player state before persistence", exc_info=True)
        save_playback_state(last_station=last_station, volume=volume, muted=muted)

    def _player_state_snapshot(self) -> dict[str, Any]:
        get_state = getattr(self.player, "get_state", None)
        if not callable(get_state):
            return {}

        with suppress(Exception):
            state = get_state()
            if isinstance(state, dict):
                return state

        return {}

    def station_url(self, station: dict[str, Any] | None) -> str | None:
        return core_station_url(station)

    def current_station_url(self) -> str | None:
        return self.station_url(self.playing_station)

    @staticmethod
    def volume_bar(volume: int | float | None, width: int = 10) -> str:
        """Return a compact visual volume bar for the Now Playing panel."""
        if not isinstance(volume, (int, float)):
            return "░" * width
        safe_volume = max(0, min(100, int(round(volume))))
        filled = int(round((safe_volume / 100) * width))
        return "█" * filled + "░" * (width - filled)

    def _side_panel_text_width(self) -> int:
        """Estimate usable text width for the right panel.

        The right panel is roughly one third of the content area. Keeping this
        adaptive avoids long station names taking over the whole Now Playing box
        on smaller terminals.
        """
        try:
            terminal_width = int(self.size.width)
        except Exception:
            terminal_width = 120

        # Subtract borders/padding and clamp to sensible limits.
        estimated = (terminal_width // 3) - 8
        return max(24, min(56, estimated))

    @staticmethod
    def _ellipsize(value: str, max_length: int) -> str:
        value = " ".join(str(value or "").split())
        if len(value) <= max_length:
            return value
        if max_length <= 1:
            return "…"
        return value[: max_length - 1].rstrip() + "…"

    def _wrap_short(self, value: str, width: int, max_lines: int = 2) -> str:
        value = " ".join(str(value or "").split())
        if not value:
            return "?"

        lines = textwrap.wrap(
            value, width=max(12, width), break_long_words=False, replace_whitespace=True
        )
        if not lines:
            return "?"
        if len(lines) > max_lines:
            lines = lines[:max_lines]
            lines[-1] = self._ellipsize(lines[-1], max(12, width))
        return "\n".join(lines)

    def ensure_now_playing_layout(self) -> None:
        """Preserve dock geometry after runtime theme changes."""
        try:
            self.query_one(PlayerDock).ensure_layout()
        except Exception:  # noqa: BLE001
            logger.debug("Could not apply player dock layout adjustments", exc_info=True)

    def _start_usage_tracking(self, station: dict[str, Any]) -> None:
        with suppress(Exception):
            self.usage_tracker.stop()

        bitrate = int(station.get("bitrate") or 0)
        if bitrate <= 0:
            if self.is_running:
                self._playback_widget("#data-usage", Static).update(
                    "[b]Data usage[/b]\nUnavailable · missing bitrate"
                )
            return

        start = getattr(self.usage_tracker, "start", None)
        if not callable(start):
            return

        with suppress(Exception):
            start(station)

    def _update_usage_display(self) -> None:
        if not self.is_running:
            return
        with suppress(Exception):
            usage_line = format_usage_line(self.usage_tracker.snapshot())
            self._playback_widget("#data-usage", Static).update(f"[b]Data usage[/b]\n{usage_line}")

    def _player_state_text(self) -> str:
        state = self._player_state_snapshot()
        if state.get("paused"):
            return "paused"
        if state.get("playing"):
            return "playing"

        is_playing = getattr(self.player, "is_playing", None)
        if callable(is_playing):
            with suppress(Exception):
                return "playing" if is_playing() else "stopped"

        return "playing" if self.playing_station else "stopped"

    def _update_player_state_display(self) -> None:
        if not self.is_running:
            return

        self._render_player_state(self._player_state_snapshot(), self._player_state_text())

    def _render_player_state(self, state: dict[str, Any], state_text: str) -> None:
        volume = state.get("volume", self.restored_volume)
        muted = bool(state.get("muted", self.restored_muted))

        volume_text = (
            f"{self.volume_bar(volume)} {int(round(volume))}%"
            if isinstance(volume, (int, float))
            else f"{self.volume_bar(None)} ?%"
        )
        mute_text = "yes" if muted else "no"

        self._playback_widget("#player-state", Static).update(
            f"{self.player_backend_name} · {state_text}\nVolume: {volume_text}\nMuted: {mute_text}"
        )

    def _clear_metadata(self) -> None:
        self.current_artist = "—"
        self.current_track = "—"
        self.metadata_lifecycle.reset_projection()
        if self.is_running:
            self._playback_widget("#metadata", Static).update("Artist: — · Track: —")

    def _cancel_metadata_request(self) -> None:
        self.metadata_lifecycle.cancel()

    def _maybe_fetch_metadata(self) -> None:
        if not self.playing_station:
            return
        url = self.station_url(self.playing_station)
        if not url:
            return
        now = time.monotonic()
        if not self.metadata_lifecycle.can_schedule(url, now=now):
            return
        request_id = self.metadata_lifecycle.begin_request(now=now)
        task = asyncio.create_task(self._fetch_metadata(url, request_id))
        self.metadata_lifecycle.attach_task(task)

    async def _fetch_metadata(self, stream_url: str, request_id: int) -> None:
        try:
            metadata = await asyncio.to_thread(fetch_stream_metadata, stream_url)
        except Exception:  # noqa: BLE001
            logger.debug("Could not fetch stream metadata", exc_info=True)
            return
        finally:
            self.metadata_lifecycle.complete_task(asyncio.current_task())

        current_url = self.station_url(self.playing_station) if self.playing_station else None
        projection = self.metadata_lifecycle.accept(
            request_id,
            stream_url,
            metadata,
            current_stream_url=current_url,
        )
        if projection is None:
            return

        self.current_artist = projection.artist
        self.current_track = projection.track
        if self.is_running:
            self._playback_widget("#metadata", Static).update(
                f"Artist: {escape(self.current_artist)} · Track: {escape(self.current_track)}"
            )

    def update_now_playing(self) -> None:
        if self._podcast_playback is not None and self._podcast_playback.session is not None:
            self._render_podcast()
            return
        if self._local_playback.session is not None:
            self._render_local_playback()
            return
        self.update_record_button()
        now_playing = self._playback_widget("#now-playing", Static)
        if not self.playing_station:
            now_playing.update("[b]Now Playing[/b]\nNothing playing yet.")
            self._clear_metadata()
            self._update_usage_display()
            self._update_player_state_display()
            return

        station_name = favorite_display_name(self.playing_station)
        bitrate = self.playing_station.get("bitrate") or 0
        codec = self.playing_station.get("codec") or "?"
        country = self.playing_station.get("country") or "Unknown"
        now_playing.update(
            f"[b]Now Playing[/b]\n{escape(str(station_name))}"
            f"\n{escape(str(country))} · {escape(str(codec))}"
            f" · {escape(str(bitrate))} kbps"
        )
        self._maybe_fetch_metadata()
        self._update_usage_display()
        self._update_player_state_display()

    def update_mode_title(self, title: str) -> None:
        self._mode_title = title
        self.query_one("#mode-title", Static).update(Text(title))

    def set_status(self, message: str) -> None:
        self.query_one("#status", Static).update(Text(message))


def run_tui(theme: str | None = None, player_name: str = "mpv") -> None:
    FluxTunerTUI(theme=theme, player_name=player_name).run()
