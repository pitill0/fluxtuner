"""Bounded, read-only discovery of native local audio candidates."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LocalTrack:
    path: Path
    title: str


@dataclass(frozen=True)
class LocalScan:
    tracks: tuple[LocalTrack, ...]
    visited: int
    truncated: bool
    errors: int


def discover_local_audio(root: Path, *, max_entries: int = 10000, max_depth: int = 16) -> LocalScan:
    """Scan a trusted explicit root; call off the UI thread.

    MP3 candidates only, not a proof of decoding or capture finalization.
    No symlink traversal, metadata reads, writes or network requests.
    The bounded subset follows filesystem enumeration order; results are sorted.
    Not a sandbox against hostile concurrent filesystem changes.
    """
    if max_entries < 1 or not 0 <= max_depth <= 32:
        raise ValueError("Invalid local scan limits.")
    if not root.is_absolute() or root.is_symlink() or ".." in root.parts:
        raise ValueError("An absolute, non-symlink local root is required.")
    tracks: list[LocalTrack] = []
    visited = 0
    truncated = False
    errors = 0

    def visit(directory: Path, depth: int) -> None:
        nonlocal visited, truncated, errors
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if visited >= max_entries:
                        truncated = True
                        return
                    visited += 1
                    if entry.name.startswith("."):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if depth < max_depth:
                                visit(Path(entry.path), depth + 1)
                            else:
                                truncated = True
                        elif entry.name.lower().endswith(".mp3") and entry.is_file(
                            follow_symlinks=False
                        ):
                            path = Path(entry.path)
                            if entry.stat(follow_symlinks=False).st_size > 0:
                                tracks.append(LocalTrack(path, path.stem))
                    except OSError:
                        errors += 1
        except OSError:
            errors += 1

    visit(root, 0)
    tracks.sort(key=lambda track: (str(track.path).casefold(), str(track.path)))
    return LocalScan(tuple(tracks), visited, truncated, errors)
