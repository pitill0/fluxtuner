"""Bundled provider never starts a worker or performs DNS."""

import subprocess

from fluxtuner.core import discovery_registry
from fluxtuner.core.independent_catalog import IndependentCatalog
from fluxtuner.core.search_service import SearchRequest, SearchService


def test_no_worker_or_dns(monkeypatch, tmp_path):
    def forbidden(*args, **kwargs):
        raise AssertionError("Unexpected network or subprocess")

    monkeypatch.setattr(discovery_registry, "BUNDLED_CATALOG", IndependentCatalog())
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr("socket.getaddrinfo", forbidden)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "requests.py").write_text("raise AssertionError('untrusted module')\n")
    service = SearchService(providers=discovery_registry.catalog_providers())
    result = service.search(SearchRequest(source="independent", limit=5000))
    assert len(result.stations) == 458
    assert result.provider_status == {"independent": "ok"}
