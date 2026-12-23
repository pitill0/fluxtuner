from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from fluxtuner.players.capabilities import PlayerCapabilities


class PlayerError(RuntimeError):
    """Raised when a player backend cannot be used."""


class LocalIPCTimeout(PlayerError):
    """A local IPC exchange exceeded its deadline; no response was confirmed."""


class PlayerAdapter(ABC):
    """Common interface implemented by all playback backends."""

    @staticmethod
    def is_available() -> bool:
        """Return True when the backend executable is available."""
        return False

    @classmethod
    def capabilities(cls) -> PlayerCapabilities:
        """Return static backend capabilities."""
        return PlayerCapabilities()

    @abstractmethod
    def play(self, url: str) -> None:
        """Start playback for a stream URL."""

    def play_file(self, path: Path, *, root: Path) -> None:
        """Play an explicitly authorized local audio file, if supported."""
        raise PlayerError("Local playback is not supported by this backend.")

    def play_queued_file(self, path: Path, *, root: Path) -> None:
        """Play a local file with observable completion, if supported."""
        raise PlayerError("Queued local playback is not supported by this backend.")

    def local_eof_reached(self) -> bool:
        """Report an explicit local end-of-file, not merely process exit."""
        return False

    def seek_local(self, seconds: float) -> None:
        """Seek in the current local file, if supported (never a radio seek)."""
        raise PlayerError("Local seek is not supported by this backend.")

    @abstractmethod
    def stop(self) -> None:
        """Stop playback."""

    @abstractmethod
    def is_playing(self) -> bool:
        """Return True when the backend has an active playback."""

    def toggle_pause(self) -> None:
        """Toggle pause/resume."""
        raise PlayerError("Pause is not supported by this backend.")

    def toggle_mute(self) -> None:
        """Toggle mute/unmute."""
        raise PlayerError("Mute is not supported by this backend.")

    def volume_up(self) -> None:
        """Increase playback volume."""
        raise PlayerError("Volume control is not supported by this backend.")

    def volume_down(self) -> None:
        """Decrease playback volume."""
        raise PlayerError("Volume control is not supported by this backend.")

    def set_volume(self, volume: int | float) -> None:
        """Set playback volume to an absolute value."""
        raise PlayerError("Volume control is not supported by this backend.")

    def set_mute(self, muted: bool) -> None:
        """Set mute to an absolute value."""
        raise PlayerError("Mute is not supported by this backend.")

    def supports_pause(self) -> bool:
        return self.capabilities().supports_pause

    def supports_volume(self) -> bool:
        return self.capabilities().supports_volume

    def supports_mute(self) -> bool:
        return self.capabilities().supports_mute

    def get_state(self) -> dict[str, Any]:
        """Return a compact playback state snapshot."""
        return {"playing": self.is_playing()}
