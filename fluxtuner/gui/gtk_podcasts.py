# SPDX-License-Identifier: MIT
"""GTK podcast dialog and single-episode ownership; uses the existing mpv controller."""

from __future__ import annotations

import math
import sqlite3
import threading
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from typing import Any

from fluxtuner.core import db, podcast_playback, podcast_store
from fluxtuner.core.podcast_playback import PodcastSession
from fluxtuner.core.podcast_status import (
    clock_text,
    refresh_is_stale,
    refresh_timestamp,
    request_reason,
)
from fluxtuner.network.podcast_feed import PodcastSnapshot, fetch_podcast_feed, probe_podcast_media
from fluxtuner.players.mpv import MpvController
from fluxtuner.players.podcast_playback import NativePodcastPlayback

_OPERATION_ERRORS = (ValueError, RuntimeError, OSError, sqlite3.Error)


class GtkPodcasts:
    """One window-owned dialog, one worker at a time and one existing player.

    All GTK/SQLite mutations and playback commands are serialized on the GTK
    thread. The worker only fetches/probes; cancelled generations never commit.
    """

    def __init__(self, parent: Any, player: MpvController, gtk: Any, glib: Any) -> None:
        self.parent = parent
        self.player = player
        self.gtk = gtk
        self.glib = glib
        self.dialog: Any = None
        self.profile_id = 0
        self.profile_name: str | None = None
        self.generation = 0
        self.busy = False
        self.preview: PodcastSnapshot | None = None
        self.playback = NativePodcastPlayback(player)
        self.subscriptions: list[sqlite3.Row] = []
        self.episodes: list[sqlite3.Row] = []
        self.rendering = False
        self._seek_timer: int | None = None
        self._pending_seek: float | None = None

    @property
    def session(self) -> PodcastSession | None:
        return self.playback.session

    @property
    def active(self) -> bool:
        return self.session is not None

    @property
    def title(self) -> str | None:
        return self.session.title if self.session is not None else None

    def _button(self, box: Any, label: str, action: Callable[[], None]) -> Any:
        button = self.gtk.Button(label=label)
        button.connect("clicked", lambda _button: action())
        box.append(button)
        return button

    def build_transport(self, root: Any) -> None:
        g = self.gtk
        self.transport = g.Box(orientation=g.Orientation.HORIZONTAL, spacing=8)
        self.transport.set_margin_start(12)
        self.transport.set_margin_end(12)
        self.pause_button = self._button(self.transport, "Pause", self.pause)
        self.timing = g.Label(label="Podcast · --:-- / --:--")
        self.transport.append(self.timing)
        self.slider = g.Scale.new_with_range(g.Orientation.HORIZONTAL, 0, 1, 1)
        self.slider.set_draw_value(False)
        self.slider.set_hexpand(True)
        self.slider.connect("change-value", self._seek_changed)
        self.transport.append(self.slider)
        self.slider.set_tooltip_text("Seek in current podcast episode")
        self.transport.set_visible(False)
        root.append(self.transport)

    def _seek_changed(self, scale: Any, _scroll: Any, value: float) -> bool:
        session = self.session
        if (
            session is None
            or not scale.get_sensitive()
            or not session.duration
            or not math.isfinite(value)
            or self.parent._shutdown_controller.shutting_down
        ):
            return True
        target = max(0.0, min(value, session.duration))
        self._cancel_seek()
        self._pending_seek = target
        scale.set_value(target)
        self.timing.set_text(f"Podcast · {clock_text(target)} / {clock_text(session.duration)}")
        # Match the local library: coalesce drag and keyboard events on GTK.
        self._seek_timer = self.glib.timeout_add(120, self._commit_seek, session)
        return True

    def _cancel_seek(self) -> None:
        if self._seek_timer is not None:
            self.glib.source_remove(self._seek_timer)
            self._seek_timer = None
        self._pending_seek = None

    def _commit_seek(self, session: PodcastSession) -> bool:
        if self.session is not session:
            return False
        self._seek_timer = None
        target, self._pending_seek = self._pending_seek, None
        if target is None or self.parent._shutdown_controller.shutting_down:
            return False
        if not self.playback.seek(session, target):
            self._status("Podcast seek not confirmed; the media may not support seeking.")
            self.slider.set_value(session.position)
            self.timing.set_text(
                f"Podcast · {clock_text(session.position)} / {clock_text(session.duration)}"
            )
        return False

    def _status(self, message: str) -> None:
        if self.dialog is not None:
            self.status.set_text(message)
        self.parent.status_label.set_text(message)

    def open(self, profile_id: int, profile_name: str | None) -> None:
        if self.dialog is not None:
            self.dialog.present()
            return
        self.profile_id = profile_id
        self.profile_name = profile_name
        g = self.gtk
        self.dialog = g.Dialog(title="Podcasts", transient_for=self.parent, modal=False)
        self.dialog.set_destroy_with_parent(True)
        self.dialog.set_default_size(760, 500)
        self.dialog.add_button("Close", g.ResponseType.CLOSE)
        self.dialog.connect("response", lambda *_args: self.close())
        self.dialog.connect("close-request", self._close_requested)
        self.dialog.connect("destroy", self._destroyed)
        content = self.dialog.get_content_area()
        content.set_spacing(8)
        for side in ("top", "bottom", "start", "end"):
            getattr(content, f"set_margin_{side}")(12)
        self._build_feed_controls(content)
        self._build_episode_list(content)
        self.reload()
        self.dialog.set_focus(self.entry)
        self.dialog.present()
        self.entry.grab_focus()
        selected = self._selected_subscription()
        if selected is not None and not self.busy:
            stamp = refresh_timestamp(selected["refreshed_at"])
            if refresh_is_stale(stamp, datetime.now(UTC)):
                self.refresh()

    def _build_feed_controls(self, content: Any) -> None:
        g = self.gtk
        row = g.Box(orientation=g.Orientation.HORIZONTAL, spacing=6)
        self.entry = g.Entry()
        self.entry.set_placeholder_text("Public HTTPS podcast RSS URL")
        self.entry.set_hexpand(True)
        self.entry.connect("changed", self._entry_changed)
        self.entry.connect("activate", lambda *_args: self.preview_feed())
        row.append(self.entry)
        self.preview_button = self._button(row, "Preview RSS", self.preview_feed)
        self.follow_button = self._button(row, "Follow", self.follow)
        self.cancel_button = self._button(row, "Cancel", self.cancel_pending)
        content.append(row)
        row = g.Box(orientation=g.Orientation.HORIZONTAL, spacing=6)
        self.dropdown = g.DropDown.new(g.StringList.new([]), None)
        self.dropdown.set_hexpand(True)
        self.dropdown.connect("notify::selected", self._subscription_changed)
        row.append(self.dropdown)
        self.refresh_button = self._button(row, "Refresh", self.refresh)
        self.unfollow_button = self._button(row, "Unfollow", self.unfollow)
        content.append(row)
        self.refresh_label = g.Label()
        self.refresh_label.set_xalign(0)
        self.refresh_label.add_css_class("dim-label")
        self.refresh_label.set_visible(False)
        content.append(self.refresh_label)
        self.status = g.Label(label="Follow a podcast using its RSS feed.")
        self.status.set_xalign(0)
        self.status.set_wrap(True)
        content.append(self.status)

    def _build_episode_list(self, content: Any) -> None:
        g = self.gtk
        self.selection = g.SingleSelection.new(g.StringList.new([]))
        self.selection.connect("notify::selected", lambda *_args: self._sync_buttons())
        factory = g.SignalListItemFactory()
        factory.connect("setup", self._setup_row)
        factory.connect("bind", self._bind_row)
        self.view = g.ListView.new(self.selection, factory)
        self.view.add_css_class("results-list")
        self.view.connect("activate", self._activate_episode)
        scroll = g.ScrolledWindow()
        scroll.set_vexpand(True)
        scroll.set_policy(g.PolicyType.NEVER, g.PolicyType.AUTOMATIC)
        scroll.set_child(self.view)
        content.append(scroll)
        actions = g.Box(orientation=g.Orientation.HORIZONTAL, spacing=6)
        self.play_button = self._button(actions, "Play episode", self.play_selected)
        self.listened_button = self._button(actions, "Toggle listened", self.toggle_listened)
        content.append(actions)

    def _setup_row(self, _factory: Any, item: Any) -> None:
        label = self.gtk.Label()
        label.set_xalign(0)
        label.set_wrap(True)
        label.set_margin_top(5)
        label.set_margin_bottom(5)
        item.set_child(label)

    @staticmethod
    def _bind_row(_factory: Any, item: Any) -> None:
        item.get_child().set_text(item.get_item().get_string())

    def _entry_changed(self, _entry: Any) -> None:
        self.preview = None
        if self.busy:
            self.cancel_pending()
        self._sync_buttons()

    def _subscription_changed(self, *_args: Any) -> None:
        if not self.rendering:
            self.cancel_pending()
            self.reload_episodes()

    def _selected_subscription(self) -> sqlite3.Row | None:
        index = self.dropdown.get_selected()
        return self.subscriptions[index] if 0 <= index < len(self.subscriptions) else None

    def _selected_episode(self) -> sqlite3.Row | None:
        index = self.selection.get_selected()
        return self.episodes[index] if 0 <= index < len(self.episodes) else None

    def _sync_buttons(self) -> None:
        if self.dialog is None or not hasattr(self, "play_button"):
            return
        subscription = self._selected_subscription()
        episode = self._selected_episode()
        self._update_refresh_label(subscription)
        self.preview_button.set_sensitive(not self.busy)
        self.follow_button.set_sensitive(not self.busy and self.preview is not None)
        self.cancel_button.set_sensitive(self.busy)
        self.refresh_button.set_sensitive(not self.busy and subscription is not None)
        self.unfollow_button.set_sensitive(not self.busy and subscription is not None)
        self.play_button.set_sensitive(
            not self.busy and episode is not None and bool(episode["present"])
        )
        self.listened_button.set_sensitive(not self.busy and episode is not None)

    def _update_refresh_label(self, subscription: sqlite3.Row | None) -> None:
        self.refresh_label.set_visible(subscription is not None)
        if subscription is None:
            self.refresh_label.set_text("")
            return
        stamp = refresh_timestamp(subscription["refreshed_at"])
        if stamp is None:
            self.refresh_label.set_text("Last updated: unknown · Stale")
            return
        text = f"Last updated: {stamp:%Y-%m-%d %H:%M UTC}"
        if refresh_is_stale(stamp, datetime.now(UTC)):
            text += " · Stale"
        self.refresh_label.set_text(text)

    def reload(self, selected_id: int | None = None) -> None:
        if self.dialog is None:
            return
        current = self._selected_subscription()
        if selected_id is None and current is not None:
            selected_id = int(current["id"])
        with closing(db.connect()) as conn:
            self.subscriptions = podcast_store.list_subscriptions(conn, self.profile_id)
        self.rendering = True
        try:
            self.dropdown.set_model(
                self.gtk.StringList.new([row["title"] for row in self.subscriptions])
            )
            index = next(
                (i for i, row in enumerate(self.subscriptions) if row["id"] == selected_id), 0
            )
            if self.subscriptions:
                self.dropdown.set_selected(index)
        finally:
            self.rendering = False
        self.reload_episodes()

    @staticmethod
    def _episode_text(row: sqlite3.Row) -> str:
        state = (
            "Listened" if row["listened"] else f"Progress: {clock_text(row['position_seconds'])}"
        )
        if not row["present"]:
            state += " · No longer in feed"
        return (
            f"{row['title']}\n{row['published'] or ''} · "
            f"Duration: {clock_text(row['duration_seconds'])} · {row['mime_type']} · {state}"
        )

    def reload_episodes(self) -> None:
        if self.dialog is None:
            return
        previous = self._selected_episode()
        selected = self._selected_subscription()
        with closing(db.connect()) as conn:
            self.episodes = (
                []
                if selected is None
                else podcast_store.list_episodes(conn, self.profile_id, selected["id"])
            )
        self.selection.set_model(
            self.gtk.StringList.new([self._episode_text(row) for row in self.episodes])
        )
        if previous is not None:
            index = next(
                (i for i, row in enumerate(self.episodes) if row["id"] == previous["id"]), 0
            )
            if self.episodes:
                self.selection.set_selected(index)
        self._sync_buttons()

    def cancel_pending(self) -> None:
        self.generation += 1
        self.preview = None
        if self.busy and self.dialog is not None:
            self.status.set_text("Cancelled; waiting for the current network request to finish.")
        self._sync_buttons()

    def _run(self, action: Callable[[], Any], done: Callable[[Any], None]) -> None:
        if self.busy or self.dialog is None:
            return
        self.generation += 1
        generation = self.generation
        self.busy = True
        self._sync_buttons()
        self._status("Loading…")
        threading.Thread(target=self._worker, args=(generation, action, done), daemon=True).start()

    def _worker(
        self, generation: int, action: Callable[[], Any], done: Callable[[Any], None]
    ) -> None:
        try:
            result = action()
        except _OPERATION_ERRORS as exc:
            self.glib.idle_add(self._complete, generation, done, None, request_reason(exc))
        else:
            self.glib.idle_add(self._complete, generation, done, result, None)

    def _complete(
        self, generation: int, done: Callable[[Any], None], result: Any, error: str | None
    ) -> bool:
        self.busy = False
        self._sync_buttons()
        if self.dialog is None:
            return False
        if generation != self.generation or self.parent.profile_name != self.profile_name:
            self.status.set_text("Cancelled request discarded.")
            return False
        if self.parent._shutdown_controller.shutting_down:
            return False
        if error is not None:
            self._status(f"Podcast request failed: {error}. Existing subscriptions were kept.")
        else:
            try:
                done(result)
            except _OPERATION_ERRORS as exc:
                reason = request_reason(exc)
                self._status(f"Podcast operation failed: {reason}. Existing data was kept.")
        self._sync_buttons()
        return False

    def preview_feed(self) -> None:
        url = self.entry.get_text().strip()
        self.preview = None
        self._run(lambda: fetch_podcast_feed(url), self._show_preview)

    def _show_preview(self, snapshot: PodcastSnapshot) -> None:
        if snapshot.feed is None:
            raise ValueError("Missing feed preview.")
        self.preview = snapshot
        feed = snapshot.feed
        self._status(
            f"{feed.title} · {len(feed.episodes)} supported · {feed.unsupported_items} unsupported. Select Follow to save and open episodes."
        )

    def follow(self) -> None:
        if self.busy or self.preview is None:
            return
        try:
            with closing(db.connect()) as conn, conn:
                subscription_id = podcast_store.follow(conn, self.profile_id, self.preview)
        except _OPERATION_ERRORS:
            self._status("Could not follow podcast (already followed or storage unavailable).")
            return
        self.preview = None
        self.reload(subscription_id)
        self._status("Podcast followed.")

    def refresh(self) -> None:
        selected = self._selected_subscription()
        if selected is None:
            return
        subscription_id = int(selected["id"])
        revision = int(selected["revision"])
        self._run(
            lambda: fetch_podcast_feed(
                selected["feed_url"], etag=selected["etag"], last_modified=selected["last_modified"]
            ),
            lambda snapshot: self._apply_refresh(subscription_id, revision, snapshot),
        )

    def _apply_refresh(
        self, subscription_id: int, revision: int, snapshot: PodcastSnapshot
    ) -> None:
        with closing(db.connect()) as conn, conn:
            podcast_store.refresh(conn, self.profile_id, subscription_id, revision, snapshot)
        self.reload(subscription_id)
        self._status("Podcast updated." if snapshot.feed is not None else "Podcast is up to date.")

    def unfollow(self) -> None:
        selected = self._selected_subscription()
        if self.busy or selected is None:
            return
        if self.active:
            self._status("Stop the current podcast before unfollowing.")
            return
        confirmation = self.gtk.Dialog(
            title="Unfollow podcast?", transient_for=self.dialog, modal=True
        )
        confirmation.set_destroy_with_parent(True)
        confirmation.get_content_area().append(
            self.gtk.Label(label="This removes the subscription and its listening progress.")
        )
        confirmation.add_button("Cancel", self.gtk.ResponseType.CANCEL)
        confirmation.add_button("Unfollow", self.gtk.ResponseType.OK)
        generation = self.generation
        confirmation.connect(
            "response",
            lambda dialog, response: self._confirm_unfollow(
                dialog, response, selected["id"], generation
            ),
        )
        confirmation.present()

    def _confirm_unfollow(
        self, dialog: Any, response: int, subscription_id: int, generation: int
    ) -> None:
        dialog.destroy()
        if (
            response != self.gtk.ResponseType.OK
            or self.dialog is None
            or generation != self.generation
            or self.active
        ):
            return
        try:
            with closing(db.connect()) as conn, conn:
                podcast_store.unfollow(conn, self.profile_id, subscription_id)
            self.reload()
            self._status("Podcast unfollowed.")
        except _OPERATION_ERRORS:
            self._status("Could not unfollow podcast.")

    def toggle_listened(self) -> None:
        selected = self._selected_episode()
        if self.busy or selected is None:
            return
        try:
            with closing(db.connect()) as conn, conn:
                podcast_store.set_listened(
                    conn, self.profile_id, selected["id"], not selected["listened"]
                )
            self.reload_episodes()
        except _OPERATION_ERRORS:
            self._status("Could not update listened state.")

    def _activate_episode(self, _view: Any, index: int) -> None:
        self.selection.set_selected(index)
        self.play_selected()

    def play_selected(self) -> None:
        selected = self._selected_episode()
        if self.busy or selected is None or not selected["present"]:
            return
        episode_id = int(selected["id"])
        url = str(selected["enclosure_url"])
        restart = bool(selected["listened"])
        self._run(
            lambda: probe_podcast_media(url),
            lambda fmt: self._start(episode_id, url, fmt, restart=restart),
        )

    def _start(self, episode_id: int, url: str, demuxer: str, *, restart: bool = False) -> None:
        with closing(db.connect()) as conn:
            episode = podcast_playback.validate_episode(conn, self.profile_id, episode_id, url)
        self.parent.on_stop_clicked(self.parent.play_button)
        # DB failures before the session is established retain M1 error handling.
        try:
            self.playback.start(
                self.profile_id, episode_id, episode["title"], url, demuxer, restart=restart
            )
            self.parent._set_player_volume_from_scale()
            self.parent._set_player_mute(self.parent.restored_muted)
        except _OPERATION_ERRORS:
            if self.active:
                self.finish(sample=False)
                self.player.stop()
            raise
        self._cancel_seek()
        self.transport.set_visible(True)
        self.slider.set_sensitive(False)
        self.parent.update_now_playing()
        self.parent._ensure_player_state_timer()
        self.parent._update_play_stop_button()
        self._status("Starting podcast…")

    def _render_transport(self, session: PodcastSession, state: dict[str, Any]) -> None:
        duration = session.duration
        seekable = bool(state.get("seekable") and duration)
        self.pause_button.set_label("Resume" if state.get("paused") else "Pause")
        self.slider.set_sensitive(seekable)
        if not seekable:
            self._cancel_seek()
        position = session.position if self._pending_seek is None else self._pending_seek
        if duration is not None:
            self.slider.set_range(0, duration)
            self.slider.set_value(min(position, duration))
        self.timing.set_text(f"Podcast · {clock_text(position)} / {clock_text(duration)}")

    def _render_sample(self, session: PodcastSession, state: dict[str, Any]) -> None:
        self._render_transport(session, state)
        self.parent._render_player_state(state)

    def poll(self) -> bool:
        result = self.playback.poll(self._render_sample, self._status)
        if not result.active and result.message is not None:
            return self._ended(result.message, listened=result.listened)
        return result.active

    def _ended(self, message: str, *, listened: bool) -> bool:
        self.finish(sample=False, listened=True if listened else None)
        try:
            self.parent.on_stop_clicked(self.parent.play_button)
        except _OPERATION_ERRORS:
            message = "Podcast stopped with a player cleanup error."
        self._status(message)
        return False

    def pause(self) -> None:
        if not self.playback.pause():
            self._status("Podcast pause/resume not confirmed.")

    def finish(self, *, sample: bool = True, listened: bool | None = None) -> None:
        self._cancel_seek()
        saved = self.playback.finish(sample=sample, listened=listened)
        if saved is None:
            return
        if not saved:
            self._status("Could not save final podcast progress.")
        self.transport.set_visible(False)
        if self.dialog is not None:
            try:
                self.reload_episodes()
            except _OPERATION_ERRORS:
                self._status("Could not refresh the podcast list.")

    def _destroyed(self, _dialog: Any) -> None:
        if self.dialog is _dialog:
            self.dialog = None
            self.cancel_pending()

    def _close_requested(self, _dialog: Any) -> bool:
        self.close()
        return True

    def close(self) -> None:
        if self.dialog is not None:
            dialog, self.dialog = self.dialog, None
            self.cancel_pending()
            dialog.destroy()
