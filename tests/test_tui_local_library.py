"""Local library browser contracts, including real Textual pilot."""

from __future__ import annotations

import asyncio
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace

import pytest
from textual.app import App
from textual.widgets import DataTable, Input, Static

from fluxtuner import tui, tui_local_library
from fluxtuner.tui_local_library import LocalLibraryPanel, LocalLibraryScanner, literal_path


def test_local_library_shortcut():
    assert any(
        b.key == "ctrl+l" and b.action == "open_local_library" for b in tui.FluxTunerTUI.BINDINGS
    )
    assert "Ctrl+L" in tui.SHORTCUT_HELP_TEXT


def test_literal_path():
    assert literal_path("[bold]x\n\x1b\u202e") == r"[bold]x\n\x1b\u202e"


def test_scanner_contract(tmp_path):
    (tmp_path / "good.mp3").write_bytes(b"audio")
    (tmp_path / "empty.mp3").touch()
    (tmp_path / "bad.txt").write_text("no")
    scanner = LocalLibraryScanner()
    assert [t.title for t in scanner.scan(tmp_path).tracks] == ["good"]
    with pytest.raises(ValueError):
        scanner.scan(Path("relative"))
    with pytest.raises(ValueError):
        scanner.scan(tmp_path / "missing")
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        scanner.scan(alias)


def test_scanner_single_physical_scan(tmp_path, monkeypatch):
    started, release = Event(), Event()
    original = tui_local_library.discover_local_audio

    def blocked(root):
        started.set()
        assert release.wait(5)
        return original(root)

    monkeypatch.setattr(tui_local_library, "discover_local_audio", blocked)
    scanner = LocalLibraryScanner()
    thread = Thread(target=scanner.scan, args=(tmp_path,))
    thread.start()
    try:
        assert started.wait(5)
        with pytest.raises(ValueError, match="still finishing"):
            scanner.scan(tmp_path)
    finally:
        release.set()
        thread.join(5)
    assert not thread.is_alive()
    assert scanner.scan(tmp_path).tracks == ()


def browser(root, remember, current=lambda: True, selected=None):
    def play(queue):
        if selected is not None:
            selected.append(queue)
        panel.mark_active(queue.current.path)
        return True

    panel = LocalLibraryPanel(
        scanner=LocalLibraryScanner(), play=play, back=lambda: panel.leave_library()
    )

    class BrowserApp(App):
        def compose(self):
            yield panel
            yield Static("Other view")

        def on_mount(self):
            panel.open_library(root, 1, current, remember)

    return BrowserApp(), panel


def test_browser_scan_select_edit_and_close(tmp_path):
    (tmp_path / "[bold]track.mp3").write_bytes(b"audio")
    remembered = []

    async def scenario():
        app, screen = browser(tmp_path, remembered.append)
        async with app.run_test(size=(100, 40)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert remembered == [tmp_path]
            table = screen.query_one(DataTable)
            assert table.row_count == 1
            screen.query_one(Input).value = str(tmp_path / "missing")
            await pilot.pause()
            assert table.row_count == 0
            assert screen.selected_track is None
            screen.refresh_library()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert remembered == [tmp_path]
            screen.close_button()
            await pilot.pause()
            assert not screen.display

    asyncio.run(scenario())


def test_browser_selection_returns_queue_and_stays_open(tmp_path):
    for name in ("a.mp3", "b.mp3"):
        (tmp_path / name).write_bytes(b"audio")
    selected = []

    async def scenario():
        app, screen = browser(tmp_path, lambda _: None, selected=selected)
        async with app.run_test(size=(100, 40)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            table = screen.query_one(DataTable)
            table.focus()
            await pilot.press("down", "enter")
            await pilot.pause()
            assert screen.display and table.has_focus
            assert len(selected) == 1
            queue = selected[0]
            assert queue.root == tmp_path
            assert queue.tracks == screen.tracks
            assert queue.current == screen.selected_track == queue.tracks[1]
            assert queue.shuffle is False and queue.repeat == "off"
            assert table.get_cell(screen._row_by_path[queue.current.path], "active") == "▶"
            assert table.get_cell(screen._row_by_path[queue.tracks[0].path], "active") == ""
            table.move_cursor(row=0)
            await pilot.pause()
            assert table.get_cell(screen._row_by_path[queue.current.path], "active") == "▶"
            assert len(selected) == 1
            old_key = screen._row_by_path[queue.current.path]
            (tmp_path / "c.mp3").write_bytes(b"audio")
            screen.refresh_library()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert table.row_count == 3 and table.cursor_row == 0
            assert table.get_cell(screen._row_by_path[queue.current.path], "active") == "▶"
            assert len(queue.tracks) == 2 and len(selected) == 1
            screen.select_track(SimpleNamespace(row_key=SimpleNamespace(value=old_key)))
            assert len(selected) == 1
            screen.mark_active(None)
            assert table.get_cell(screen._row_by_path[queue.current.path], "active") == ""

    asyncio.run(scenario())


def test_browser_stale_scan_does_not_persist(tmp_path, monkeypatch):
    started, release = Event(), Event()
    original = tui_local_library.discover_local_audio
    remembered = []

    def blocked(root):
        started.set()
        assert release.wait(5)
        return original(root)

    monkeypatch.setattr(tui_local_library, "discover_local_audio", blocked)

    async def scenario():
        app, screen = browser(tmp_path, remembered.append)
        async with app.run_test(size=(80, 24)) as pilot:
            try:
                assert await asyncio.to_thread(started.wait, 3)
                screen.query_one(Input).value = str(tmp_path / "other")
                await pilot.pause()
            finally:
                release.set()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert not remembered
            assert screen.scan_root is None
            assert screen.query_one(DataTable).row_count == 0

    asyncio.run(scenario())


def test_hidden_scan_cannot_persist_or_publish_results(tmp_path, monkeypatch):
    started, release = Event(), Event()
    original = tui_local_library.discover_local_audio
    remembered = []
    (tmp_path / "a.mp3").write_bytes(b"audio")

    def blocked(root):
        started.set()
        assert release.wait(5)
        return original(root)

    monkeypatch.setattr(tui_local_library, "discover_local_audio", blocked)

    async def scenario():
        app, panel = browser(tmp_path, remembered.append)
        async with app.run_test(size=(80, 24)) as pilot:
            try:
                assert await asyncio.to_thread(started.wait, 3)
                panel.leave_library()
                await pilot.pause()
            finally:
                release.set()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert not remembered and not panel.display
            assert panel.scan_root is None
            assert not panel._scan_busy
            panel.open_library(tmp_path, 1, lambda: True, remembered.append)
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert remembered == [tmp_path]
            assert panel.query_one(DataTable).row_count == 1

    asyncio.run(scenario())
