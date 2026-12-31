# SPDX-License-Identifier: MIT
"""Reload the complete TCSS theme without remounting widgets."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from textual.app import App

from fluxtuner.themes import get_theme_path


def _file_source_key(sources: dict[Any, Any], path: Path) -> Any:
    """Locate a file source, not a widget's inline DEFAULT_CSS."""
    absolute = path.absolute()
    matches = [
        key
        for key in sources
        if (
            (
                isinstance(key, tuple)
                and len(key) == 2
                and not key[1]
                and Path(key[0]).absolute() == absolute
            )
            or (isinstance(key, str) and Path(key).absolute() == absolute)
        )
    ]
    if len(matches) != 1:
        raise RuntimeError("Expected exactly one theme stylesheet source")
    return matches[0]


def apply_theme_runtime(app: App[Any], theme_name: str) -> Path:
    """Replace the theme source transactionally, preserving all widget CSS.

    Use Textual's stylesheet parser and cascade, including pseudo-classes,
    component styles and widgets mounted later. No inline color overrides or
    developer file watcher are needed. Parse before touching the live app.
    """
    path = get_theme_path(theme_name)
    if len(app.css_path) != 1:
        raise RuntimeError("Expected one FluxTuner theme stylesheet")
    old_path = Path(app.css_path[0])
    stylesheet = app.stylesheet.copy()
    old_key = _file_source_key(stylesheet.source, old_path)
    stylesheet.read(path)
    new_key = _file_source_key(stylesheet.source, path)
    if new_key != old_key:
        replacement = stylesheet.source.pop(new_key)
        stylesheet.source = {
            new_key if key == old_key else key: replacement if key == old_key else value
            for key, value in stylesheet.source.items()
        }
    stylesheet.parse()

    app.stylesheet = stylesheet
    app.css_path = [path]
    stylesheet.update(app)
    for screen in app.screen_stack:
        stylesheet.update(screen)
    app.refresh(layout=True)
    return path
