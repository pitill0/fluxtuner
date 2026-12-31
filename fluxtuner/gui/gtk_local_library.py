# SPDX-License-Identifier: MIT
"""GTK local audio library, separate from station state."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fluxtuner.core.local_audio import LocalScan, LocalTrack, discover_local_audio
from fluxtuner.core.local_queue import LocalQueue, RepeatMode


def preview_text(scan: LocalScan, root: Path) -> str:
    return "\n".join(
        str(track.path.relative_to(root))
        .encode("utf-8", errors="backslashreplace")
        .decode("utf-8")
        .replace("\r", "\\r")
        .replace("\n", "\\n")
        for track in scan.tracks
    )


def preview_status(scan: LocalScan) -> str:
    status = f"{len(scan.tracks)} MP3 candidates · {scan.visited} entries inspected"
    if scan.truncated:
        status += " · Scan limit reached; results incomplete"
    if scan.errors:
        status += f" · {scan.errors} filesystem errors"
    return status


class LocalLibraryDialog:
    """Own one nonmodal library and at most one active scan for that dialog."""

    def __init__(
        self,
        parent: Any,
        *,
        root: Path,
        is_current: Callable[[], bool],
        gtk: Any,
        glib: Any,
        on_play: Callable[[LocalTrack, Path], str | None] | None = None,
        on_root: Callable[[Path], None] | None = None,
        gio: Any = None,
        ellipsize: Any = None,
        on_queue: Callable[[LocalQueue], str | None] | None = None,
        get_modes: Callable[[], tuple[bool, RepeatMode]] | None = None,
        on_close: Callable[[], None] | None = None,
        shuffle: bool = False,
        repeat: RepeatMode = "off",
        embedded_host: Any = None,
    ) -> None:
        self._gtk = gtk
        self._glib = glib
        self._is_current = is_current
        self._on_play = on_play
        self._on_root = on_root
        self._on_queue = on_queue
        self._get_modes = get_modes
        self._on_close = on_close
        self._active_path: Path | None = None
        self._row_indices: dict[Path, int] = {}
        self._shuffle = shuffle
        self._repeat = repeat
        self._gio = gio
        self._ellipsize = ellipsize
        self._chooser: Any = None
        self._scan_root: Path | None = None
        self._tracks: tuple[LocalTrack, ...] = ()
        self.closed = False
        self.busy = False
        self._embedded_host = embedded_host
        self._parent = parent
        if embedded_host is None:
            self.dialog = gtk.Dialog(title="Local audio library", transient_for=parent, modal=False)
            self.dialog.set_destroy_with_parent(True)
            self.dialog.set_default_size(700, 450)
            self.dialog.add_button("Close", gtk.ResponseType.CLOSE)
            content = self.dialog.get_content_area()
        else:
            self.dialog = None
            content = gtk.Box(orientation=gtk.Orientation.VERTICAL)
            content.set_vexpand(True)
            embedded_host.append(content)
        self.content = content
        content.set_spacing(8)
        for side in ("top", "bottom", "start", "end"):
            getattr(content, f"set_margin_{side}")(12)
        label = gtk.Label(label="Local directory (current profile's captures by default)")
        label.set_xalign(0)
        label.set_tooltip_text("Choose a trusted directory containing completed MP3 files.")
        content.append(label)
        self.entry = gtk.Entry()
        self.entry.set_text(str(root))
        path_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.entry.set_hexpand(True)
        path_row.append(self.entry)
        self.browse = gtk.Button.new_from_icon_name("folder-open-symbolic")
        self.browse.set_tooltip_text("Choose local audio directory")
        self.browse.update_property(
            [gtk.AccessibleProperty.LABEL], ["Choose local audio directory"]
        )
        self.browse.connect("clicked", self._browse)
        path_row.append(self.browse)
        self._scan_button = gtk.Button.new_from_icon_name("view-refresh-symbolic")
        self._scan_button.set_tooltip_text("Refresh local audio library")
        self._scan_button.update_property(
            [gtk.AccessibleProperty.LABEL], ["Refresh local audio library"]
        )
        self._scan_button.connect("clicked", lambda _button: self.scan())
        path_row.append(self._scan_button)
        self.entry.connect("activate", lambda _entry: self.scan())
        content.append(path_row)
        self.status = gtk.Label(label="Read-only preview · backend has no local playback")
        self.status.set_xalign(0)
        self.status.set_wrap(True)
        content.append(self.status)
        self.selection = gtk.SingleSelection.new(gtk.StringList.new([]))
        factory = gtk.SignalListItemFactory()
        factory.connect("setup", self._setup_row)
        factory.connect("bind", self._bind_row)
        self.view = gtk.ListView.new(self.selection, factory)
        self.view.add_css_class("results-list")
        self.view.add_css_class("local-audio-list")
        self.view.connect("activate", self._activate)
        scroller = gtk.ScrolledWindow()
        scroller.add_css_class("results-scroller")
        scroller.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)
        scroller.set_child(self.view)
        content.append(scroller)
        if on_play is not None:
            play_label = "Play from selected" if on_queue is not None else "Play selected MP3"
            if self.dialog is None:
                self._play_button = gtk.Button(label=play_label)
                self._play_button.connect("clicked", lambda _button: self.play_selected())
                content.append(self._play_button)
            else:
                self._play_button = self.dialog.add_button(play_label, gtk.ResponseType.APPLY)
            self._play_button.set_sensitive(False)
            self.status.set_text("Choose a directory, then double-click a track to play.")
        if self.dialog is not None:
            self.dialog.connect("response", self._respond)
            self.dialog.connect("close-request", self._close_requested)
            self.dialog.connect("destroy", self._destroyed)

    def present(self) -> None:
        if self.dialog is not None:
            self.dialog.present()

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            if self._chooser is not None:
                self._chooser.destroy()
                self._chooser = None
            if self.dialog is not None:
                self.dialog.destroy()
            elif self._embedded_host is not None:
                self._embedded_host.remove(self.content)
            if self._on_close is not None:
                self._on_close()

    def _destroyed(self, _dialog: Any) -> None:
        if not self.closed:
            self.closed = True
            if self._on_close is not None:
                self._on_close()

    def _close_requested(self, _dialog: Any) -> bool:
        self.close()
        return True

    def _respond(self, _dialog: Any, response: int) -> None:
        if response == self._gtk.ResponseType.APPLY and self._on_play is not None:
            self.play_selected()
        else:
            self.close()

    def _setup_row(self, _factory: Any, item: Any) -> None:
        label = self._gtk.Label(xalign=0)
        label.set_margin_top(5)
        label.set_margin_bottom(5)
        label.set_margin_start(8)
        label.set_margin_end(8)
        label.add_css_class("result-cell")
        if self._ellipsize is not None:
            label.set_ellipsize(self._ellipsize)
        item.set_child(label)

    def _bind_row(self, _factory: Any, item: Any) -> None:
        label = item.get_child()
        text = item.get_item().get_string()
        label.set_text(text)
        label.set_tooltip_text(text)
        active = text.startswith("▶  ")
        accessible_name = f"Now playing: {text[3:]}" if active else text[5:]
        label.update_property([self._gtk.AccessibleProperty.LABEL], [accessible_name])
        if active:
            label.add_css_class("local-track-active")
        else:
            label.remove_css_class("local-track-active")

    def _activate(self, _view: Any, position: int) -> None:
        self.selection.set_selected(position)
        self.play_selected()

    def _browse(self, _button: Any) -> None:
        if self.closed or self.busy or self._chooser is not None or not self._is_current():
            return
        gtk = self._gtk
        chooser = gtk.FileChooserNative.new(
            "Choose local audio directory",
            self.dialog if self.dialog is not None else self._parent,
            gtk.FileChooserAction.SELECT_FOLDER,
            "Select",
            "Cancel",
        )
        self._chooser = chooser
        initial = Path(self.entry.get_text())
        if self._gio is not None and initial.is_absolute():
            chooser.set_current_folder(self._gio.File.new_for_path(str(initial)))
        chooser.connect("response", self._browse_response)
        chooser.show()

    def _browse_response(self, chooser: Any, response: int) -> None:
        if self._chooser is not chooser:
            return
        self._chooser = None
        try:
            if self.closed or not self._is_current() or response != self._gtk.ResponseType.ACCEPT:
                return
            selected = chooser.get_file()
            path = selected.get_path() if selected else None
            if path is None:
                self.status.set_text("Choose a local directory.")
                return
            self.entry.set_text(path)
            self.scan()
        finally:
            chooser.destroy()

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self._scan_button.set_sensitive(not busy)
        self.entry.set_sensitive(not busy)
        self.browse.set_sensitive(not busy)
        self.view.set_sensitive(not busy)
        if self._on_play is not None:
            enabled = not busy and bool(self._tracks)
            self._play_button.set_sensitive(enabled)

    def scan(self) -> None:
        if self.closed or self.busy:
            return
        if not self._is_current():
            self.close()
            return
        root = Path(self.entry.get_text())
        self._tracks = ()
        self._row_indices = {}
        self._scan_root = None
        self.selection.set_model(self._gtk.StringList.new([]))
        self._set_busy(True)
        self.status.set_text("Scanning…")

        def worker() -> None:
            try:
                result = discover_local_audio(root)
                text = preview_text(result, root)
                status = preview_status(result)
            except (OSError, ValueError) as exc:
                result = LocalScan((), 0, False, 0)
                text, status = "", f"Could not scan directory: {exc}"
            valid_root = (
                root
                if result.tracks or (not result.errors and not status.startswith("Could not"))
                else None
            )
            self._glib.idle_add(
                self._finish, text, status, result.tracks, valid_root, result.errors == 0
            )

        try:
            threading.Thread(target=worker, name="fluxtuner-local-scan", daemon=True).start()
        except RuntimeError as exc:
            self._finish("", f"Could not start scan: {exc}")

    def _finish(
        self,
        text: str,
        status: str,
        tracks: tuple[LocalTrack, ...] = (),
        root: Path | None = None,
        remember: bool = True,
    ) -> bool:
        if self.closed:
            self.busy = False
            return False
        if not self._is_current():
            self.busy = False
            self.close()
            return False
        self.status.set_text(status)
        self._tracks, self._scan_root = tracks, root
        self._row_indices = {track.path: index for index, track in enumerate(tracks)}
        labels = [self._row_label(track, root) for track in tracks] if root is not None else []
        self.selection.set_model(self._gtk.StringList.new(labels))
        if remember and root is not None and self._on_root is not None:
            try:
                self._on_root(root)
            except OSError:
                self.status.set_text(f"{status} · Could not remember directory")
        self._set_busy(False)
        return False

    def _row_label(self, track: LocalTrack, root: Path) -> str:
        relative = track.path.relative_to(root).with_suffix("")
        name = (
            str(relative)
            .encode("utf-8", errors="backslashreplace")
            .decode("utf-8")
            .replace("\r", "\\r")
            .replace("\n", "\\n")
        )
        return ("▶  " if track.path == self._active_path else "     ") + name

    def set_active_track(self, track: LocalTrack | None) -> None:
        path = track.path if track else None
        previous = self._active_path
        if path == previous:
            return
        self._active_path = path
        root = self._scan_root
        if self.closed or root is None:
            return
        model = self.selection.get_model()
        selected = self.selection.get_selected()
        for changed in (previous, path):
            if changed is not None and changed in self._row_indices:
                index = self._row_indices[changed]
                model.splice(index, 1, [self._row_label(self._tracks[index], root)])
        if isinstance(selected, int) and 0 <= selected < len(self._tracks):
            self.selection.set_selected(selected)

    def play_selected(self) -> None:
        if self.closed or self.busy or self._on_play is None:
            return
        if not self._is_current():
            self.close()
            return
        root = self._scan_root
        if root is None or Path(self.entry.get_text()) != root:
            self.status.set_text("Scan the selected directory before playing.")
            return
        index = self.selection.get_selected()
        if not 0 <= index < len(self._tracks):
            self.status.set_text("Choose an MP3 first.")
            return
        if self._on_queue is not None:
            shuffle, repeat = (
                self._get_modes() if self._get_modes else (self._shuffle, self._repeat)
            )
            queue = LocalQueue.start(root, self._tracks, index, shuffle=shuffle, repeat=repeat)
            error = self._on_queue(queue)
        else:
            error = self._on_play(self._tracks[index], root)
        status = "Playing collection" if self._on_queue is not None else "Playing selected track"
        self.status.set_text(error if error is not None else status)
