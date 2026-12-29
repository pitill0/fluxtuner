# SPDX-License-Identifier: MIT
"""Podcast-only projection inside the existing TUI player dock."""

from __future__ import annotations

from typing import Any

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Static

from fluxtuner.core.podcast_playback import PodcastSession
from fluxtuner.core.podcast_status import clock_text


class PodcastTransportPanel(Vertical):
    DEFAULT_CSS = """
    PodcastTransportPanel { height: auto; width: 100%; display: none; }
    PodcastTransportPanel Horizontal { height: 1; }
    PodcastTransportPanel Static { height: 1; }
    """

    def __init__(self) -> None:
        super().__init__(id="podcast-transport")

    def compose(self) -> ComposeResult:
        yield Static("--:-- / --:--", id="podcast-timing", markup=False)
        with Horizontal():
            yield Button("-10s", id="podcast-backward")
            yield Button("Pause", id="podcast-pause")
            yield Button("+10s", id="podcast-forward")
            yield Button("Restart", id="podcast-restart")

    def project(self, session: PodcastSession | None, state: dict[str, Any]) -> None:
        self.display = session is not None
        if session is None:
            return
        position, duration = session.last_sample, session.duration
        seekable = bool(state.get("seekable")) and position is not None and duration is not None
        count = int(24 * min(position / duration, 1.0)) if position is not None and duration else 0
        bar = "━" * count + "─" * (24 - count)
        self.query_one("#podcast-timing", Static).update(
            f"{clock_text(position)} / {clock_text(duration)}  {bar}"
        )
        self.query_one("#podcast-pause", Button).label = (
            "Resume" if state.get("paused") else "Pause"
        )
        for name in ("backward", "forward", "restart"):
            self.query_one(f"#podcast-{name}", Button).disabled = not seekable
