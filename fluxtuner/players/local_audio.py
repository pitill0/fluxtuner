"""Minimal native local source boundary; not a library index."""

from __future__ import annotations

from pathlib import Path

from fluxtuner.players.base import PlayerError


def resolve_local_mp3(path: Path, *, root: Path) -> Path:
    """Resolve a trusted, explicitly selected MP3 under an authorized directory.

    This is not a sandbox against concurrent hostile filesystem writers.
    No symlink inside the selected root is accepted.
    """
    try:
        if not root.is_absolute() or not path.is_absolute():
            raise ValueError
        if root.is_symlink() or not root.is_dir():
            raise ValueError
        relative = path.relative_to(root)
        if not relative.parts or any(part.startswith(".") for part in relative.parts):
            raise ValueError
        current = root.resolve(strict=True)
        for part in relative.parts:
            current = current / part
            if current.is_symlink():
                raise ValueError
        if current.suffix.lower() != ".mp3" or not current.is_file() or current.stat().st_size == 0:
            raise ValueError
        return current.resolve(strict=True)
    except (OSError, ValueError, RuntimeError) as exc:
        raise PlayerError("Invalid or unauthorized local MP3 file.") from exc
