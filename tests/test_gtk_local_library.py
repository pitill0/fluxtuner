from pathlib import Path
from unittest.mock import Mock

from fluxtuner.core.local_audio import LocalScan, LocalTrack
from fluxtuner.gui.gtk_local_library import LocalLibraryDialog, preview_status, preview_text


def test_preview_preserves_relative_paths_and_reports_limits(tmp_path: Path) -> None:
    track = LocalTrack(tmp_path / "album" / "song\nname.mp3", "song\nname")
    scan = LocalScan((track,), 3, True, 1)
    assert preview_text(scan, tmp_path) == "album/song\\nname.mp3"
    assert "Scan limit reached" in preview_status(scan)
    assert "1 filesystem errors" in preview_status(scan)


def test_closed_dialog_discards_late_scan_results(tmp_path: Path) -> None:
    gtk, glib = Mock(), Mock()
    dialog = LocalLibraryDialog(Mock(), root=tmp_path, is_current=lambda: True, gtk=gtk, glib=glib)
    dialog.close()
    assert dialog.closed
    assert dialog._finish("late", "late") is False
    dialog.selection.set_model.assert_not_called()
    dialog.scan()
    glib.idle_add.assert_not_called()


def test_invalidated_profile_discards_scan_results(tmp_path: Path) -> None:
    gtk, glib = Mock(), Mock()
    dialog = LocalLibraryDialog(Mock(), root=tmp_path, is_current=lambda: False, gtk=gtk, glib=glib)
    assert dialog._finish("late", "late") is False
    assert dialog.closed
    dialog.selection.set_model.assert_not_called()


def test_scan_result_updates_only_preview_widgets(tmp_path: Path) -> None:
    gtk, glib = Mock(), Mock()
    dialog = LocalLibraryDialog(Mock(), root=tmp_path, is_current=lambda: True, gtk=gtk, glib=glib)
    assert dialog._finish("track.mp3", "1 MP3 candidate") is False
    dialog.selection.set_model.assert_called_once()
    dialog.entry.set_sensitive.assert_called_once_with(True)


def test_play_uses_original_path_and_scan_root(tmp_path: Path) -> None:
    gtk, glib = Mock(), Mock()
    callback = Mock(return_value=None)
    dialog = LocalLibraryDialog(
        Mock(), root=tmp_path, is_current=lambda: True, gtk=gtk, glib=glib, on_play=callback
    )
    tracks = (LocalTrack(tmp_path / "song\nname.mp3", "song\nname"),)
    dialog.entry.get_text.return_value = str(tmp_path)
    dialog.selection.get_selected.return_value = 0
    dialog._finish("escaped display", "1 track", tracks, tmp_path)
    dialog.play_selected()
    callback.assert_called_once_with(tracks[0], tmp_path)
    assert not dialog.closed


def test_play_rejects_stale_root_and_invalid_selection(tmp_path: Path) -> None:
    gtk, glib = Mock(), Mock()
    callback = Mock(return_value=None)
    dialog = LocalLibraryDialog(
        Mock(), root=tmp_path, is_current=lambda: True, gtk=gtk, glib=glib, on_play=callback
    )
    tracks = (LocalTrack(tmp_path / "song.mp3", "song"),)
    dialog._finish("song.mp3", "1 track", tracks, tmp_path)
    dialog.entry.get_text.return_value = str(tmp_path / "other")
    dialog.selection.get_selected.return_value = 0
    dialog.play_selected()
    dialog.entry.get_text.return_value = str(tmp_path)
    dialog.selection.get_selected.return_value = 4294967295
    dialog.play_selected()
    callback.assert_not_called()
    assert not dialog.closed


def test_play_error_leaves_dialog_open(tmp_path: Path) -> None:
    gtk, glib = Mock(), Mock()
    callback = Mock(return_value="Playback failed")
    dialog = LocalLibraryDialog(
        Mock(), root=tmp_path, is_current=lambda: True, gtk=gtk, glib=glib, on_play=callback
    )
    tracks = (LocalTrack(tmp_path / "song.mp3", "song"),)
    dialog._finish("song.mp3", "1 track", tracks, tmp_path)
    dialog.entry.get_text.return_value = str(tmp_path)
    dialog.selection.get_selected.return_value = 0
    dialog.play_selected()
    dialog.status.set_text.assert_called_with("Playback failed")
    assert not dialog.closed


def test_activation_plays_without_closing(tmp_path: Path) -> None:
    gtk, glib = Mock(), Mock()
    callback = Mock(return_value=None)
    remember = Mock()
    dialog = LocalLibraryDialog(
        Mock(),
        root=tmp_path,
        is_current=lambda: True,
        gtk=gtk,
        glib=glib,
        on_play=callback,
        on_root=remember,
    )
    track = LocalTrack(tmp_path / "song.mp3", "song")
    dialog.entry.get_text.return_value = str(tmp_path)
    dialog.selection.get_selected.return_value = 0
    dialog._finish("song.mp3", "1 track", (track,), tmp_path)
    dialog._activate(dialog.view, 0)
    remember.assert_called_once_with(tmp_path)
    dialog.selection.set_selected.assert_called_once_with(0)
    callback.assert_called_once_with(track, tmp_path)
    assert not dialog.closed


def test_chooser_accepts_local_folder(tmp_path: Path) -> None:
    gtk, glib = Mock(), Mock()
    dialog = LocalLibraryDialog(Mock(), root=tmp_path, is_current=lambda: True, gtk=gtk, glib=glib)
    chooser = Mock()
    dialog._chooser = chooser
    chooser.get_file.return_value.get_path.return_value = str(tmp_path)
    dialog.scan = Mock()
    dialog._browse_response(chooser, gtk.ResponseType.ACCEPT)
    dialog.entry.set_text.assert_called_with(str(tmp_path))
    dialog.scan.assert_called_once_with()
    chooser.destroy.assert_called_once_with()


def test_activation_starts_collection_queue(tmp_path):
    gtk, glib = Mock(), Mock()
    callback = Mock(return_value=None)
    fallback = Mock(return_value=None)
    dialog = LocalLibraryDialog(
        Mock(),
        root=tmp_path,
        is_current=lambda: True,
        gtk=gtk,
        glib=glib,
        on_play=fallback,
        on_queue=callback,
        shuffle=True,
        repeat="all",
    )
    tracks = tuple(LocalTrack(tmp_path / f"{i}.mp3", str(i)) for i in range(3))
    dialog.entry.get_text.return_value = str(tmp_path)
    dialog.selection.get_selected.return_value = 1
    dialog._finish("0\n1\n2", "3 tracks", tracks, tmp_path)
    dialog._activate(dialog.view, 1)
    queue = callback.call_args.args[0]
    assert queue.current == tracks[1]
    assert queue.tracks == tracks
    assert queue.shuffle and queue.repeat == "all"
    fallback.assert_not_called()
    assert not dialog.closed


def test_library_uses_current_shared_modes_and_distinct_active_marker(tmp_path):
    gtk, glib = Mock(), Mock()
    callback = Mock(return_value=None)
    modes = Mock(return_value=(True, "one"))
    dialog = LocalLibraryDialog(
        Mock(),
        root=tmp_path,
        is_current=lambda: True,
        gtk=gtk,
        glib=glib,
        on_play=Mock(),
        on_queue=callback,
        get_modes=modes,
    )
    tracks = tuple(LocalTrack(tmp_path / f"song{i}.mp3", f"song{i}") for i in range(3))
    dialog.entry.get_text.return_value = str(tmp_path)
    dialog.selection.get_selected.return_value = 1
    dialog.set_active_track(tracks[0])
    dialog._finish("", "3 tracks", tracks, tmp_path)
    gtk.StringList.new.assert_called_with(["▶  song0", "     song1", "     song2"])
    dialog.play_selected()
    queue = callback.call_args.args[0]
    assert queue.current == tracks[1]
    assert queue.shuffle and queue.repeat == "one"
    dialog.set_active_track(tracks[2])
    model = dialog.selection.get_model.return_value
    assert model.splice.call_args_list[0].args == (0, 1, ["     song0"])
    assert model.splice.call_args_list[1].args == (2, 1, ["▶  song2"])
    dialog.selection.set_selected.assert_called_with(1)
    dialog.set_active_track(None)
    model.splice.assert_called_with(2, 1, ["     song2"])


def test_library_close_notifies_once(tmp_path):
    callback = Mock()
    dialog = LocalLibraryDialog(
        Mock(), root=tmp_path, is_current=lambda: True, gtk=Mock(), glib=Mock(), on_close=callback
    )
    dialog.close()
    dialog._destroyed(dialog.dialog)
    dialog.close()
    callback.assert_called_once_with()


def test_active_row_has_explicit_accessible_name(tmp_path):
    gtk, glib = Mock(), Mock()
    dialog = LocalLibraryDialog(Mock(), root=tmp_path, is_current=lambda: True, gtk=gtk, glib=glib)
    item = Mock()
    label = item.get_child.return_value
    item.get_item.return_value.get_string.return_value = "▶  ▶ song"
    dialog._bind_row(Mock(), item)
    label.update_property.assert_called_with(
        [gtk.AccessibleProperty.LABEL], ["Now playing: ▶ song"]
    )
    item.get_item.return_value.get_string.return_value = "     ▶ song"
    dialog._bind_row(Mock(), item)
    label.update_property.assert_called_with([gtk.AccessibleProperty.LABEL], ["▶ song"])


def test_embedded_local_library_does_not_create_or_destroy_window(tmp_path):
    gtk, glib, host, parent = Mock(), Mock(), Mock(), Mock()
    play = Mock()
    panel = LocalLibraryDialog(
        parent,
        root=tmp_path,
        is_current=lambda: True,
        gtk=gtk,
        glib=glib,
        on_play=play,
        embedded_host=host,
    )
    assert panel.dialog is None
    host.append.assert_called_once_with(panel.content)
    gtk.Dialog.assert_not_called()
    panel.present()
    panel.close()
    assert panel.closed
    host.remove.assert_called_once_with(panel.content)
    gtk.Dialog.assert_not_called()
    play.assert_not_called()
