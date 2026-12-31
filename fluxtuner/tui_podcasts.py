# SPDX-License-Identifier: MIT
"""Textual podcast view: presentation and one bounded network worker only."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from threading import Lock
from typing import Any

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, DataTable, Input, Select, Static

from fluxtuner.core import db, podcast_store
from fluxtuner.core.podcast_status import (
    clock_text,
    refresh_is_stale,
    refresh_timestamp,
    request_reason,
)
from fluxtuner.network.podcast_discovery import (
    SearchHit,
    SearchRequest,
    SearchResult,
    configured_provider_ids,
    native_search_message,
    search_native,
)
from fluxtuner.network.podcast_feed import PodcastSnapshot, fetch_podcast_feed, probe_podcast_media
from fluxtuner.tui_local_library import literal_path

_ERRORS = (ValueError, RuntimeError, OSError, sqlite3.Error)


class PodcastPanel(Vertical):
    """Persistent view; worker results are committed only by the UI owner."""

    DEFAULT_CSS = """
    PodcastPanel { width: 1fr; height: 1fr; display: none; }
    PodcastPanel #podcast-add-toggle { height: 3; width: 100%; }
    PodcastPanel #podcast-add-body { height: 1fr; width: 100%; display: none; }
    PodcastPanel #podcast-library-body { height: 1fr; width: 100%; }
    PodcastPanel #podcast-url, PodcastPanel #podcast-subscription { height: 3; }
    PodcastPanel #podcast-feed-actions, PodcastPanel #podcast-episode-actions { height: 3; }
    PodcastPanel #podcast-catalog-search-row, PodcastPanel #podcast-catalog-result-row { height: 3; }
    PodcastPanel #podcast-catalog-query { width: 1fr; }
    PodcastPanel #podcast-catalog-country { width: 8; }
    PodcastPanel #podcast-catalog-provider { width: 16; }
    PodcastPanel #podcast-catalog-results { width: 1fr; }
    PodcastPanel #podcast-catalog-search, PodcastPanel #podcast-catalog-use { width: 12; }
    PodcastPanel Button { width: 1fr; min-width: 8; }
    PodcastPanel #podcast-episodes { height: 1fr; width: 1fr; }
    PodcastPanel #podcast-freshness, PodcastPanel #podcast-status { height: auto; min-height: 1; }
    """

    def __init__(
        self,
        *,
        play: Callable[[int, int, str, str, bool], bool],
        back: Callable[[], None],
        active: Callable[[], bool],
        intent: Callable[[], int],
        timing: Callable[[int, sqlite3.Row], tuple[float | None, float | None, bool]] | None = None,
    ) -> None:
        super().__init__(id="podcasts")
        self._play_episode, self._back_to_radio, self._has_active_podcast, self._source_intent = (
            play,
            back,
            active,
            intent,
        )
        self._timing = timing
        self._profile_id = 0
        self._profile_current: Callable[[], bool] = lambda: False
        self._view_closed = True
        self._generation = 0
        self._request_busy = False
        self._physical = Lock()
        self._preview: PodcastSnapshot | None = None
        self._preview_url = ""
        self._subscriptions: dict[int, sqlite3.Row] = {}
        self._episodes: dict[int, sqlite3.Row] = {}
        self._subscription: int | None = None
        self._confirm_unfollow: int | None = None
        self._catalog_ids = configured_provider_ids()
        self._catalog_hits: tuple[SearchHit, ...] = ()

    def compose(self) -> ComposeResult:
        yield Button("Add podcast", id="podcast-add-toggle")
        with VerticalScroll(id="podcast-add-body"):
            if self._catalog_ids:
                with Horizontal(id="podcast-catalog-search-row"):
                    yield Select[str](
                        [(name, name) for name in self._catalog_ids],
                        value=self._catalog_ids[0],
                        allow_blank=False,
                        id="podcast-catalog-provider",
                    )
                    yield Input(
                        placeholder="Search (sent to catalog)",
                        id="podcast-catalog-query",
                        max_length=120,
                    )
                    yield Input(value="US", id="podcast-catalog-country", max_length=2)
                    yield Button("Search", id="podcast-catalog-search")
                with Horizontal(id="podcast-catalog-result-row"):
                    yield Select[int]([], prompt="Catalog results", id="podcast-catalog-results")
                    yield Button("Use RSS", id="podcast-catalog-use", disabled=True)
            yield Input(placeholder="Public HTTPS podcast RSS URL", id="podcast-url")
            with Horizontal(id="podcast-feed-actions"):
                yield Button("Preview", id="podcast-preview")
                yield Button("Follow", id="podcast-follow", disabled=True)
                yield Button("Cancel", id="podcast-cancel", disabled=True)
                yield Button("Radio", id="podcast-back")
        with Vertical(id="podcast-library-body"):
            yield Select[int]([], prompt="Subscription", id="podcast-subscription")
            with Horizontal(id="podcast-episode-actions"):
                yield Button("Refresh", id="podcast-refresh", disabled=True)
                yield Button("Unfollow", id="podcast-unfollow", disabled=True)
                yield Button("Play", id="podcast-play", disabled=True)
                yield Button("Listened", id="podcast-listened", disabled=True)
            yield Static("", id="podcast-freshness", markup=False)
            yield DataTable(id="podcast-episodes", cursor_type="row", zebra_stripes=True)
        yield Static("", id="podcast-status", markup=False)

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_column("Episode", key="episode")
        table.add_column("Duration", key="duration")
        table.add_column("Progress", key="progress")

    def _set_add_open(self, opened: bool, *, focus: bool = True) -> None:
        self.query_one("#podcast-add-body", VerticalScroll).display = opened
        self.query_one("#podcast-library-body", Vertical).display = not opened
        self.query_one("#podcast-add-toggle", Button).label = (
            "Back to episodes" if opened else "Add podcast"
        )
        if focus:
            if opened:
                selector = "#podcast-catalog-query" if self._catalog_ids else "#podcast-url"
                self.query_one(selector, Input).focus()
            else:
                self.query_one(DataTable).focus()

    @on(Button.Pressed, "#podcast-add-toggle")
    def toggle_add(self) -> None:
        if not self._view_closed:
            self._set_add_open(not self.query_one("#podcast-add-body", VerticalScroll).display)

    def focus_episodes(self) -> None:
        self._set_add_open(False)

    def open_view(self, profile_id: int, current: Callable[[], bool]) -> None:
        if self._profile_id != profile_id:
            self._generation += 1
            self._subscription = None
            self._subscriptions.clear()
            self._episodes.clear()
            self._preview = None
            self._preview_url = ""
            self._clear_catalog()
            if self._catalog_ids:
                self.query_one("#podcast-catalog-query", Input).value = ""
            self.query_one("#podcast-url", Input).value = ""
        self._profile_id, self._profile_current = profile_id, current
        self._view_closed = False
        self.display = True
        self.reload()
        self._set_add_open(False)
        subscription = self._subscriptions.get(self._subscription or -1)
        if (
            subscription is not None
            and not self._request_busy
            and refresh_is_stale(refresh_timestamp(subscription["refreshed_at"]), datetime.now(UTC))
        ):
            self.refresh_feed()

    def leave_view(self) -> None:
        self._view_closed = True
        self._generation += 1
        self._preview = None
        self._confirm_unfollow = None
        self._clear_catalog()
        if self._catalog_ids:
            self.query_one("#podcast-catalog-query", Input).value = ""
        self._set_add_open(False, focus=False)
        self.display = False

    def on_unmount(self) -> None:
        self._view_closed = True
        self._generation += 1

    def _status(self, message: str) -> None:
        self.query_one("#podcast-status", Static).update(literal_path(message))

    def _valid(self, generation: int) -> bool:
        return not self._view_closed and generation == self._generation and self._profile_current()

    def _selected(self) -> sqlite3.Row | None:
        table = self.query_one(DataTable)
        if not 0 <= table.cursor_row < table.row_count:
            return None
        key = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
        return self._episodes.get(int(key)) if key is not None else None

    def _sync(self) -> None:
        enabled = not self._request_busy and not self._view_closed and self._profile_current()
        if self._catalog_ids:
            self.query_one("#podcast-catalog-search", Button).disabled = not enabled
            self.query_one("#podcast-catalog-use", Button).disabled = (
                not enabled
                or not self._catalog_hits
                or not isinstance(self.query_one("#podcast-catalog-results", Select).value, int)
            )
        row = self._selected()
        subscription = self._subscriptions.get(self._subscription or -1)
        self.query_one("#podcast-preview", Button).disabled = not enabled
        self.query_one("#podcast-follow", Button).disabled = not enabled or self._preview is None
        self.query_one("#podcast-cancel", Button).disabled = not self._request_busy
        for name in ("refresh", "unfollow"):
            self.query_one(f"#podcast-{name}", Button).disabled = (
                not enabled or subscription is None
            )
        self.query_one("#podcast-play", Button).disabled = (
            not enabled or row is None or not row["present"]
        )
        self.query_one("#podcast-listened", Button).disabled = not enabled or row is None
        self.query_one("#podcast-unfollow", Button).label = (
            "Confirm" if self._confirm_unfollow is not None else "Unfollow"
        )
        label = ""
        if subscription is not None:
            stamp = refresh_timestamp(subscription["refreshed_at"])
            label = (
                "Last updated: unknown"
                if stamp is None
                else f"Last updated: {stamp:%Y-%m-%d %H:%M UTC}"
            )
            if refresh_is_stale(stamp, datetime.now(UTC)):
                label += " · Stale"
        self.query_one("#podcast-freshness", Static).update(label)

    def reload(self, selected_id: int | None = None) -> None:
        if self._view_closed or not self._profile_current():
            return
        try:
            with closing(db.connect()) as conn:
                rows = podcast_store.list_subscriptions(conn, self._profile_id)
            self._subscriptions = {int(row["id"]): row for row in rows}
            chosen = selected_id if selected_id is not None else self._subscription
            if chosen not in self._subscriptions:
                chosen = next(iter(self._subscriptions), None)
            self._subscription = chosen
            select = self.query_one("#podcast-subscription", Select)
            select.set_options(
                [
                    (Text(literal_path(row["title"])), key)
                    for key, row in self._subscriptions.items()
                ]
            )
            if chosen is None:
                select.clear()
            else:
                select.value = chosen
            self.reload_episodes()
        except _ERRORS as exc:
            self._status("Could not load podcasts: " + request_reason(exc))
            self._sync()

    def _episode_cells(self, row: sqlite3.Row) -> tuple[str, str]:
        position, duration, active = (
            self._timing(self._profile_id, row)
            if self._timing is not None
            else (row["position_seconds"], row["duration_seconds"], False)
        )
        progress = clock_text(position)
        if row["listened"]:
            progress = f"{progress} · Listened" if active else "Listened"
        if not row["present"]:
            progress += " · unavailable"
        return clock_text(duration), progress

    def update_active_episode(self, profile_id: int, episode_id: int) -> None:
        if self._view_closed or profile_id != self._profile_id or not self._profile_current():
            return
        row = self._episodes.get(episode_id)
        if row is None:
            return
        table = self.query_one(DataTable)
        duration, progress = self._episode_cells(row)
        key = str(episode_id)
        for column, value in (("duration", duration), ("progress", progress)):
            if table.get_cell(key, column) != value:
                table.update_cell(key, column, value, update_width=True)

    def reload_episodes(self) -> None:
        if self._view_closed or not self._profile_current():
            return
        table = self.query_one(DataTable)
        previous = self._selected()
        table.clear()
        self._episodes.clear()
        if self._subscription is not None:
            with closing(db.connect()) as conn:
                rows = podcast_store.list_episodes(conn, self._profile_id, self._subscription)
            for i, row in enumerate(rows):
                key = int(row["id"])
                self._episodes[key] = row
                duration, progress = self._episode_cells(row)
                table.add_row(
                    Text(literal_path(row["title"])),
                    duration,
                    progress,
                    key=str(key),
                )
                if previous is not None and key == previous["id"]:
                    table.move_cursor(row=i)
        self._sync()

    @on(Select.Changed, "#podcast-subscription")
    def subscription_changed(self, event: Select.Changed) -> None:
        if (
            self._view_closed
            or event.value != self.query_one("#podcast-subscription", Select).value
        ):
            return
        value = event.value if isinstance(event.value, int) else None
        if value == self._subscription or (value is not None and value not in self._subscriptions):
            return
        self._generation += 1
        self._confirm_unfollow = None
        self._subscription = value
        try:
            self.reload_episodes()
        except _ERRORS as exc:
            self._status("Could not load episodes: " + request_reason(exc))
            self._sync()

    @on(DataTable.RowHighlighted, "#podcast-episodes")
    def highlighted(self, event: DataTable.RowHighlighted) -> None:
        event.stop()
        if not self._view_closed:
            self._sync()

    @on(DataTable.RowSelected, "#podcast-episodes")
    def selected(self, event: DataTable.RowSelected) -> None:
        event.stop()
        self.activate_cursor()

    def _clear_catalog(self) -> None:
        self._catalog_hits = ()
        if self._catalog_ids:
            self.query_one("#podcast-catalog-results", Select).set_options([])

    @on(Input.Changed, "#podcast-catalog-query")
    @on(Input.Changed, "#podcast-catalog-country")
    def catalog_input_changed(self, event: Input.Changed) -> None:
        if not self._view_closed and event.value == event.input.value:
            self._generation += 1
            self._clear_catalog()
            self._sync()

    @on(Select.Changed, "#podcast-catalog-provider")
    def catalog_provider_changed(self, event: Select.Changed) -> None:
        if not self._view_closed and event.value == event.select.value:
            self._generation += 1
            self._clear_catalog()
            self._sync()

    @on(Button.Pressed, "#podcast-catalog-search")
    def search_catalog(self) -> None:
        if self._view_closed or self._request_busy or not self._profile_current():
            return
        provider_id = self.query_one("#podcast-catalog-provider", Select).value
        if not isinstance(provider_id, str) or provider_id not in self._catalog_ids:
            return
        try:
            request = SearchRequest(
                self.query_one("#podcast-catalog-query", Input).value,
                self.query_one("#podcast-catalog-country", Input).value,
            )
        except ValueError:
            self._status("Enter a search query and a two-letter country code.")
            return
        self._clear_catalog()
        self._preview = None

        # Compare actual inputs again: Textual change messages can still be queued.
        def complete(result: SearchResult) -> None:
            if (
                self.query_one("#podcast-catalog-query", Input).value.strip() == request.query
                and self.query_one("#podcast-catalog-country", Input).value.upper()
                == request.country
                and self.query_one("#podcast-catalog-provider", Select).value == provider_id
            ):
                self._show_catalog(result)

        self._run(lambda: search_native(request, provider_id), complete)

    def _show_catalog(self, result: SearchResult) -> None:
        self._catalog_hits = result.hits
        select = self.query_one("#podcast-catalog-results", Select)
        select.set_options(
            [
                (Text(literal_path(f"{hit.title} — {hit.author}")), i)
                for i, hit in enumerate(result.hits)
            ]
        )
        if result.hits:
            select.value = 0
        self._status(native_search_message(result))

    @on(Select.Changed, "#podcast-catalog-results")
    def catalog_result_changed(self) -> None:
        if not self._view_closed:
            self._sync()

    @on(Button.Pressed, "#podcast-catalog-use")
    def use_catalog_hit(self) -> None:
        if self._request_busy or not self._valid(self._generation):
            return
        index = self.query_one("#podcast-catalog-results", Select).value
        if isinstance(index, int) and 0 <= index < len(self._catalog_hits):
            self._preview = None
            self.query_one("#podcast-url", Input).value = self._catalog_hits[index].feed_url
            self._sync()
            self._status("Catalog RSS selected. Preview before following.")

    @on(Input.Changed, "#podcast-url")
    def url_changed(self, event: Input.Changed) -> None:
        if (
            not self._view_closed
            and event.value == self.query_one("#podcast-url", Input).value
            and event.value.strip() != self._preview_url
        ):
            self._preview = None
            self._generation += 1
            self._sync()

    @on(Button.Pressed, "#podcast-cancel")
    def cancel(self) -> None:
        self._generation += 1
        self._clear_catalog()
        self._status("Cancelled. Previous request is finishing.")

    @on(Button.Pressed, "#podcast-back")
    def back(self) -> None:
        self._back_to_radio()

    def _run(self, action: Callable[[], Any], done: Callable[[Any], None]) -> None:
        if self._view_closed or self._request_busy or not self._profile_current():
            return
        self._confirm_unfollow = None
        self._generation += 1
        self._request_busy = True
        self._sync()
        self._status("Working…")
        self._request(action, done, self._generation)

    def _physical_request(self, action: Callable[[], Any]) -> Any:
        # Cancellation of an asyncio waiter cannot release a still-running thread.
        if not self._physical.acquire(blocking=False):
            raise ValueError("Previous podcast request is still finishing.")
        try:
            return action()
        finally:
            self._physical.release()

    @work(group="podcast-network")
    async def _request(
        self, action: Callable[[], Any], done: Callable[[Any], None], generation: int
    ) -> None:
        try:
            result = await asyncio.to_thread(self._physical_request, action)
            if self._valid(generation):
                done(result)
        except _ERRORS as exc:
            if self._valid(generation):
                self._status("Podcast request failed: " + request_reason(exc))
        finally:
            self._request_busy = False
            if self.is_mounted and not self._view_closed:
                self._sync()

    @on(Button.Pressed, "#podcast-preview")
    def preview(self) -> None:
        url = self.query_one("#podcast-url", Input).value.strip()
        self._preview = None
        self._preview_url = url

        def complete(snapshot: PodcastSnapshot) -> None:
            if self.query_one("#podcast-url", Input).value.strip() != url or snapshot.feed is None:
                return
            self._preview = snapshot
            self._status(
                f"{snapshot.feed.title} · {len(snapshot.feed.episodes)} supported · {snapshot.feed.unsupported_items} unsupported. Follow to save."
            )

        self._run(lambda: fetch_podcast_feed(url), complete)

    @on(Button.Pressed, "#podcast-follow")
    def follow(self) -> None:
        if (
            self._request_busy
            or not self._valid(self._generation)
            or self._preview is None
            or self.query_one("#podcast-url", Input).value.strip() != self._preview_url
        ):
            return
        try:
            with closing(db.connect()) as conn, conn:
                key = podcast_store.follow(conn, self._profile_id, self._preview)
            self._preview = None
            self.reload(key)
            self._status("Podcast followed.")
            self._set_add_open(False)
        except _ERRORS as exc:
            self._status("Could not follow podcast: " + request_reason(exc))

    @on(Button.Pressed, "#podcast-refresh")
    def refresh_feed(self) -> None:
        row = self._subscriptions.get(self._subscription or -1)
        if row is None:
            return

        def complete(snapshot: PodcastSnapshot) -> None:
            with closing(db.connect()) as conn, conn:
                podcast_store.refresh(conn, self._profile_id, row["id"], row["revision"], snapshot)
            self.reload(row["id"])
            self._status(
                "Podcast updated." if snapshot.feed is not None else "Podcast is up to date."
            )

        self._run(
            lambda: fetch_podcast_feed(
                row["feed_url"], etag=row["etag"], last_modified=row["last_modified"]
            ),
            complete,
        )

    @on(Button.Pressed, "#podcast-unfollow")
    def unfollow(self) -> None:
        key = self._subscription
        if self._request_busy or key is None or not self._valid(self._generation):
            return
        if self._has_active_podcast():
            self._confirm_unfollow = None
            self._status("Stop the current podcast before unfollowing.")
            self._sync()
            return
        if self._confirm_unfollow != key:
            self._confirm_unfollow = key
            self._status("Unfollowing removes listening progress. Press Confirm to proceed.")
            self._sync()
            return
        self._confirm_unfollow = None
        try:
            with closing(db.connect()) as conn, conn:
                podcast_store.unfollow(conn, self._profile_id, key)
            self.reload()
            self._status("Podcast unfollowed.")
        except _ERRORS as exc:
            self._status("Could not unfollow podcast: " + request_reason(exc))
            self._sync()

    @on(Button.Pressed, "#podcast-listened")
    def toggle_listened(self) -> None:
        row = self._selected()
        if self._request_busy or row is None or not self._valid(self._generation):
            return
        self._confirm_unfollow = None
        try:
            with closing(db.connect()) as conn, conn:
                podcast_store.set_listened(conn, self._profile_id, row["id"], not row["listened"])
            self.reload_episodes()
        except _ERRORS as exc:
            self._status("Could not update listened state: " + request_reason(exc))

    @on(Button.Pressed, "#podcast-play")
    def activate_cursor(self) -> None:
        if self.query_one("#podcast-add-body", VerticalScroll).display:
            return
        row = self._selected()
        if row is None or not row["present"]:
            return
        intent = self._source_intent()
        profile_id = self._profile_id
        url = str(row["enclosure_url"])

        def complete(demuxer: str) -> None:
            if intent != self._source_intent():
                self._status("Playback request superseded.")
                return
            if self._play_episode(profile_id, int(row["id"]), url, demuxer, bool(row["listened"])):
                self._status("Starting podcast…")
            else:
                self._status("Could not start podcast. See playback status.")

        self._run(lambda: probe_podcast_media(url), complete)
