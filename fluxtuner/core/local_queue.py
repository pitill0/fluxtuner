"""In-memory local playback order, independent of UI and backend."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from random import SystemRandom
from typing import Literal

from fluxtuner.core.local_audio import LocalTrack

RepeatMode = Literal["off", "all", "one"]


@dataclass(frozen=True)
class LocalQueue:
    root: Path
    tracks: tuple[LocalTrack, ...]
    order: tuple[int, ...]
    cursor: int
    shuffle: bool = False
    repeat: RepeatMode = "off"
    # Actual playback/navigation in this cycle, not the initial linear prefix.
    visited: frozenset[int] = frozenset()

    @classmethod
    def start(
        cls,
        root: Path,
        tracks: tuple[LocalTrack, ...],
        index: int,
        *,
        shuffle: bool = False,
        repeat: RepeatMode = "off",
    ) -> LocalQueue:
        if not 0 <= index < len(tracks):
            raise ValueError("Invalid local track selection.")
        if shuffle:
            remaining = [i for i in range(len(tracks)) if i != index]
            SystemRandom().shuffle(remaining)
            return cls(root, tracks, (index, *remaining), 0, shuffle, repeat, frozenset({index}))
        return cls(
            root, tracks, tuple(range(len(tracks))), index, shuffle, repeat, frozenset({index})
        )

    @property
    def current(self) -> LocalTrack:
        return self.tracks[self.order[self.cursor]]

    def next(self, *, automatic: bool = False) -> LocalQueue | None:
        if automatic and self.repeat == "one":
            return self
        if self.cursor + 1 < len(self.order):
            cursor = self.cursor + 1
            return replace(self, cursor=cursor, visited=self.visited | {self.order[cursor]})
        if self.repeat == "all":
            return replace(self, cursor=0, visited=frozenset({self.order[0]}))
        return None

    def previous(self) -> LocalQueue:
        cursor = max(0, self.cursor - 1)
        return replace(self, cursor=cursor, visited=self.visited | {self.order[cursor]})

    def with_modes(self, shuffle: bool, repeat: RepeatMode) -> LocalQueue:
        if shuffle == self.shuffle:
            return replace(self, repeat=repeat)
        current = self.order[self.cursor]
        visited = self.visited | {current}
        # Keep visited entries behind the current track. A linear start in the
        # middle of a collection does not imply that earlier tracks were played.
        prefix = tuple(i for i in self.order if i in visited and i != current)
        remaining = [i for i in self.order if i not in visited]
        if shuffle:
            SystemRandom().shuffle(remaining)
        else:
            remaining.sort()
        return replace(
            self,
            order=(*prefix, current, *remaining),
            cursor=len(prefix),
            shuffle=shuffle,
            repeat=repeat,
            visited=visited,
        )
