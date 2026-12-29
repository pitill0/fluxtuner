"""Local transport projection for Textual; player commands belong to the app."""

from __future__ import annotations

import math
from typing import Any

from textual import events
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Static

from fluxtuner.core.local_queue import LocalQueue
from fluxtuner.players.capabilities import PlayerCapabilities
from fluxtuner.tui_podcast_transport import PodcastTransportPanel


def local_number(value: object, *, position: bool = False) -> float | None:
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and (value >= 0 or (position and value > -1))
    ):
        # mpv 0.37 may report negative decoder preroll after paused seek to zero.
        return max(0.0, float(value))
    return None


def local_timing(state: dict[str, Any]) -> tuple[float | None, float | None]:
    duration = local_number(state.get("duration"))
    position = local_number(state.get("position"), position=True)
    if not duration or position is None:
        return None, None
    return min(position, duration), duration


def clock_time(seconds: float | None) -> str:
    if seconds is None:
        return "--:--"
    minutes, remainder = divmod(int(seconds), 60)
    return f"{minutes}:{remainder:02d}"


# Minimum widths include the longest label for each state. Runtime themes may
# set generic Button dimensions; the dock owns geometry, not theme colors.
_BUTTON_WIDTHS = {
    "play": 8,
    "dock-volume-down": 7,
    "dock-volume-up": 7,
    "dock-mute": 7,
    "local-prev": 6,
    "local-pause": 8,
    "local-next": 6,
    "local-backward": 6,
    "local-restart": 9,
    "local-forward": 6,
    "local-shuffle": 13,
    "local-repeat": 12,
    "podcast-backward": 6,
    "podcast-pause": 8,
    "podcast-forward": 6,
    "podcast-restart": 9,
}


class PlayerDock(Vertical):
    """One persistent, source-independent player region below the results."""

    DEFAULT_CSS = """
    PlayerDock { width: 100%; height: auto; border-top: solid $accent; }
    PlayerDock #dock-main { height: auto; width: 100%; }
    PlayerDock #dock-info { width: 1fr; height: 3; }
    PlayerDock #now-playing { width: 1fr; height: 3; }
    PlayerDock #player-state { width: 30; height: 3; }
    PlayerDock #dock-common { width: 32; height: 1; }
    PlayerDock.compact #dock-main { layout: vertical; }
    PlayerDock.compact #dock-info { width: 100%; }
    PlayerDock.compact #dock-common { width: 100%; }
    PlayerDock Button:focus { text-style: bold reverse; }
    """

    def __init__(self, capabilities: PlayerCapabilities) -> None:
        super().__init__(id="player-dock")
        self._capabilities = capabilities

    def compose(self) -> ComposeResult:
        with Horizontal(id="dock-main"):
            with Horizontal(id="dock-info"):
                yield Static("[b]Now Playing[/b]\nNothing playing yet.", id="now-playing")
                yield Static("Backend: auto\nState: stopped", id="player-state")
            with Horizontal(id="dock-common"):
                yield Button("Play", id="play", classes="success-button")
                yield Button(
                    "Vol -", id="dock-volume-down", disabled=not self._capabilities.supports_volume
                )
                yield Button(
                    "Vol +", id="dock-volume-up", disabled=not self._capabilities.supports_volume
                )
                yield Button("Mute", id="dock-mute", disabled=not self._capabilities.supports_mute)
        yield LocalTransportPanel()
        yield PodcastTransportPanel()

    def on_mount(self) -> None:
        self.ensure_layout()

    def on_resize(self, event: events.Resize) -> None:
        self.set_class(event.size.width < 96, "compact")

    def ensure_layout(self) -> None:
        """Restore compact geometry after application or preview of a theme."""
        now = self.query_one("#now-playing", Static)
        now.styles.height = 3
        now.styles.min_height = 3
        now.styles.width = "1fr"
        now.styles.min_width = 0
        now.styles.max_width = None
        now.styles.border = ("none", "transparent")
        now.styles.margin = 0
        now.styles.padding = (0, 1)
        now.styles.content_align = ("left", "top")
        now.styles.text_align = "left"
        now.styles.overflow_x = "hidden"
        now.styles.overflow_y = "hidden"
        now.styles.text_overflow = "ellipsis"
        now.styles.text_wrap = "nowrap"
        for button in self.query(Button):
            button.styles.width = "1fr"
            button.styles.min_width = _BUTTON_WIDTHS[button.id or ""]
            button.styles.max_width = None
            button.styles.height = 1
            button.styles.min_height = 1
            button.styles.margin = 0
            button.styles.padding = 0
            button.styles.border = ("none", "transparent")
            button.styles.content_align = ("center", "middle")


class LocalTransportPanel(Vertical):
    """Compact dock extension, visible only for a committed local session."""

    DEFAULT_CSS = """
    LocalTransportPanel { height: auto; width: 100%; display: none; }
    LocalTransportPanel #local-timing { height: 1; width: 100%; }
    LocalTransportPanel #local-buttons { height: auto; width: 100%; }
    LocalTransportPanel #local-navigation { height: 1; width: 2fr; }
    LocalTransportPanel #local-modes { height: 1; width: 1fr; }
    LocalTransportPanel #local-nav-tracks { height: 1; width: 1fr; }
    LocalTransportPanel #local-nav-seek { height: 1; width: 1fr; }
    LocalTransportPanel.narrow #local-navigation { layout: vertical; height: 2; }
    LocalTransportPanel.narrow #local-nav-tracks { width: 100%; }
    LocalTransportPanel.narrow #local-nav-seek { width: 100%; }
    LocalTransportPanel.compact #local-buttons { layout: vertical; }
    LocalTransportPanel.compact #local-navigation { width: 100%; }
    LocalTransportPanel.compact #local-modes { width: 100%; }
    """

    def __init__(self) -> None:
        super().__init__(id="local-transport")

    def on_resize(self, event: events.Resize) -> None:
        self.set_class(event.size.width < 76, "compact")
        self.set_class(event.size.width < 50, "narrow")

    def compose(self) -> ComposeResult:
        yield Static("--:-- / --:--", id="local-timing", markup=False)
        with Horizontal(id="local-buttons"):
            with Horizontal(id="local-navigation"):
                with Horizontal(id="local-nav-tracks"):
                    yield Button("Prev", id="local-prev")
                    yield Button("Pause", id="local-pause")
                    yield Button("Next", id="local-next")
                with Horizontal(id="local-nav-seek"):
                    yield Button("-10s", id="local-backward")
                    yield Button("Restart", id="local-restart")
                    yield Button("+10s", id="local-forward")
            with Horizontal(id="local-modes"):
                yield Button("Shuffle off", id="local-shuffle")
                yield Button("Repeat off", id="local-repeat")

    def project(
        self,
        queue: LocalQueue | None,
        state: dict[str, Any],
        capabilities: PlayerCapabilities,
    ) -> None:
        self.display = queue is not None and capabilities.supports_local_audio
        if queue is None or not self.display:
            return
        position, duration = local_timing(state)
        count = int(24 * (position / duration)) if position is not None and duration else 0
        bar = "━" * count + "─" * (24 - count)
        self.query_one("#local-timing", Static).update(
            f"{clock_time(position)} / {clock_time(duration)}  {bar}"
        )
        pause = self.query_one("#local-pause", Button)
        pause.label = "Resume" if state.get("paused") else "Pause"
        pause.disabled = not capabilities.supports_pause
        seekable = capabilities.supports_local_seek and position is not None
        self.query_one("#local-backward", Button).disabled = not seekable
        self.query_one("#local-forward", Button).disabled = not seekable
        self.query_one("#local-restart", Button).disabled = not seekable
        self.query_one("#local-next", Button).disabled = (
            queue.cursor + 1 == len(queue.order) and queue.repeat != "all"
        )
        self.query_one("#local-shuffle", Button).label = (
            "Shuffle on" if queue.shuffle else "Shuffle off"
        )
        self.query_one("#local-repeat", Button).label = f"Repeat {queue.repeat}"
