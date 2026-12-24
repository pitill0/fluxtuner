"""Textual local library browser; playback remains owned by the application."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from threading import Lock

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Input, Label, Static

from fluxtuner.core.local_audio import LocalScan, LocalTrack, discover_local_audio
from fluxtuner.core.local_queue import LocalQueue


def literal_path(value: str) -> str:
    """Display even control characters and undecodable names without terminal injection."""
    return "".join(char if char.isprintable() else ascii(char)[1:-1] for char in value)


class LocalLibraryScanner:
    """One physical scan per application, including when the library is hidden."""

    def __init__(self) -> None:
        self._lock = Lock()

    def scan(self, root: Path) -> LocalScan:
        if not self._lock.acquire(blocking=False):
            raise ValueError("Previous local scan is still finishing. Refresh again shortly.")
        try:
            if not root.is_absolute() or ".." in root.parts or root.is_symlink():
                raise ValueError("An absolute, non-symlink local directory is required.")
            if not root.is_dir():
                raise ValueError("Local directory does not exist or is unavailable.")
            return discover_local_audio(root)
        finally:
            self._lock.release()


class LocalLibraryPanel(Vertical):
    """Persistent library view; only the application owns player commands."""

    DEFAULT_CSS = """
    LocalLibraryPanel { width: 1fr; height: 1fr; display: none; }
    LocalLibraryPanel #local-directory { height: 3; }
    LocalLibraryPanel #local-actions { height: 3; }
    LocalLibraryPanel #local-actions Button { width: 1fr; min-width: 8; }
    LocalLibraryPanel #local-tracks { height: 1fr; width: 1fr; }
    LocalLibraryPanel #local-status { height: auto; min-height: 1; }
    """

    def __init__(
        self,
        *,
        scanner: LocalLibraryScanner,
        play: Callable[[LocalQueue], bool],
        back: Callable[[], None],
    ) -> None:
        super().__init__(id="local-library")
        self._scanner = scanner
        self._play = play
        self._back = back
        self._profile_id: int | None = None
        self._is_current: Callable[[], bool] = lambda: False
        self._remember: Callable[[Path], None] = lambda _: None
        self._generation = 0
        self._library_closed = True
        self._scan_busy = False
        self._requested = ""
        self.tracks: tuple[LocalTrack, ...] = ()
        self.scan_root: Path | None = None
        self.selected_track: LocalTrack | None = None
        self._active_path: Path | None = None
        self._row_by_path: dict[Path, str] = {}
        self._restore_cursor: Path | None = None
        self._result_generation = -1

    def compose(self) -> ComposeResult:
        yield Label("Local audio library (MP3)")
        yield Input(placeholder="Absolute directory", id="local-directory")
        with Horizontal(id="local-actions"):
            yield Button("Refresh", id="local-refresh")
            yield Button("Radio search", id="local-back")
        yield DataTable(id="local-tracks", cursor_type="row", zebra_stripes=True)
        yield Static("", id="local-status", markup=False)

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_column("", key="active", width=2)
        table.add_columns("Track", "Folder")

    def open_library(
        self,
        root: Path,
        profile_id: int,
        is_current: Callable[[], bool],
        remember: Callable[[Path], None],
    ) -> None:
        self._library_closed = False
        self.display = True
        self._is_current = is_current
        self._remember = remember
        if self._profile_id != profile_id or self._requested != str(root):
            self._generation += 1
            self._profile_id = profile_id
            self._requested = str(root)
            self._restore_cursor = None
            self._clear_tracks()
            self.query_one(Input).value = self._requested
        if self.scan_root is None:
            if self._scan_busy:
                self._status("Previous scan is finishing. Refresh again shortly.")
            else:
                self.refresh_library()
        self.query_one(DataTable).focus()

    def leave_library(self) -> None:
        self._library_closed = True
        self._generation += 1
        self.display = False

    def on_unmount(self) -> None:
        self._library_closed = True
        self._generation += 1

    @on(Button.Pressed, "#local-back")
    def close_button(self) -> None:
        self._back()

    def mark_active(self, path: Path | None) -> None:
        old = self._active_path
        self._active_path = path
        if old == path:
            return
        table = self.query_one(DataTable)
        for candidate in (old, path):
            if candidate is not None and candidate in self._row_by_path:
                table.update_cell(
                    self._row_by_path[candidate], "active", "▶" if candidate == path else ""
                )

    def activate_cursor(self) -> None:
        table = self.query_one(DataTable)
        self._select_index(table.cursor_row)

    def _status(self, message: str) -> None:
        self.query_one("#local-status", Static).update(literal_path(message))

    def _clear_tracks(self) -> None:
        self.tracks = ()
        self.scan_root = None
        self.selected_track = None
        self._row_by_path.clear()
        self._result_generation = -1
        self.query_one(DataTable).clear()

    @on(Input.Changed, "#local-directory")
    def directory_changed(self, event: Input.Changed) -> None:
        if (
            event.value == self._requested
            or self._library_closed
            or event.value != self.query_one(Input).value
        ):
            return
        self._generation += 1
        self._restore_cursor = None
        self._clear_tracks()
        self._status("Directory changed. Refresh to scan.")

    @on(Input.Submitted, "#local-directory")
    def directory_submitted(self) -> None:
        self.refresh_library()

    @on(Button.Pressed, "#local-refresh")
    def refresh_library(self) -> None:
        if self._library_closed or self._scan_busy:
            return
        raw = self.query_one(Input).value
        row = self.query_one(DataTable).cursor_row
        self._restore_cursor = (
            self.tracks[row].path
            if raw == self._requested and 0 <= row < len(self.tracks)
            else None
        )
        self._requested = raw
        self._generation += 1
        self._clear_tracks()
        self._scan_busy = True
        self.query_one("#local-refresh", Button).disabled = True
        self._status("Scanning…")
        self._scan(self._requested, self._generation)

    @work(group="local-library-scan")
    async def _scan(self, raw: str, generation: int) -> None:
        try:
            if not self._is_current():
                raise ValueError("Profile changed. Reopen the library.")
            root = Path(raw).expanduser()
            result = await asyncio.to_thread(self._scanner.scan, root)
            if (
                self._library_closed
                or generation != self._generation
                or self.query_one(Input).value != raw
            ):
                return
            if not self._is_current():
                raise ValueError("Profile changed. Reopen the library.")
            self._show_result(root, result)
        except Exception as exc:  # noqa: BLE001 - contain filesystem/profile/config failures.
            if not self._library_closed and generation == self._generation:
                self._status(f"Could not scan directory: {exc}")
        finally:
            self._scan_busy = False
            if self.is_mounted:
                self.query_one("#local-refresh", Button).disabled = False

    def _show_result(self, root: Path, result: LocalScan) -> None:
        table = self.query_one(DataTable)
        self.tracks, self.scan_root = result.tracks, root
        self._result_generation = self._generation
        for index, track in enumerate(result.tracks):
            folder = track.path.parent.relative_to(root)
            key = f"{self._result_generation}:{index}"
            self._row_by_path[track.path] = key
            table.add_row(
                "▶" if track.path == self._active_path else "",
                Text(literal_path(track.title)),
                Text(literal_path(str(folder))),
                key=key,
            )
            if track.path == self._restore_cursor:
                table.move_cursor(row=index)
        self._restore_cursor = None
        status = f"{len(result.tracks)} MP3 candidates · {result.visited} entries inspected"
        if result.truncated:
            status += " · Scan limit reached; results incomplete"
        if result.errors:
            status += f" · {result.errors} filesystem errors"
        else:
            try:
                self._remember(root)
            except OSError:
                status += " · Could not remember directory"
        self._status(status)

    @on(DataTable.RowSelected, "#local-tracks")
    def select_track(self, event: DataTable.RowSelected) -> None:
        key = event.row_key.value
        if key is None:
            return
        generation, _, index = key.partition(":")
        if generation == str(self._result_generation) and index.isdecimal():
            self._select_index(int(index))

    def _select_index(self, index: int) -> None:
        if (
            self._library_closed
            or self._scan_busy
            or not self._is_current()
            or self.scan_root is None
            or self.query_one(Input).value != self._requested
        ):
            return
        if 0 <= index < len(self.tracks):
            queue = LocalQueue.start(self.scan_root, self.tracks, index)
            if self._play(queue):
                self.selected_track = queue.current
