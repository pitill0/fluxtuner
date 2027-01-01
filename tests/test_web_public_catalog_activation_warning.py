# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""PM4-1: startup warning for potentially retrospective automatic publication."""

from datetime import UTC, datetime, timedelta

import pytest

from fluxtuner.core.public_catalog_stats import (
    ACTIVATION_ENV,
    catalog_stats_start,
    warn_catalog_stats_activation,
)


@pytest.mark.parametrize("offset", [-30, 0, 1])
def test_catalog_activation_warns_for_current_or_past_date(monkeypatch, caplog, offset):
    day = datetime.now(UTC).date() + timedelta(days=offset)
    monkeypatch.setenv(ACTIVATION_ENV, day.isoformat())
    warn_catalog_stats_activation()
    assert ("retained listening contributions may qualify" in caplog.text) == (offset <= 0)
    # The warning is the auditor-approved operational alternative, not a new gate.
    expected = day.isoformat() if offset <= 0 else "9999-12-31"
    assert catalog_stats_start() == expected


@pytest.mark.parametrize("value", ["invalid", "20270101", ""])
def test_invalid_or_disabled_activation_remains_off(monkeypatch, caplog, value):
    monkeypatch.setenv(ACTIVATION_ENV, value)
    warn_catalog_stats_activation()
    assert catalog_stats_start() == "9999-12-31"
    assert ("Invalid catalog statistics activation date" in caplog.text) == bool(value)


def test_catalog_activation_warning_at_web_startup(tmp_path, monkeypatch, caplog):
    from test_web_public_stats_api import make_client

    past = datetime.now(UTC).date() - timedelta(days=30)
    monkeypatch.setenv(ACTIVATION_ENV, past.isoformat())
    with make_client(tmp_path, monkeypatch) as client:
        assert client.get("/api/health").status_code == 200
    assert "retained listening contributions may qualify" in caplog.text
