from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from textual.app import App
from textual.color import Color
from textual.css.errors import StylesheetError
from textual.widgets import Button, DataTable, Input, Select

from fluxtuner import theme_runtime
from fluxtuner.themes import get_theme_path

# Original colors from the qualified six source files (background, text, accent).
PALETTES = {
    "amber": ("#111111", "#f5e6c8", "#e3b241"),
    "default": ("#0f172a", "#e5e7eb", "#60a5fa"),
    "dracula": ("#282a36", "#f8f8f2", "#bd93f9"),
    "fluxtuner": ("#090d14", "#f4f7fb", "#6ee7d8"),
    "nord": ("#2e3440", "#eceff4", "#88c0d0"),
    "ptmtrx": ("#1B1D1E", "#F8F8F2", "#58d68d"),
}


class ThemeApp(App[None]):
    CSS = "#local-directory { height: 3; } #local-tracks { height: 1fr; }"

    def compose(self):
        yield Input(id="local-directory")
        yield Select([("Radio Browser", "radio-browser")], id="source-filter")
        yield DataTable(id="local-tracks")
        yield Button("Radio", id="radio-open")


def test_complete_theme_reload_preserves_widget_sources_and_selection():
    async def scenario():
        app = ThemeApp(css_path=str(get_theme_path("default")))
        async with app.run_test(size=(80, 24)) as pilot:
            entry = app.query_one(Input)
            selector = app.query_one(Select)
            table = app.query_one(DataTable)
            table.add_column("Track")
            table.add_row("One")
            entry.value = "unchanged"
            selector.value = "radio-browser"
            for name in (*PALETTES, "default", "amber"):
                path = theme_runtime.apply_theme_runtime(app, name)
                await pilot.pause()
                bg, fg, accent = map(Color.parse, PALETTES[name])
                assert path == get_theme_path(name)
                assert app.screen.styles.background == bg
                assert entry.styles.background == bg
                assert entry.styles.color == fg
                assert table.styles.background == bg
                assert table.styles.color == fg
                assert entry.region.height == 3
                assert entry.value == "unchanged"
                assert selector.value == "radio-browser"
                assert table.row_count == 1
                current = selector.query_one("SelectCurrent")
                assert current.styles.background == bg
                assert current.styles.color == fg
                assert current.styles.border.top[1] == accent
                overlay = selector.query_one("SelectOverlay")
                assert overlay.styles.background == bg
                assert (
                    overlay.get_component_styles("option-list--option-highlighted").background
                    == accent
                )
                assert app.query_one(Input) is entry
                theme_sources = [
                    key
                    for key in app.stylesheet.source
                    if str(key[0] if isinstance(key, tuple) else key).endswith(".tcss")
                ]
                assert len(theme_sources) == 1
                # A widget mounted after switching must inherit the same palette.
                late = Input(id="late-input")
                await app.mount(late)
                await pilot.pause()
                assert late.styles.background == bg
                assert late.styles.color == fg
                await late.remove()

    asyncio.run(scenario())


def test_invalid_theme_does_not_replace_active_stylesheet(monkeypatch, tmp_path: Path):
    invalid = tmp_path / "invalid.tcss"
    invalid.write_text("Screen { not-a-css-property: red; }", encoding="utf-8")

    async def scenario():
        app = ThemeApp(css_path=str(get_theme_path("default")))
        async with app.run_test() as pilot:
            old_stylesheet = app.stylesheet
            old_paths = list(app.css_path)
            old_background = app.screen.styles.background
            monkeypatch.setattr(theme_runtime, "get_theme_path", lambda _: invalid)
            with pytest.raises(StylesheetError):
                theme_runtime.apply_theme_runtime(app, "invalid")
            await pilot.pause()
            assert app.stylesheet is old_stylesheet
            assert app.css_path == old_paths
            assert app.screen.styles.background == old_background

    asyncio.run(scenario())
