# SPDX-License-Identifier: MIT
"""Experimental GTK desktop window for FluxTuner."""

from __future__ import annotations

import math
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk, Pango  # noqa: E402

from fluxtuner import __app_name__, __version__  # noqa: E402
from fluxtuner.config import (  # noqa: E402
    get_config_value,
    get_local_audio_directory,
    get_playback_state,
    get_storage_directory,
    save_playback_state,
    set_config_value,
    set_local_audio_directory,
    set_storage_directory,
)
from fluxtuner.core import db  # noqa: E402
from fluxtuner.core.compatibility import (  # noqa: E402
    station_is_supported,
    unsupported_station_message,
)
from fluxtuner.core.data_usage import DataUsageTracker, format_usage_line  # noqa: E402
from fluxtuner.core.discovery_execution import search_desktop_stations  # noqa: E402
from fluxtuner.core.discovery_registry import (  # noqa: E402
    discovery_result_stations,
    discovery_sources,
    provider_warnings,
    source_ids,
)
from fluxtuner.core.history import add_history  # noqa: E402
from fluxtuner.core.local_audio import LocalTrack  # noqa: E402
from fluxtuner.core.local_playback import (  # noqa: E402
    LocalPlaybackCoordinator,
    LocalPlaybackSession,
    LocalPollStatus,
)
from fluxtuner.core.local_queue import LocalQueue, RepeatMode  # noqa: E402
from fluxtuner.core.native_navigation import (  # noqa: E402
    AudioSource,
    Library,
    NativePresentation,
    project_native,
)
from fluxtuner.core.profiles import (  # noqa: E402
    get_profile_by_name,
    resolve_effective_profile_name,
)
from fluxtuner.core.recording import RecordingManager  # noqa: E402
from fluxtuner.core.recordings import (  # noqa: E402
    SqliteRecordingStore,
    recording_output_path,
)
from fluxtuner.core.ripping import RippingError  # noqa: E402
from fluxtuner.core.ripping_paths import ripping_profile_directory  # noqa: E402
from fluxtuner.core.ripping_service import RippingService  # noqa: E402
from fluxtuner.core.search_service import SearchRequest, SearchService  # noqa: E402
from fluxtuner.core.stations import (  # noqa: E402
    station_bitrate,
    station_codec,
    station_country,
    station_key,
    station_url,
)
from fluxtuner.core.storage_validation import validate_storage_destination  # noqa: E402
from fluxtuner.core.stream_metadata import fetch_stream_metadata  # noqa: E402
from fluxtuner.gui.appearance import (  # noqa: E402
    AppearanceMode,
    GtkAppearanceManager,
    normalize_appearance,
)
from fluxtuner.gui.gtk_application_menu import create_application_menu  # noqa: E402
from fluxtuner.gui.gtk_artwork import GtkArtwork  # noqa: E402
from fluxtuner.gui.gtk_library import LibraryController, library_tags_text  # noqa: E402
from fluxtuner.gui.gtk_library_panel import LibraryPanel, LibraryViewPorts  # noqa: E402
from fluxtuner.gui.gtk_local_library import LocalLibraryDialog  # noqa: E402
from fluxtuner.gui.gtk_metadata import MetadataLifecycle  # noqa: E402
from fluxtuner.gui.gtk_playback import (  # noqa: E402
    coordinate_playback_start,
    coordinate_playback_stop,
)
from fluxtuner.gui.gtk_podcasts import GtkPodcasts  # noqa: E402
from fluxtuner.gui.gtk_preferences import create_preferences_dialog  # noqa: E402
from fluxtuner.gui.gtk_recording import RecordingController  # noqa: E402
from fluxtuner.gui.gtk_ripping_controller import RippingController  # noqa: E402
from fluxtuner.gui.gtk_search import SearchLifecycle  # noqa: E402
from fluxtuner.gui.gtk_shutdown import ShutdownController  # noqa: E402
from fluxtuner.gui.gtk_station_context_menu import StationContextMenu  # noqa: E402
from fluxtuner.gui.gtk_station_list import StationList, StationListPorts  # noqa: E402
from fluxtuner.gui.gtk_view_state import ViewState  # noqa: E402
from fluxtuner.paths import DATA_DIR  # noqa: E402
from fluxtuner.players import create_player, selected_player_name  # noqa: E402
from fluxtuner.players.base import LocalIPCTimeout  # noqa: E402
from fluxtuner.players.local_audio import resolve_local_mp3  # noqa: E402
from fluxtuner.players.mpv import MpvController  # noqa: E402
from fluxtuner.players.security import validate_stream_url  # noqa: E402
from fluxtuner.recorders.brynse import BrynseRipper  # noqa: E402
from fluxtuner.recorders.ffmpeg import FfmpegRecorder  # noqa: E402


class MainWindow(Gtk.ApplicationWindow):
    """GTK desktop GUI: search stations, list results and play selection."""

    def __init__(
        self,
        app: Gtk.Application,
        player_name: str = "mpv",
        appearance_manager: GtkAppearanceManager | None = None,
    ) -> None:
        super().__init__(application=app)
        self.set_title("FluxTuner")
        self.set_default_size(980, 620)
        self.set_size_request(520, 420)
        self.appearance_manager = appearance_manager
        self.configured_appearance = normalize_appearance(
            get_config_value("gtk_appearance", "system")
        )
        self.close_to_tray = False

        self.player_backend_name = selected_player_name(player_name)
        self.profile_name = resolve_effective_profile_name()
        self.player = create_player(self.player_backend_name)
        self.player_capabilities = self.player.capabilities()
        self._podcasts = (
            GtkPodcasts(self, self.player, Gtk, GLib)
            if isinstance(self.player, MpvController)
            else None
        )
        self.recording_backend = FfmpegRecorder()
        self.recording_available = self.recording_backend.is_available()
        self.recording_manager = RecordingManager(
            self.recording_backend,
            store=SqliteRecordingStore(profile_name=self.profile_name),
        )
        ripping_backend = BrynseRipper()
        self.ripping_service = RippingService(backend_factory=BrynseRipper)
        self._shutdown_controller = ShutdownController(
            recording_manager=self.recording_manager,
            ripping_service=self.ripping_service,
            stop_activity=self._stop_background_activity,
            stop_playback=self.player.stop,
            prepare_quit=self._prepare_quit,
            show_status=lambda message: self.status_label.set_text(message),
            show_confirmation=self._show_quit_confirmation,
            show_warning=self._show_shutdown_warning,
            schedule=GLib.timeout_add,
            remove_source=GLib.source_remove,
        )
        self.search_service = SearchService(capabilities=self.player_capabilities)
        self.usage_tracker = DataUsageTracker()
        self._usage_timer_id: int | None = None
        self._player_state_timer_id: int | None = None
        self.stations: list[dict[str, Any]] = []
        self.selected_station: dict[str, Any] | None = None
        self.current_station: dict[str, Any] | None = None
        self.current_local_track: LocalTrack | None = None
        self._local_playback = LocalPlaybackCoordinator()
        self._local_shuffle = False
        self._local_repeat: RepeatMode = "off"
        self._metadata_timer_id: int | None = None
        self._metadata_lifecycle = MetadataLifecycle()
        self._search_lifecycle = SearchLifecycle()
        self._view_state = ViewState()
        self._artwork = GtkArtwork()
        self.last_search_results: list[dict[str, Any]] = []
        self._library_controller = LibraryController(profile_name=lambda: self.profile_name)
        self._library_controller.refresh_favorite_cache()
        self._library = LibraryPanel(
            parent=self,
            controller=self._library_controller,
            ports=LibraryViewPorts(
                get_stations=lambda: self.stations,
                set_stations=lambda stations: setattr(self, "stations", stations),
                get_selected=lambda: self.selected_station,
                set_selected=lambda station: setattr(self, "selected_station", station),
                get_current=lambda: self.current_station,
                get_capabilities=lambda: self.player_capabilities,
            ),
            view_state=self._view_state,
            invalidate_search=self._search_lifecycle.invalidate,
            render_results=self._render_results,
            play_selected=self.play_selected_station,
            update_now_playing=self.update_now_playing,
            set_status=lambda message: self.status_label.set_text(message),
            set_view_status=self._set_view_status,
            make_value_label=self._make_value_label,
            append_section_title=self._append_section_title,
            close_menu=lambda: self.application_menu_popover.popdown(),
        )
        self._station_context = StationContextMenu(
            library=self._library,
            view_state=self._view_state,
            recording_manager=self.recording_manager,
            recording_available=self.recording_available,
            ripping_service=self.ripping_service,
            ripping_controller=lambda: self._ripping_controller,
            shutdown=self._shutdown_controller,
            profile_context=self._ripping_profile_context,
            is_favorite=self._is_favorite_station,
            display_name=self._station_display_name,
            get_display=self.get_display,
            status_label=lambda: self.status_label,
            play=self.on_context_play_clicked,
            record=self.on_context_record_clicked,
            stop_recording=self.on_context_stop_recording_clicked,
            rip=self.on_context_rip_clicked,
            stop_ripping=self.on_context_stop_ripping_clicked,
        )
        self._station_list = StationList(
            ports=StationListPorts(
                get_stations=lambda: self.stations,
                get_selected=lambda: self.selected_station,
                set_selected=lambda station: setattr(self, "selected_station", station),
                get_current=lambda: self.current_station,
                get_capabilities=lambda: self.player_capabilities,
            ),
            is_favorite=self._is_favorite_station,
            update_favorite_buttons=self._update_favorite_buttons,
            play_selected=lambda: self.play_selected_station(),
            context_click=self._station_context.on_row_context_click,
            artwork=self._artwork,
        )
        self.restored_volume: int | None = None
        self.restored_muted: bool = False
        self._restore_playback_preferences()

        root = self._build_root()
        self.set_child(root)
        self.connect("close-request", self.on_close_request)

        self._build_header(root)
        self._build_library_pages(root)
        root.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        self._build_shared_now_playing(root)
        self._build_bottom_playback_bar(root)
        self._build_status_bar(root)
        self.library_stack.connect("notify::visible-child-name", self._library_changed)
        self._update_record_button()
        self._library._refresh_saved_playlists()
        self._ripping_controller = RippingController(
            service=self.ripping_service,
            check_availability=ripping_backend.availability,
            profile_context=self._ripping_profile_context,
            data_directory=DATA_DIR,
            rips_directory=lambda: get_storage_directory("rips_directory"),
            show_status=self.status_label.set_text,
            is_shutting_down=lambda: self._shutdown_controller.shutting_down,
            schedule=GLib.timeout_add,
            remove_source=GLib.source_remove,
            dispatch=GLib.idle_add,
        )
        self._ripping_controller.probe_availability()

    @property
    def results_list(self) -> Gtk.ListBox:
        return self._station_list.results_list

    def start_station_ripping(self, station: dict[str, Any]) -> int | None:
        """Submit one explicit station without changing the current selection."""
        return self._ripping_controller.start(station)

    def stop_station_ripping(self, station: dict[str, Any]) -> None:
        """Request stopping for an explicit station in the window's profile."""
        self._ripping_controller.stop(station)

    def on_context_rip_clicked(
        self,
        _button: Gtk.Button,
        station: dict[str, Any],
    ) -> None:
        """Start ripping the station targeted by a context-menu action."""
        self.start_station_ripping(station)

    def on_context_stop_ripping_clicked(
        self,
        _button: Gtk.Button,
        station: dict[str, Any],
    ) -> None:
        """Stop ripping for the station targeted by a context-menu action."""
        self.stop_station_ripping(station)

    def _ripping_profile_context(self) -> tuple[int, str]:
        """Resolve the window's persistent profile and its canonical name."""
        name = self.profile_name
        if name is None:
            name = db.DEFAULT_PROFILE_NAME

        with db.connect() as conn:
            profile = get_profile_by_name(conn, name)

        if profile is None:
            raise RippingError("Ripping profile is unavailable.")

        return int(profile["id"]), str(profile["name"])

    def _build_root(self) -> Gtk.Box:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(16)
        root.set_margin_bottom(16)
        root.set_margin_start(16)
        root.set_margin_end(16)
        root.set_hexpand(True)
        root.set_vexpand(True)
        return root

    def _build_header(self, root: Gtk.Box) -> None:
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        header.set_hexpand(True)
        root.append(header)

        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        title_box.set_hexpand(True)
        header.append(title_box)

        title = Gtk.Label(label="FluxTuner")
        title.set_xalign(0)
        title.add_css_class("title-1")
        title_box.append(title)

        subtitle = Gtk.Label(label="GTK desktop GUI")
        subtitle.set_xalign(0)
        subtitle.add_css_class("dim-label")
        title_box.append(subtitle)

        self._build_application_menu(header)

    def _build_library_pages(self, root: Gtk.Box) -> None:
        self._visible_library = Library.RADIO
        self.library_stack = Gtk.Stack()
        self.library_stack.set_hhomogeneous(False)
        self.library_stack.set_vhomogeneous(False)
        self.library_stack.set_vexpand(True)
        self.library_stack.set_hexpand(True)
        self.library_switcher = Gtk.StackSwitcher(stack=self.library_stack)
        self.library_switcher.set_halign(Gtk.Align.CENTER)
        self.library_switcher.add_css_class("library-navigation")
        root.append(self.library_switcher)
        # The visible library may have a different minimum size, especially
        # when its lazy panel or Add podcast form is first mounted. Let the
        # workspace scroll instead of renegotiating the top-level window size.
        self.library_workspace = Gtk.ScrolledWindow()
        self.library_workspace.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.library_workspace.set_propagate_natural_width(False)
        self.library_workspace.set_propagate_natural_height(False)
        self.library_workspace.set_min_content_width(0)
        self.library_workspace.set_min_content_height(0)
        self.library_workspace.set_hexpand(True)
        self.library_workspace.set_vexpand(True)
        self.library_workspace.set_child(self.library_stack)
        root.append(self.library_workspace)
        radio = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self._build_search_bar(radio)
        self._build_content(radio)
        self.library_stack.add_titled(radio, Library.RADIO.value, "Radio")
        self._music_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        if self.player_capabilities.supports_local_audio:
            self.library_stack.add_titled(self._music_page, Library.MUSIC.value, "Music")
        self._podcast_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        if self._podcasts is not None:
            self.library_stack.add_titled(self._podcast_page, Library.PODCASTS.value, "Podcasts")
        self.library_stack.set_visible_child_name(Library.RADIO.value)

    def _library_changed(self, stack: Gtk.Stack, _param: object) -> None:
        name = stack.get_visible_child_name()
        if name is None or self._shutdown_controller.shutting_down:
            return
        self._visible_library = Library(name)
        if self._visible_library is Library.MUSIC:
            self._open_local_library(None)
        elif self._visible_library is Library.PODCASTS:
            self._open_podcasts(None)
        self._update_play_stop_button()
        self._update_record_button()

    def _native_presentation(self) -> NativePresentation:
        podcasts = getattr(self, "_podcasts", None)
        if podcasts is not None and getattr(podcasts, "active", False):
            source = AudioSource.PODCAST
        elif getattr(self, "current_local_track", None) is not None:
            source = AudioSource.MUSIC
        elif getattr(self, "current_station", None) is not None:
            source = AudioSource.RADIO
        else:
            source = AudioSource.IDLE
        manager = getattr(self, "recording_manager", None)
        capabilities = getattr(self, "player_capabilities", None)
        return project_native(
            getattr(self, "_visible_library", Library.RADIO),
            source,
            recording_active=manager is not None and manager.active_session is not None,
            recording_available=getattr(self, "recording_available", False),
            station_selected=getattr(self, "selected_station", None) is not None,
            supports_pause=getattr(capabilities, "supports_pause", False),
            supports_seek=getattr(capabilities, "supports_local_seek", False),
        )

    def _build_shared_now_playing(self, root: Gtk.Box) -> None:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        # A non-measuring overlay reserves a stable logical-pixel artwork slot.
        # Remote paintables must never contribute their intrinsic dimensions to
        # the shared transport's size request (including late artwork loads).
        row.set_vexpand(False)
        self.now_playing_artwork_slot = Gtk.Overlay()
        self.now_playing_artwork_slot.set_hexpand(False)
        self.now_playing_artwork_slot.set_vexpand(False)
        self.now_playing_artwork_slot.set_halign(Gtk.Align.START)
        self.now_playing_artwork_slot.set_valign(Gtk.Align.CENTER)
        placeholder = Gtk.Box()
        placeholder.set_size_request(64, 64)
        self.now_playing_artwork_slot.set_child(placeholder)
        self.now_playing_artwork_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.now_playing_artwork_slot.add_overlay(self.now_playing_artwork_box)
        self.now_playing_artwork_slot.set_measure_overlay(self.now_playing_artwork_box, False)
        self.now_playing_artwork_slot.set_clip_overlay(self.now_playing_artwork_box, True)
        row.append(self.now_playing_artwork_slot)
        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        labels.set_hexpand(True)
        self.now_playing_source_label = Gtk.Label(label="Now Playing", xalign=0)
        self.now_playing_source_label.add_css_class("heading")
        labels.append(self.now_playing_source_label)
        self.now_playing_label = Gtk.Label(label="Nothing playing", xalign=0)
        self.now_playing_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.now_playing_label.set_selectable(True)
        self.now_playing_label.add_css_class("title-3")
        labels.append(self.now_playing_label)
        self.player_state_label = self._make_value_label(
            f"Player: {self.player_backend_name} · stopped", selectable=True
        )
        labels.append(self.player_state_label)
        row.append(labels)
        root.append(row)

    def _build_search_bar(self, root: Gtk.Box) -> None:
        search_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        search_bar.set_hexpand(True)
        root.append(search_bar)

        self.search_entry = Gtk.Entry()
        self.search_entry.set_placeholder_text("Search station, genre or tag…")
        self.search_entry.set_hexpand(True)
        self.search_entry.connect("activate", self.on_search_clicked)
        search_bar.append(self.search_entry)

        self.country_entry = Gtk.Entry()
        self.country_entry.set_hexpand(True)
        self.country_entry.set_placeholder_text("Country")
        self.country_entry.set_width_chars(12)
        self.country_entry.connect("activate", self.on_search_clicked)
        search_bar.append(self.country_entry)

        self.min_bitrate_entry = Gtk.Entry()
        self.min_bitrate_entry.set_hexpand(False)
        self.min_bitrate_entry.set_width_chars(8)
        self.min_bitrate_entry.set_placeholder_text("Min kbps")
        self.min_bitrate_entry.connect("activate", self.on_search_clicked)
        search_bar.append(self.min_bitrate_entry)

        self.search_source_dropdown = Gtk.DropDown.new_from_strings(
            [source.label for source in discovery_sources()]
        )
        self.search_source_dropdown.set_selected(0)
        self.search_source_dropdown.set_tooltip_text("Station discovery source")
        search_bar.append(self.search_source_dropdown)
        self.search_source_dropdown.connect("notify::selected", self._on_search_source_changed)

        search_button = Gtk.Button(label="Search")
        search_button.connect("clicked", self.on_search_clicked)
        search_bar.append(search_button)

    def _build_content(self, root: Gtk.Box) -> None:
        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        content.set_hexpand(True)
        content.set_vexpand(True)
        root.append(content)

        self._build_results_table(content)
        self._build_side_panel(content)

    def _build_results_table(self, content: Gtk.Box) -> None:
        self._station_list._build_results_table(content)

    def _append_section_title(self, container: Gtk.Box, text: str) -> None:
        title = Gtk.Label(label=text)
        title.set_xalign(0)
        title.add_css_class("heading")
        container.append(title)

    def _make_value_label(self, text: str = "—", *, selectable: bool = False) -> Gtk.Label:
        label = Gtk.Label(label=text)
        label.set_xalign(0)
        label.add_css_class("result-cell")
        label.set_wrap(True)
        label.set_selectable(selectable)
        label.add_css_class("dim-label")
        return label

    def _append_detail_row(self, container: Gtk.Box, title: str) -> Gtk.Label:
        title_label = Gtk.Label(label=title)
        title_label.set_xalign(0)
        title_label.add_css_class("caption-heading")
        container.append(title_label)

        value_label = self._make_value_label()
        container.append(value_label)

        return value_label

    def _build_side_panel(self, content: Gtk.Box) -> None:
        side_scroller = Gtk.ScrolledWindow()
        side_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        side_scroller.set_size_request(300, -1)
        side_scroller.set_hexpand(False)
        side_scroller.set_vexpand(True)
        content.append(side_scroller)

        side_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        side_panel.set_margin_end(6)
        side_scroller.set_child(side_panel)

        self._library._build_library_controls(side_panel)
        self._library._build_saved_playlist_controls(side_panel)
        self.radio_details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._append_section_title(self.radio_details, "Station details")
        details_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        details_box.set_hexpand(True)
        self.radio_details.append(details_box)
        self.radio_details.set_visible(False)
        side_panel.append(self.radio_details)

        self.country_detail_label = self._append_detail_row(details_box, "Country")
        self.codec_detail_label = self._append_detail_row(details_box, "Codec")
        self.bitrate_detail_label = self._append_detail_row(details_box, "Bitrate")
        self.tags_detail_label = self._append_detail_row(details_box, "Tags")

        self.artist_detail_label = self._append_detail_row(details_box, "Artist")
        self.track_detail_label = self._append_detail_row(details_box, "Track")

        self._append_section_title(side_panel, "Data usage")

        self.data_usage_label = self._make_value_label(
            "0.0 MB session · 0.0 MB today · 0.0 MB/h est.",
            selectable=True,
        )
        side_panel.append(self.data_usage_label)

        self._library._build_favorite_controls(side_panel)
        self._library._build_playlist_controls(side_panel)

        hint = Gtk.Label(label="Tip: select a station and use ▶ Play below, or double-click it.")
        hint.set_xalign(0)
        hint.set_wrap(True)
        hint.add_css_class("dim-label")
        side_panel.append(hint)

    def _open_podcasts(self, _button: Gtk.Button | None) -> None:
        if self._podcasts is None or self._shutdown_controller.shutting_down:
            return
        try:
            profile_id, _ = self._ripping_profile_context()
            self._podcasts.open(profile_id, self.profile_name, embedded_host=self._podcast_page)
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
            self._podcasts.close()
            self.status_label.set_text(f"Could not open podcasts ({type(exc).__name__}).")

    def _open_local_library(self, _button: Gtk.Button | None) -> None:
        if (
            not self.player_capabilities.supports_local_audio
            or self._shutdown_controller.shutting_down
        ):
            return
        existing = getattr(self, "_local_library_dialog", None)
        if existing is not None and not existing.closed:
            existing.present()
            return
        if existing is not None and existing.busy:
            self.status_label.set_text("Previous local scan is still finishing.")
            return
        try:
            profile_id, _ = self._ripping_profile_context()
            root = get_local_audio_directory(profile_id) or ripping_profile_directory(
                data_directory=DATA_DIR,
                profile_id=profile_id,
                rips_directory=get_storage_directory("rips_directory"),
            )
        except (OSError, ValueError, RippingError) as exc:
            self.status_label.set_text(f"Could not open local library: {exc}")
            return
        profile_name = self.profile_name
        self._local_library_dialog = LocalLibraryDialog(
            self,
            root=root,
            is_current=lambda: (
                not self._shutdown_controller.shutting_down and self.profile_name == profile_name
            ),
            gtk=Gtk,
            glib=GLib,
            gio=Gio,
            ellipsize=Pango.EllipsizeMode.END,
            on_root=lambda directory: set_local_audio_directory(profile_id, directory),
            on_play=self.play_local_track,
            on_queue=self._start_local_queue,
            get_modes=lambda: (self._local_shuffle, self._local_repeat),
            on_close=lambda: self._sync_local_transport(),
            embedded_host=self._music_page,
        )
        self._local_library_dialog.set_active_track(self.current_local_track)
        self._local_library_dialog.present()
        self._local_library_dialog.scan()
        self._sync_local_transport()

    def _radio_menu_action(self, action: Callable[..., Any]) -> Callable[..., Any]:
        def activate(*args: Any) -> Any:
            self.library_stack.set_visible_child_name(Library.RADIO.value)
            return action(*args)

        return activate

    def _build_application_menu(self, container: Gtk.Box) -> None:
        self.application_menu_button, self.application_menu_popover = create_application_menu(
            self,
            callbacks={
                "station-add": MainWindow._radio_menu_action(
                    self, self._library.on_add_custom_station_clicked
                ),
                "station-import": MainWindow._radio_menu_action(
                    self, self._library.on_import_stations_clicked
                ),
                "station-import-url": MainWindow._radio_menu_action(
                    self, self._library.on_import_stations_url_clicked
                ),
                "preferences": self.on_preferences_clicked,
                "about": self.on_about_clicked,
            },
            gtk=Gtk,
            gio=Gio,
        )
        container.append(self.application_menu_button)

    def on_about_clicked(self, _button: Gtk.Button) -> None:
        popover = getattr(self, "application_menu_popover", None)
        if popover is not None:
            popover.popdown()

        dialog = Gtk.AboutDialog(transient_for=self, modal=True)
        dialog.set_destroy_with_parent(True)
        from gi.repository import Gdk

        logo_path = Path(__file__).resolve().parent / "assets" / "io.github.pitill0.Fluxtuner.png"
        dialog.set_logo(Gdk.Texture.new_from_filename(str(logo_path)))
        dialog.set_program_name(__app_name__)
        dialog.set_version(__version__)
        dialog.set_comments("Internet radio for terminal, desktop and web.")
        dialog.set_website("https://github.com/pitill0/fluxtuner")
        dialog.set_website_label("FluxTuner on GitHub")
        self._about_dialog = dialog
        dialog.present()

    def on_preferences_clicked(self, _button: Gtk.Button) -> None:
        """Present one preferences dialog per application window."""
        self.application_menu_popover.popdown()

        dialog = getattr(self, "_preferences_dialog", None)
        if dialog is not None:
            dialog.present()
            return

        dialog = create_preferences_dialog(
            self,
            appearance=self.configured_appearance,
            on_appearance_changed=self._apply_appearance_preference,
            storage_directories={
                "recordings_directory": get_storage_directory("recordings_directory"),
                "rips_directory": get_storage_directory("rips_directory"),
            },
            storage_defaults={
                "recordings_directory": DATA_DIR / "recordings",
                "rips_directory": DATA_DIR / "rips",
            },
            on_storage_changed=self._apply_storage_preference,
        )
        self._preferences_dialog = dialog
        dialog.connect("destroy", self._on_preferences_destroyed)
        dialog.present()

    def _on_preferences_destroyed(self, dialog: Gtk.Dialog) -> None:
        """Forget the destroyed dialog without retaining stale widgets."""
        if getattr(self, "_preferences_dialog", None) is dialog:
            self._preferences_dialog = None

    def _apply_storage_preference(
        self,
        key: str,
        directory: Path | None,
    ) -> None:
        """Validate and persist destinations for future jobs."""
        if directory is not None:
            validate_storage_destination(directory)
        set_storage_directory(key, directory)

    def _apply_appearance_preference(self, mode: AppearanceMode) -> None:
        """Persist and immediately apply the selected appearance."""
        self.configured_appearance = mode
        set_config_value("gtk_appearance", mode.value)

        if self.appearance_manager is not None:
            self.appearance_manager.apply(mode)

    def _build_bottom_playback_bar(self, root: Gtk.Box) -> None:
        self._build_local_transport(root)
        if self._podcasts is not None:
            self._podcasts.build_transport(root)
        playback_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        playback_bar.set_hexpand(True)
        playback_bar.set_halign(Gtk.Align.CENTER)
        playback_bar.set_valign(Gtk.Align.CENTER)
        playback_bar.set_homogeneous(False)
        root.append(playback_bar)

        self.play_button = Gtk.Button(label="▶ Play")
        self.play_button.add_css_class("suggested-action")
        self.play_button.set_size_request(112, -1)
        self.play_button.set_hexpand(False)
        self.play_button.set_tooltip_text("Play selected station / stop playback")
        self.play_button.connect("clicked", self.on_play_clicked)
        playback_bar.append(self.play_button)

        self.record_button = Gtk.Button(label="● Record")
        self.record_button.set_size_request(140, -1)
        self.record_button.set_hexpand(False)
        self.record_button.set_tooltip_text("Record selected station")
        self.record_button.connect("clicked", self.on_record_clicked)
        self.record_button.set_sensitive(self.recording_available)
        playback_bar.append(self.record_button)

        self.mute_button = Gtk.Button(label="Mute")
        self.mute_button.set_tooltip_text("Mute / unmute")
        self.mute_button.connect("clicked", self.on_mute_clicked)
        self.mute_button.set_sensitive(self.player.supports_mute())
        playback_bar.append(self.mute_button)

        self.volume_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        self.volume_scale.set_value(
            self.restored_volume if self.restored_volume is not None else 50
        )
        self.volume_scale.set_size_request(100, -1)
        self.volume_scale.set_hexpand(False)
        self.volume_scale.set_draw_value(False)
        supports_volume = self.player.supports_volume()
        self.volume_scale.set_tooltip_text(
            "Volume"
            if supports_volume
            else f"{self.player_backend_name} does not support live volume control."
        )
        self.volume_scale.connect("value-changed", self.on_volume_scale_changed)
        self.volume_scale.set_sensitive(supports_volume)
        playback_bar.append(self.volume_scale)

    def _build_local_transport(self, root: Gtk.Box) -> None:
        """Extra controls in the existing player area, not another player."""
        self.local_transport = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.local_transport.set_hexpand(True)
        self.local_transport.set_visible(False)
        root.append(self.local_transport)

        def button(icon: str, tooltip: str, callback: Callable[..., Any]) -> Gtk.Button:
            widget = Gtk.Button.new_from_icon_name(icon)
            widget.set_tooltip_text(tooltip)
            widget.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
            widget.connect("clicked", callback)
            self.local_transport.append(widget)
            return widget

        self.local_shuffle_button = button(
            "media-playlist-shuffle-symbolic", "Shuffle", self._toggle_local_shuffle
        )
        self.local_previous_button = button(
            "media-skip-backward-symbolic", "Previous track / restart current", self._previous_local
        )
        self.local_pause_button = button(
            "media-playback-pause-symbolic", "Pause local audio", self._pause_local
        )
        self.local_position_label = Gtk.Label(label="—:—")
        self.local_transport.append(self.local_position_label)
        self.local_seek_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1, 1)
        self.local_seek_scale.set_hexpand(True)
        self.local_seek_scale.set_draw_value(False)
        self.local_seek_scale.set_tooltip_text("Seek in current local track")
        self.local_seek_scale.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Seek in current local track"]
        )
        self.local_seek_scale.connect("change-value", self._seek_local_changed)
        self.local_transport.append(self.local_seek_scale)
        self.local_duration_label = Gtk.Label(label="—:—")
        self.local_transport.append(self.local_duration_label)
        self.local_next_button = button(
            "media-skip-forward-symbolic",
            "Next track",
            lambda _button: self._navigate_local_queue(1),
        )
        self.local_repeat_button = button(
            "media-playlist-repeat-symbolic", "Repeat off", self._cycle_local_repeat
        )
        self._local_transport_track: LocalTrack | None = None
        self._local_duration: float | None = None
        self._local_position: float | None = None
        self._local_seek_timer: int | None = None
        self._pending_local_seek: float | None = None

    def _toggle_local_shuffle(self, _button: Gtk.Button) -> None:
        self._set_local_queue_modes(not self._local_shuffle, self._local_repeat)

    def _cycle_local_repeat(self, _button: Gtk.Button) -> None:
        modes: tuple[RepeatMode, ...] = ("off", "all", "one")
        repeat = modes[(modes.index(self._local_repeat) + 1) % len(modes)]
        self._set_local_queue_modes(self._local_shuffle, repeat)

    def _previous_local(self, _button: Gtk.Button) -> None:
        if self.current_local_track is None:
            return
        if self._local_position is not None and self._local_position >= 3:
            self._seek_local_changed(self.local_seek_scale, None, 0.0)
        else:
            self._navigate_local_queue(-1)

    def _pause_local(self, _button: Gtk.Button) -> None:
        if self.current_local_track is None or not self.player.supports_pause():
            return
        try:
            self.player.toggle_pause()
        except Exception as exc:  # noqa: BLE001 - report the existing backend failure.
            self._playback_command_failed("Pause / resume", exc)
            return
        self.update_player_state()

    def _seek_local_changed(self, scale: Gtk.Scale, _scroll: Any, value: float) -> bool:
        track = self.current_local_track
        if (
            track is None
            or not self.player_capabilities.supports_local_seek
            or self._local_duration is None
            or not math.isfinite(value)
            or self._shutdown_controller.shutting_down
        ):
            return True
        target = max(0.0, min(value, self._local_duration))
        self._cancel_local_seek()
        self._pending_local_seek = target
        scale.set_value(target)
        self.local_position_label.set_text(self._local_time(target))
        # Coalesce dragging and repeated key events; the existing GTK loop owns IPC.
        self._local_seek_timer = GLib.timeout_add(120, self._commit_local_seek, track)
        return True

    def _cancel_local_seek(self) -> None:
        if self._local_seek_timer is not None:
            GLib.source_remove(self._local_seek_timer)
            self._local_seek_timer = None
        self._pending_local_seek = None

    def _commit_local_seek(self, track: LocalTrack) -> bool:
        self._local_seek_timer = None
        target, self._pending_local_seek = self._pending_local_seek, None
        if (
            target is None
            or self.current_local_track is not track
            or self._shutdown_controller.shutting_down
        ):
            return False
        try:
            self.player.seek_local(target)
        except Exception as exc:  # noqa: BLE001 - report the existing backend failure.
            self._playback_command_failed("Seek", exc)
            self._render_local_timing(True)
            return False
        self._local_position = target
        self._render_local_timing(True)
        return False

    @staticmethod
    def _local_time(seconds: float | None) -> str:
        if seconds is None:
            return "—:—"
        minutes, remainder = divmod(int(seconds), 60)
        return f"{minutes}:{remainder:02d}"

    @staticmethod
    def _local_number(value: Any, *, position: bool = False) -> float | None:
        if (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
            and (value >= 0 or (position and value > -1))
        ):
            # mpv 0.37 may report negative decoder preroll after paused seek to zero.
            return max(0.0, float(value))
        return None

    def _sync_local_transport(self, state: dict[str, Any] | None = None) -> None:
        track = self.current_local_track
        dialog = getattr(self, "_local_library_dialog", None)
        library_open = dialog is not None and not dialog.closed
        if dialog is not None and library_open:
            dialog.set_active_track(track)
        active = track is not None
        # A persistent library is no longer a reason to expose idle transport controls.
        visible = self.player_capabilities.supports_local_audio and active
        self.local_transport.set_visible(visible)
        if not visible:
            self._cancel_local_seek()
            self._local_transport_track = None
            self._local_duration = self._local_position = None
            self._update_record_button()
            return
        self.local_previous_button.set_sensitive(active and self._local_playback.queue is not None)
        self.local_next_button.set_sensitive(active and self._local_playback.queue is not None)
        self.local_pause_button.set_sensitive(active and self.player.supports_pause())
        self._sync_local_modes()
        if track is not self._local_transport_track:
            self._cancel_local_seek()
            self._local_transport_track = track
            self._local_duration = self._local_position = None
            self.local_pause_button.set_icon_name("media-playback-pause-symbolic")
            self.local_pause_button.set_tooltip_text("Pause local audio")
            self.local_pause_button.update_property(
                [Gtk.AccessibleProperty.LABEL], ["Pause local audio"]
            )
        if state is not None:
            self._apply_local_timing(state, active)
        self._render_local_timing(active)
        self._update_record_button()

    def _sync_local_modes(self) -> None:
        for widget, enabled in (
            (self.local_shuffle_button, self._local_shuffle),
            (self.local_repeat_button, self._local_repeat != "off"),
        ):
            widget.update_state(
                [Gtk.AccessibleState.PRESSED],
                [int(Gtk.AccessibleTristate.TRUE if enabled else Gtk.AccessibleTristate.FALSE)],
            )
            if enabled:
                widget.add_css_class("suggested-action")
            else:
                widget.remove_css_class("suggested-action")
        self.local_shuffle_button.set_tooltip_text(
            "Shuffle on" if self._local_shuffle else "Shuffle off"
        )
        self.local_repeat_button.set_tooltip_text(f"Repeat {self._local_repeat}")
        self.local_shuffle_button.update_property(
            [Gtk.AccessibleProperty.LABEL],
            ["Shuffle"],
        )
        self.local_repeat_button.update_property(
            [Gtk.AccessibleProperty.LABEL], [f"Repeat {self._local_repeat}"]
        )
        self.local_repeat_button.set_icon_name(
            "media-playlist-repeat-song-symbolic"
            if self._local_repeat == "one"
            else "media-playlist-repeat-symbolic"
        )

    def _apply_local_timing(self, state: dict[str, Any], active: bool) -> None:
        duration = self._local_number(state.get("duration")) if active else None
        position = self._local_number(state.get("position"), position=True) if active else None
        self._local_duration = duration if duration and duration > 0 else None
        self._local_position = position if self._local_duration is not None else None
        if self._local_duration is None or self._local_position is None:
            self._cancel_local_seek()
        paused = active and bool(state.get("paused"))
        self.local_pause_button.set_icon_name(
            "media-playback-start-symbolic" if paused else "media-playback-pause-symbolic"
        )
        action = "Resume local audio" if paused else "Pause local audio"
        self.local_pause_button.set_tooltip_text(action)
        self.local_pause_button.update_property([Gtk.AccessibleProperty.LABEL], [action])

    def _render_local_timing(self, active: bool) -> None:
        duration = self._local_duration
        position = (
            self._local_position if self._pending_local_seek is None else self._pending_local_seek
        )
        self.local_seek_scale.set_sensitive(
            active
            and self.player_capabilities.supports_local_seek
            and duration is not None
            and position is not None
        )
        self.local_seek_scale.set_range(0, duration or 1)
        self.local_seek_scale.set_value(min(position or 0, duration or 1))
        self.local_position_label.set_text(self._local_time(position))
        self.local_duration_label.set_text(self._local_time(duration))

    def _build_status_bar(self, root: Gtk.Box) -> None:
        self.status_label = Gtk.Label(label="Ready")
        self.status_label.set_hexpand(True)
        self.status_label.props.ellipsize = Pango.EllipsizeMode.END
        self.status_label.set_xalign(0)
        self.status_label.set_wrap(True)
        root.append(self.status_label)

    def _is_favorite_station(self, station: dict[str, Any]) -> bool:
        return self._library_controller.is_favorite_station(station)

    def _station_display_name(self, station: dict[str, Any]) -> str:
        return self._station_list._station_display_name(station)

    def _station_url(self, station: dict[str, Any] | None) -> str | None:
        return station_url(station)

    def _selected_station_key(self) -> str | None:
        return station_key(self.selected_station)

    def _render_results(self) -> None:
        self._station_list._render_results()
        if hasattr(self, "record_button"):
            self._update_record_button()

    def _set_view_status(
        self,
        view_name: str,
        count: int,
        *,
        detail: str | None = None,
        empty_message: str | None = None,
    ) -> None:
        """Set a consistent status message for list-like GUI views."""
        if count == 0 and empty_message:
            self.status_label.set_text(empty_message)
            return

        suffix = f" · {detail}" if detail else ""
        station_word = "station" if count == 1 else "stations"
        self.status_label.set_text(f"{view_name}{suffix} · {count} {station_word}")

    def _selected_search_source(self) -> str:
        sources = source_ids()
        selected = self.search_source_dropdown.get_selected()
        if not 0 <= selected < len(sources):
            raise ValueError("Unknown station discovery source.")
        return sources[selected]

    def _on_search_source_changed(self, _dropdown: Gtk.DropDown, _param: object) -> None:
        self._search_lifecycle.invalidate()
        self._view_state.show_search()
        self.last_search_results = []
        self.stations = []
        self.selected_station = None
        self._render_results()
        self._update_playlist_status()
        self._set_view_status("Search results", 0)

    def on_search_clicked(self, _widget: Gtk.Widget) -> None:
        query = self.search_entry.get_text().strip()
        country = self.country_entry.get_text().strip() or None
        min_bitrate_text = self.min_bitrate_entry.get_text().strip()
        min_bitrate = int(min_bitrate_text) if min_bitrate_text.isdigit() else None

        source = self._selected_search_source()
        profile_name = self.profile_name
        capabilities = self.player_capabilities
        generation = self._search_lifecycle.begin()
        self.status_label.set_text("Searching…")

        def worker() -> None:
            try:
                request = SearchRequest(
                    query=query,
                    country=country,
                    min_bitrate=min_bitrate,
                    limit=50,
                    source=source,
                )
                if source == "radio-browser":
                    result = self.search_service.search(request)
                else:
                    result = search_desktop_stations(
                        request,
                        profile_name=profile_name,
                        capabilities=capabilities,
                    )
                stations = discovery_result_stations(result)
            except Exception as exc:  # noqa: BLE001 - user-facing status in GTK GUI.
                GLib.idle_add(self._search_failed, generation, str(exc))
                return

            detail = provider_warnings(result) or None
            if detail is None:
                GLib.idle_add(self._search_finished, generation, stations)
            else:
                GLib.idle_add(self._search_finished, generation, stations, detail)

        threading.Thread(target=worker, daemon=True).start()

    def _search_failed(self, generation: int, message: str) -> bool:
        if not self._search_lifecycle.is_current(generation):
            return False
        self.status_label.set_text(f"Search failed: {message}")
        return False

    def _search_finished(
        self,
        generation: int,
        stations: list[dict[str, Any]],
        detail: str | None = None,
    ) -> bool:
        if not self._search_lifecycle.is_current(generation):
            return False
        self._view_state.show_search()
        self.last_search_results = stations
        self.stations = stations
        self._render_results()
        self._update_playlist_status()
        if detail is None:
            self._set_view_status("Search results", len(stations))
        else:
            self._set_view_status("Search results", len(stations), detail=detail)
        return False

    def _has_active_playback(self) -> bool:
        """Return True when there is an active player process."""
        is_playing = getattr(self.player, "is_playing", None)
        local = getattr(self, "current_local_track", None)
        if not callable(is_playing):
            return self.current_station is not None or local is not None

        try:
            return bool(is_playing())
        except Exception:
            return self.current_station is not None or local is not None

    def _playback_command_failed(self, action: str, exc: Exception) -> None:
        if action in {"Pause / resume", "Seek"} and isinstance(exc, LocalIPCTimeout):
            self.status_label.set_text(f"{action} not confirmed; may still take effect.")
        else:
            self.status_label.set_text(f"{action} failed: {exc}")

    def _has_transport_owner(self) -> bool:
        policy = MainWindow._native_presentation(self)
        return policy.show_finite_timing or self._has_active_playback()

    def on_play_clicked(self, _button: Gtk.Button) -> None:
        if MainWindow._has_transport_owner(self):
            self.on_stop_clicked(_button)
            return
        library = getattr(self, "_visible_library", Library.RADIO)
        if library is Library.PODCASTS:
            if self._podcasts is not None:
                self._podcasts.play_selected()
        elif library is Library.MUSIC:
            panel = getattr(self, "_local_library_dialog", None)
            if panel is not None and not panel.closed:
                panel.play_selected()
        else:
            self.play_selected_station()

    def on_record_clicked(self, _button: Gtk.Button) -> None:
        if self.recording_manager.active_session is not None:
            self.stop_recording()
            return
        self.start_selected_recording()

    def _recording_actions(self) -> RecordingController:
        """Bind narrow projection callbacks to the existing recording manager."""
        return RecordingController(
            manager=self.recording_manager,
            show_status=self.status_label.set_text,
            refresh_controls=self._update_record_button,
        )

    def start_station_recording(
        self,
        station: dict[str, Any],
    ) -> None:
        """Start recording one explicit station without changing selection."""
        shutdown = getattr(self, "_shutdown_controller", None)
        if shutdown is not None and shutdown.shutting_down:
            return
        if not MainWindow._native_presentation(self).show_record_start:
            self.status_label.set_text("Recording can only be started in Radio.")
            return
        MainWindow._recording_actions(self).start(
            station,
            available=self.recording_available,
            station_url=self._station_url,
            station_name=self._station_display_name,
            output_path=recording_output_path,
        )

    def start_selected_recording(self) -> None:
        if not self.recording_available:
            self.status_label.set_text("Recording unavailable: ffmpeg was not found in PATH.")
            self._update_record_button()
            return

        if not self.selected_station:
            self.status_label.set_text("Select a station first.")
            self._update_record_button()
            return

        start_station_recording = getattr(
            self,
            "start_station_recording",
            None,
        )
        if callable(start_station_recording):
            start_station_recording(self.selected_station)
            return

        MainWindow.start_station_recording(
            self,
            self.selected_station,
        )

    def on_context_record_clicked(
        self,
        _button: Gtk.Button,
        station: dict[str, Any],
    ) -> None:
        """Record the station targeted by a context-menu action."""
        self.start_station_recording(station)

    def on_context_stop_recording_clicked(
        self,
        _button: Gtk.Button,
        _station: dict[str, Any],
    ) -> None:
        """Stop the active recording from a station context-menu action."""
        self.stop_recording()

    def stop_recording(self) -> None:
        MainWindow._recording_actions(self).stop()

    def _update_record_button(self) -> None:
        if not hasattr(self, "record_button"):
            return

        policy = MainWindow._native_presentation(self)
        active = policy.show_record_stop
        self.record_button.set_label("■ Stop recording" if active else "● Record")
        self.record_button.set_tooltip_text(
            "Stop recording" if active else "Record selected station"
        )
        self.record_button.set_visible(active or policy.show_record_start)
        self.record_button.set_sensitive(active or policy.enable_record_start)

    def play_station(self, station: dict[str, Any]) -> None:
        """Play one explicit station without changing the selected station."""
        shutdown = getattr(self, "_shutdown_controller", None)
        if shutdown is not None and shutdown.shutting_down:
            return

        switching_local = getattr(self, "current_local_track", None) is not None
        podcasts = getattr(self, "_podcasts", None)
        switching_podcast = podcasts is not None and podcasts.active
        if podcasts is not None:
            podcasts.cancel_pending()

        def announce_buffering() -> None:
            if switching_local or switching_podcast:
                validate_stream_url(self._station_url(station))
                self.on_stop_clicked(self.play_button)
            self.status_label.set_text("Buffering…")

        result = coordinate_playback_start(
            station,
            player=self.player,
            player_backend_name=self.player_backend_name,
            player_capabilities=self.player_capabilities,
            profile_name=self.profile_name,
            restored_muted=self.restored_muted,
            station_supported=station_is_supported,
            unsupported_message=unsupported_station_message,
            station_url=self._station_url,
            announce_buffering=announce_buffering,
            apply_preferences_before_start=self._apply_player_preferences_before_start,
            apply_volume_after_start=self._set_player_volume_from_scale,
            apply_mute_after_start=self._set_player_mute,
            usage_tracker=self.usage_tracker,
            add_history_entry=add_history,
        )
        self.status_label.set_text(result.status)
        if not result.success or result.station is None:
            switched = (switching_local and self.current_local_track is None) or (
                switching_podcast and podcasts is not None and not podcasts.active
            )
            if switched:
                try:
                    self.on_stop_clicked(self.play_button)
                except Exception as exc:  # noqa: BLE001 - preserve backend cleanup failure.
                    self.status_label.set_text(f"{result.status}; stop failed: {exc}")
                    return
                self.status_label.set_text(result.status)
            return

        self._local_playback.clear()
        self.current_local_track = None
        self.current_station = result.station
        self.update_now_playing()
        self.update_data_usage()
        self.update_player_state()
        self._ensure_usage_timer()
        self._ensure_player_state_timer()
        self._update_play_stop_button()
        self._render_results()

    def _set_local_queue_modes(self, shuffle: bool, repeat: RepeatMode) -> None:
        self._local_shuffle, self._local_repeat = shuffle, repeat
        self._local_playback.set_modes(shuffle, repeat)
        if hasattr(self, "local_transport"):
            self._sync_local_transport()

    def _start_local_queue(self, queue: LocalQueue) -> str | None:
        error = self.play_local_track(queue.current, queue.root, queued=True)
        if error is None:
            self._local_playback.activate(queue)
            if hasattr(self, "local_transport"):
                self._sync_local_transport()
        return error

    def _advance_local_queue(self, queue: LocalQueue | None) -> None:
        if queue is None:
            self.on_stop_clicked(self.play_button)
            self.status_label.set_text("Local collection ended")
            return
        error = self._start_local_queue(queue)
        if error is not None:
            self.on_stop_clicked(self.play_button)
            self.status_label.set_text(error)

    def _navigate_local_queue(self, direction: int) -> None:
        if self._shutdown_controller.shutting_down:
            return
        target = self._local_playback.navigation_target(direction)
        if target is not None:
            self._advance_local_queue(target)

    def _refresh_local_queue(self, session: LocalPlaybackSession) -> bool:
        if self._shutdown_controller.shutting_down:
            return False
        result = self._local_playback.poll(session, self.player)
        if result.status is LocalPollStatus.STALE:
            return False
        if result.status is LocalPollStatus.RETRY:
            return True
        if result.status is LocalPollStatus.PLAYING:
            try:
                if result.snapshot is None:
                    raise RuntimeError("Local playback snapshot unavailable")
                self._render_player_state(result.snapshot)
            except Exception as exc:  # noqa: BLE001 - stop on projection failure.
                self.on_stop_clicked(self.play_button)
                self.status_label.set_text(f"Local playback failed: {exc}")
                return False
            return True
        if result.status is LocalPollStatus.FAILED:
            self.on_stop_clicked(self.play_button)
            self.status_label.set_text(result.error or "Local playback failed")
        else:
            self._advance_local_queue(result.next_queue)
        return False

    def play_local_track(
        self, track: LocalTrack, root: Path, *, queued: bool = False
    ) -> str | None:
        """Explicit local source switch; never use station history or metadata."""
        if self._shutdown_controller.shutting_down:
            return "FluxTuner is shutting down."
        if not self.player_capabilities.supports_local_audio:
            return "Local playback is not supported by this backend."
        try:
            resolve_local_mp3(track.path, root=root)
        except (OSError, RuntimeError) as exc:
            return str(exc)
        try:
            self.on_stop_clicked(self.play_button)
            if queued:
                self.player.play_queued_file(track.path, root=root)
            else:
                self.player.play_file(track.path, root=root)
            self._set_player_volume_from_scale()
            if self.player.supports_mute():
                self._set_player_mute(self.restored_muted)
        except Exception as exc:  # noqa: BLE001 - report backend errors to the UI.
            try:
                self.on_stop_clicked(self.play_button)
            except Exception as stop_exc:  # noqa: BLE001 - retain cleanup failure.
                return f"Local playback failed: {exc}; stop failed: {stop_exc}"
            return f"Local playback failed: {exc}"
        self.current_local_track = track
        self.update_now_playing()
        self.update_player_state()
        self._ensure_player_state_timer()
        self._update_play_stop_button()
        self.status_label.set_text("Playing local audio")
        return None

    def play_selected_station(self) -> None:
        if not self.selected_station:
            self.status_label.set_text("Select a station first.")
            return

        MainWindow.play_station(self, self.selected_station)

    def on_context_play_clicked(
        self,
        _button: Gtk.Button,
        station: dict[str, Any],
    ) -> None:
        """Play the station targeted by a context-menu action."""
        self.play_station(station)

    def _metadata_worker(self, stream_url: str, generation: int) -> None:
        try:
            metadata = fetch_stream_metadata(stream_url)
        except Exception:  # noqa: BLE001 - metadata failure must not escape the worker.
            metadata = None
        finally:
            GLib.idle_add(self._metadata_fetch_finished, generation)

        if metadata:
            GLib.idle_add(
                self._update_metadata_labels,
                generation,
                metadata,
            )

    def _update_metadata_labels(
        self,
        generation: int,
        metadata: dict[str, Any],
    ) -> bool:
        projection = self._metadata_lifecycle.accept(generation, metadata)
        if projection is None:
            return False

        self.artist_detail_label.set_text(projection.artist)
        self.track_detail_label.set_text(projection.track)
        return False

    def _metadata_fetch_finished(self, generation: int) -> bool:
        self._metadata_lifecycle.finish_fetch(generation)
        return False

    def _clear_metadata_labels(self) -> None:
        if hasattr(self, "artist_detail_label"):
            self.artist_detail_label.set_text("—")
        if hasattr(self, "track_detail_label"):
            self.track_detail_label.set_text("—")

    def _start_metadata_polling(self) -> None:
        self._metadata_lifecycle.start()

        if self._metadata_timer_id is None:
            self._metadata_timer_id = GLib.timeout_add_seconds(15, self._tick_metadata)

        self._tick_metadata()

    def _stop_metadata_polling(self) -> None:
        self._metadata_lifecycle.stop()
        if self._metadata_timer_id is not None:
            GLib.source_remove(self._metadata_timer_id)
            self._metadata_timer_id = None
        self._clear_metadata_labels()

    def _tick_metadata(self) -> bool:
        if not self.current_station or not self._has_active_playback():
            self._stop_metadata_polling()
            return False

        stream_url = self._station_url(self.current_station)
        if not stream_url:
            return True

        generation = self._metadata_lifecycle.begin_fetch()
        if generation is None:
            return True

        threading.Thread(
            target=self._metadata_worker,
            args=(stream_url, generation),
            daemon=True,
        ).start()

        return True

    def update_now_playing(self) -> None:
        if hasattr(self, "radio_details"):
            policy = self._native_presentation()
            self.radio_details.set_visible(policy.show_radio_metadata)
            title = {
                AudioSource.IDLE: "Now Playing",
                AudioSource.RADIO: "Now Playing · Radio",
                AudioSource.MUSIC: "Now Playing · Music",
                AudioSource.PODCAST: "Now Playing · Podcast",
            }[policy.source]
            self.now_playing_source_label.set_text(title)
        if hasattr(self, "local_transport"):
            self._sync_local_transport()
        artwork = getattr(self, "_artwork", None)
        artwork_box = getattr(self, "now_playing_artwork_box", None)
        if artwork is not None and artwork_box is not None:
            artwork.invalidate("player")
            previous = artwork_box.get_first_child()
            if previous is not None:
                artwork_box.remove(previous)
        if not self.current_station:
            local = getattr(self, "current_local_track", None)
            podcasts = getattr(self, "_podcasts", None)
            if podcasts is not None and podcasts.title is not None:
                self.now_playing_label.set_text(podcasts.title)
            else:
                self.now_playing_label.set_text(
                    self.tray_now_playing_text() if local is not None else "Nothing playing"
                )
            if hasattr(self, "country_detail_label"):
                self.country_detail_label.set_text("—")
                self.codec_detail_label.set_text("—")
                self.bitrate_detail_label.set_text("—")
                self.tags_detail_label.set_text("—")
            self._stop_metadata_polling()
            return

        station = self.current_station

        if artwork is not None and artwork_box is not None:
            picture = artwork.widget(station, scope="player", size=64)
            if isinstance(picture, Gtk.Picture):
                picture.set_can_shrink(True)
                picture.set_content_fit(Gtk.ContentFit.CONTAIN)
                picture.set_hexpand(True)
                picture.set_vexpand(True)
            artwork_box.append(picture)

        self.now_playing_label.set_text(self._station_display_name(station))
        self.country_detail_label.set_text(station_country(station))
        self.codec_detail_label.set_text(station_codec(station))
        self.bitrate_detail_label.set_text(f"{station_bitrate(station)} kbps")
        self.tags_detail_label.set_text(library_tags_text(station))

        self._start_metadata_polling()

    def _apply_player_preferences_before_start(self) -> None:
        if not self.player.supports_volume():
            set_volume = getattr(self.player, "set_volume", None)
            if callable(set_volume):
                set_volume(self._current_volume_value())

    def _restore_playback_preferences(self) -> None:
        state = get_playback_state()

        volume = state.get("volume")
        if isinstance(volume, int):
            self.restored_volume = volume

        self.restored_muted = bool(state.get("muted", False))

    def _current_volume_value(self) -> int:
        return int(round(self.volume_scale.get_value()))

    def _set_player_volume_from_scale(self) -> None:
        if not self.player.supports_volume():
            return
        self.player.set_volume(self._current_volume_value())

    def _set_player_mute(self, muted: bool) -> None:
        set_mute = getattr(self.player, "set_mute", None)
        if callable(set_mute):
            set_mute(muted)

    def _persist_playback_preferences(self) -> None:
        save_playback_state(
            volume=self.restored_volume,
            muted=self._player_muted_state(),
        )

    def _player_muted_state(self) -> bool:
        try:
            state = self.player.get_state()
        except Exception:  # noqa: BLE001
            return self.restored_muted
        return bool(state.get("muted", self.restored_muted))

    def on_mute_clicked(self, _button: Gtk.Button) -> None:
        if not self.player.supports_mute():
            self.status_label.set_text(f"{self.player_backend_name} does not support live mute.")
            return

        if not self._has_active_playback():
            self.status_label.set_text("Nothing is playing.")
            return

        try:
            self.player.toggle_mute()
        except Exception as exc:  # noqa: BLE001 - user-facing status in GTK GUI.
            self._playback_command_failed("Mute", exc)
            return

        self.update_player_state()
        self.restored_muted = self._player_muted_state()
        self._persist_playback_preferences()
        self.status_label.set_text("Toggled mute")

    def on_volume_scale_changed(self, _scale: Gtk.Scale) -> None:
        self.restored_volume = self._current_volume_value()

        if not self._has_active_playback():
            save_playback_state(volume=self.restored_volume)
            return

        try:
            self._set_player_volume_from_scale()
        except Exception as exc:  # noqa: BLE001 - user-facing status in GTK GUI.
            self._playback_command_failed("Volume", exc)
            return

        self.update_player_state()
        self._persist_playback_preferences()

    def _update_favorite_buttons(self) -> None:
        self._library._update_favorite_buttons()
        if hasattr(self, "record_button"):
            self._update_record_button()

    def _update_playlist_status(self) -> None:
        self._library._update_playlist_status()

    def tray_now_playing_text(self) -> str:
        """Return a tray-friendly description of the current station."""
        podcasts = getattr(self, "_podcasts", None)
        if podcasts is not None and podcasts.title is not None:
            return podcasts.title
        local = getattr(self, "current_local_track", None)
        if local is not None:
            return local.title.encode("utf-8", errors="backslashreplace").decode("utf-8")
        if self.current_station is None:
            return "Nothing playing"
        return self._station_display_name(self.current_station)

    def tray_can_stop(self) -> bool:
        """Return whether the tray Stop action should be enabled."""
        return self._has_active_playback()

    def tray_stop(self) -> None:
        """Stop playback through the same path as the main GTK UI."""
        if not self._has_active_playback():
            return
        self.on_stop_clicked(self.play_button)

    def on_stop_clicked(self, _button: Gtk.Button) -> None:
        podcasts = getattr(self, "_podcasts", None)
        if podcasts is not None:
            podcasts.cancel_pending()
            podcasts.finish()
        self._local_playback.clear()
        if hasattr(self, "local_transport"):
            self._cancel_local_seek()
        self._stop_usage_timer()
        self._stop_player_state_timer()
        result = coordinate_playback_stop(
            player=self.player,
            usage_tracker=self.usage_tracker,
        )
        self._stop_metadata_polling()
        self.update_data_usage()
        self.current_station = None
        self.current_local_track = None
        self.update_now_playing()
        self.update_player_state()
        self._update_play_stop_button()
        self.status_label.set_text(result.status)
        self._render_results()

    def _ensure_player_state_timer(self) -> None:
        """Refresh the player state label while playback is active."""
        if self._player_state_timer_id is None:
            self._player_state_timer_id = GLib.timeout_add_seconds(1, self._refresh_player_state)

    def _stop_player_state_timer(self) -> None:
        """Stop the periodic player state refresh."""
        if self._player_state_timer_id is not None:
            GLib.source_remove(self._player_state_timer_id)
            self._player_state_timer_id = None

    def _refresh_player_state(self) -> bool:
        """GTK timeout callback used while a player process is active."""
        podcasts = getattr(self, "_podcasts", None)
        if podcasts is not None and podcasts.active:
            return podcasts.poll()
        session = self._local_playback.session
        if session is not None:
            return self._refresh_local_queue(session)
        if not self._has_active_playback():
            self._player_state_timer_id = None
            if getattr(self, "current_local_track", None) is not None:
                self.current_local_track = None
                self.update_now_playing()
                self.status_label.set_text("Local playback ended")
            self.update_player_state()
            return False

        self.update_player_state()
        return True

    def _update_mute_button(self, muted: bool | None = None) -> None:
        if not hasattr(self, "mute_button"):
            return

        if muted is None:
            muted = False

        self.mute_button.set_label("Unmute" if muted else "Mute")

    def update_player_state(self) -> None:
        if not hasattr(self, "player_state_label"):
            return

        get_state = getattr(self.player, "get_state", None)
        if not callable(get_state):
            if hasattr(self, "local_transport"):
                self._sync_local_transport({})
            playing = self._has_active_playback()
            playback = "playing" if playing else "stopped"
            self.player_state_label.set_text(f"Player: {self.player_backend_name} · {playback}")
            self._update_mute_button(None)
            self._update_play_stop_button()
            return

        try:
            state = get_state()
        except Exception as exc:  # noqa: BLE001 - user-facing status in GTK GUI.
            self.player_state_label.set_text(
                f"Player: {self.player_backend_name} · state unavailable"
            )
            self._playback_command_failed("Player state", exc)
            if hasattr(self, "local_transport"):
                self._sync_local_transport({})
            self._update_mute_button(None)
            self._update_play_stop_button()
            return

        self._render_player_state(state)

    def _render_player_state(self, state: dict[str, Any]) -> None:
        if not hasattr(self, "player_state_label"):
            return
        if hasattr(self, "local_transport"):
            self._sync_local_transport(state if state.get("playing") else {})
        if not state.get("playing"):
            self.player_state_label.set_text(f"Player: {self.player_backend_name} · stopped")
            self._update_mute_button(None)
            self._update_play_stop_button()
            return

        is_muted = bool(state.get("muted"))
        muted = "muted" if is_muted else "sound on"
        volume = state.get("volume")
        volume_text = f" · volume {int(volume)}%" if isinstance(volume, int | float) else ""

        self.player_state_label.set_text(
            f"Player: {self.player_backend_name} · playing · {muted}{volume_text}"
        )
        self._update_mute_button(is_muted)
        self._update_play_stop_button()

    def _update_play_stop_button(self) -> None:
        if not hasattr(self, "play_button"):
            return

        if MainWindow._has_transport_owner(self):
            self.play_button.set_label("■ Stop")
            self.play_button.set_tooltip_text("Stop playback")
            return

        self.play_button.set_label("▶ Play")
        self.play_button.set_tooltip_text("Play selected item in the current library")

    def _ensure_usage_timer(self) -> None:
        """Refresh the data usage label while playback is active."""
        if self._usage_timer_id is None:
            self._usage_timer_id = GLib.timeout_add_seconds(1, self._refresh_data_usage)

    def _stop_usage_timer(self) -> None:
        """Stop the periodic data usage refresh."""
        if self._usage_timer_id is not None:
            GLib.source_remove(self._usage_timer_id)
            self._usage_timer_id = None

    def _refresh_data_usage(self) -> bool:
        """GTK timeout callback used while a station is playing."""
        if self.current_station is None:
            self._usage_timer_id = None
            return False

        self.update_data_usage()
        return True

    def _show_quit_confirmation(
        self,
        *,
        on_confirm: Callable[[], None],
        on_cancel: Callable[[], None],
    ) -> None:
        """Ask before interrupting unfinished recording work."""
        dialog = Gtk.Dialog(
            title="Recording in progress",
            transient_for=self,
            modal=True,
        )
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Stop recording & Quit", Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)

        content = dialog.get_content_area()
        content.set_spacing(12)
        for margin in (
            "margin_top",
            "margin_bottom",
            "margin_start",
            "margin_end",
        ):
            setattr(content.props, margin, 16)

        message = Gtk.Label(
            label=(
                "A recording is still active or finishing. "
                "Quitting FluxTuner will request that it stop. "
                "Do you want to continue?"
            )
        )
        message.set_wrap(True)
        content.append(message)

        response_handled = False

        def respond(current: Gtk.Dialog, response: int) -> None:
            nonlocal response_handled
            if response_handled:
                return
            response_handled = True

            current.destroy()
            if response == Gtk.ResponseType.ACCEPT:
                on_confirm()
            else:
                on_cancel()

        dialog.connect("response", respond)
        dialog.present()

    def request_quit(self, *, on_complete: Callable[[], None]) -> None:
        """Delegate explicit application quit to the shared shutdown owner."""
        self._shutdown_controller.request_quit(on_complete=on_complete)

    def _prepare_quit(self) -> None:
        """Make an accepted quit exit instead of hiding to the tray."""
        self.close_to_tray = False

    def _stop_background_activity(self) -> None:
        """Cancel window-owned activity after shutdown has blocked new work."""
        podcasts = getattr(self, "_podcasts", None)
        if podcasts is not None:
            podcasts.close()
            podcasts.finish()
        self._local_playback.clear()
        if hasattr(self, "local_transport"):
            self._cancel_local_seek()
        artwork = getattr(self, "_artwork", None)
        if artwork is not None:
            artwork.close()
        local_library = getattr(self, "_local_library_dialog", None)
        if local_library is not None and not local_library.closed:
            local_library.close()
        self._ripping_controller.stop_monitoring()
        self._stop_usage_timer()
        self._stop_player_state_timer()
        self._stop_metadata_polling()
        self.usage_tracker.stop()

    def shutdown(self, *, on_complete: Callable[[], None] | None = None) -> bool:
        """Request nonblocking finalization through the shutdown controller."""
        return self._shutdown_controller.shutdown(on_complete=on_complete)

    def _show_shutdown_warning(
        self,
        *,
        on_wait: Callable[[], None],
        on_force: Callable[[], None],
        has_error: bool,
    ) -> None:
        """Only an explicit user response may abandon unfinished recordings."""
        dialog = Gtk.Dialog(
            title="Recording has not finished",
            transient_for=self,
            modal=True,
        )
        dialog.add_button("Keep waiting", Gtk.ResponseType.CANCEL)
        dialog.add_button("Quit anyway", Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        content = dialog.get_content_area()
        content.set_spacing(12)
        content.props.margin_top = 16
        content.props.margin_bottom = 16
        content.props.margin_start = 16
        content.props.margin_end = 16
        if has_error:
            detail = "A recording could not be finalized successfully. "
        else:
            detail = "A recording is still being finalized. "
        label = Gtk.Label(
            label=(
                detail + "Quitting anyway may leave the current file incomplete. "
                "Already finalized tracks are not intentionally removed."
            )
        )
        label.set_wrap(True)
        content.append(label)
        answered = False

        def respond(current: Gtk.Dialog, response: int) -> None:
            nonlocal answered
            if answered:
                return
            answered = True
            current.destroy()
            if response == Gtk.ResponseType.ACCEPT:
                on_force()
            else:
                on_wait()

        dialog.connect("response", respond)
        dialog.present()

    def on_close_request(self, _window: Gtk.Window) -> bool:
        """Hide to tray or defer destruction until ripping workers finish."""
        if self._shutdown_controller.close_authorized:
            return False
        if getattr(self, "close_to_tray", False):
            self.set_visible(False)
            return True

        pending_completion = self._shutdown_controller.pending_completion
        if pending_completion is not None:
            if MainWindow.shutdown(self, on_complete=pending_completion):
                pending_completion()
            return True

        self.request_quit(on_complete=self.close)
        return True

    def update_data_usage(self) -> None:
        if hasattr(self, "data_usage_label"):
            self.data_usage_label.set_text(
                format_usage_line(self.usage_tracker.snapshot()).replace("Data: ", "")
            )
