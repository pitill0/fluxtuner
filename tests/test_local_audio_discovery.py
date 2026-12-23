from pathlib import Path

import pytest

from fluxtuner.core.local_audio import discover_local_audio
from fluxtuner.players.local_audio import resolve_local_mp3


def test_discover_candidates_without_modifying_files(tmp_path: Path) -> None:
    album = tmp_path / "album"
    album.mkdir()
    song = album / "Artist - Song.MP3"
    song.write_bytes(b"sample")
    (tmp_path / "empty.mp3").touch()
    (tmp_path / "other.m4a").write_bytes(b"sample")
    (tmp_path / "unfinished.mp3.part").write_bytes(b"sample")
    before = song.stat()
    result = discover_local_audio(tmp_path)
    assert [(track.path, track.title) for track in result.tracks] == [(song, "Artist - Song")]
    assert resolve_local_mp3(song, root=tmp_path) == song.resolve()
    assert not result.truncated and result.errors == 0
    assert song.stat().st_mtime_ns == before.st_mtime_ns
    assert song.read_bytes() == b"sample"


def test_hidden_and_symlink_entries_are_excluded(tmp_path: Path) -> None:
    hidden = tmp_path / ".recovery"
    hidden.mkdir()
    song = hidden / "song.mp3"
    song.write_bytes(b"sample")
    (tmp_path / "link.mp3").symlink_to(song)
    (tmp_path / "linked-dir").symlink_to(hidden, target_is_directory=True)
    (tmp_path / ".hidden.mp3").write_bytes(b"sample")
    assert not discover_local_audio(tmp_path).tracks


def test_scan_budget_and_depth(tmp_path: Path) -> None:
    album = tmp_path / "album"
    album.mkdir()
    (album / "song.mp3").write_bytes(b"sample")
    (tmp_path / "song.mp3").write_bytes(b"sample")
    bounded = discover_local_audio(tmp_path, max_entries=1)
    assert bounded.visited == 1 and bounded.truncated
    shallow = discover_local_audio(tmp_path, max_depth=0)
    assert shallow.truncated
    assert [track.path for track in shallow.tracks] == [tmp_path / "song.mp3"]


def test_missing_root_is_reported(tmp_path: Path) -> None:
    result = discover_local_audio(tmp_path / "missing")
    assert result.errors == 1 and not result.tracks


def test_invalid_roots_and_limits(tmp_path: Path) -> None:
    link = tmp_path / "link"
    link.symlink_to(tmp_path, target_is_directory=True)
    for root in (Path("relative"), link, tmp_path / ".."):
        with pytest.raises(ValueError):
            discover_local_audio(root)
    with pytest.raises(ValueError):
        discover_local_audio(tmp_path, max_entries=0)
