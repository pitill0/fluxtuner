"""Cold-start discovery must remain independent of private library data."""

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from fluxtuner.core import db, public_featured
from fluxtuner.core.public_station_visibility import set_station_publication
from fluxtuner.web.app import create_app
from fluxtuner.web.discovery_selection import (
    issue_selection,
    revalidate_selection_station,
    verify_selection,
)
from fluxtuner.web.routes import public as public_routes
from fluxtuner.web.security import (
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    csrf_token_for_session_token,
)

_KEY = b"f" * 32
_NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)
_ENDPOINT = "/api/public/featured/redeem"


def _login(client):
    assert (
        client.post(
            "/api/auth/login",
            json={"username": "alice", "password": "correct horse battery staple"},
        ).status_code
        == 200
    )
    session = client.cookies.get(SESSION_COOKIE_NAME)
    assert session
    return {CSRF_HEADER_NAME: csrf_token_for_session_token(session)}


def _counts(conn):
    return tuple(
        conn.execute(sql).fetchone()[0]
        for sql in (
            "SELECT count(*) FROM stations",
            "SELECT count(*) FROM favorites",
            "SELECT count(*) FROM public_station_opt_ins",
            "SELECT count(*) FROM web_public_play_contributions",
        )
    )


def test_catalog_fallback_is_deterministic_read_only_and_redeemable(tmp_path):
    path = tmp_path / "cold.db"
    db.init_db(path)
    with db.connect(path) as conn:
        initial = _counts(conn)
        keys = set()
        for offset in range(366):
            day = date(2026, 1, 1) + timedelta(days=offset)
            row = public_featured.featured_station_candidate(conn, as_of=day)
            assert row is not None and row["_featured_source"] == "independent"
            assert row == public_featured.featured_station_candidate(conn, as_of=day)
            assert revalidate_selection_station(conn, row) == row
            assert public_featured.public_featured_station(conn, as_of=day) == {
                "station": {"name": row["name"]},
                "date_utc": day.isoformat(),
                "source": "independent",
            }
            keys.add(row["station_key"])
        assert len(keys) > 100
        assert _counts(conn) == initial
        assert not public_featured.published_station_candidates(conn)


def test_fallback_token_cannot_cross_publication_boundary_even_for_same_url(tmp_path):
    path = tmp_path / "boundary.db"
    db.init_db(path)
    with db.connect(path) as conn:
        row = public_featured.featured_station_candidate(conn, as_of=_NOW.date())
        assert row is not None
        token = issue_selection(row, _KEY, now=_NOW)
        assert verify_selection(conn, token, _KEY, now=_NOW) == row
        assert verify_selection(conn, token, _KEY, now=_NOW + timedelta(minutes=16)) is None
        assert verify_selection(conn, token + "x", _KEY, now=_NOW) is None
        owner = db.get_or_create_user(conn, "owner", password_hash="test")
        profile = db.ensure_default_profile(conn, user_id=owner)
        station = {k: row[k] for k in ("name", "url", "url_resolved")}
        sid = db.upsert_station(conn, station)
        db.add_favorite_record(conn, station, profile_id=profile)
        set_station_publication(
            conn, user_id=owner, profile_id=profile, station_id=sid, published=True
        )
        public = public_featured.featured_station_candidate(conn, as_of=_NOW.date())
        assert public is not None and public["id"] == sid
        assert verify_selection(conn, token, _KEY, now=_NOW) is None
        public_token = issue_selection(public, _KEY, now=_NOW)
        assert verify_selection(conn, public_token, _KEY, now=_NOW) is not None
        set_station_publication(
            conn, user_id=owner, profile_id=profile, station_id=sid, published=False
        )
        assert verify_selection(conn, public_token, _KEY, now=_NOW) is None
        assert revalidate_selection_station(conn, public) is None
        assert verify_selection(conn, token, _KEY, now=_NOW) == row


def test_fallback_api_creates_only_private_favorite_and_is_idempotent(web_library, monkeypatch):
    client, users = web_library
    monkeypatch.setattr(public_routes, "get_artwork_signing_key", lambda: _KEY)
    with db.connect() as conn:
        before = _counts(conn)
    response = client.get("/api/public/featured")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    payload = response.json()
    assert set(payload) == {"station", "date_utc", "source", "selection", "browse_independent"}
    assert payload["source"] == "independent" and set(payload["station"]) == {"name"}
    token = payload["selection"]
    with db.connect() as conn:
        assert _counts(conn) == before
        row = verify_selection(conn, token, _KEY)
        assert row is not None and row["url"] not in response.text
    assert client.post(_ENDPOINT, json={"selection": token}).status_code == 401
    headers = _login(client)
    assert client.post(_ENDPOINT, json={"selection": token}).status_code == 403
    first = client.post(_ENDPOINT, json={"selection": token}, headers=headers)
    assert first.status_code == 200 and first.json() == {"added": True, **payload["station"]}
    second = client.post(_ENDPOINT, json={"selection": token}, headers=headers)
    assert second.status_code == 200 and second.json()["added"] is False
    with db.connect() as conn:
        assert _counts(conn) == (before[0] + 1, before[1] + 1, before[2], before[3])
        assert len(db.list_favorites(conn, profile_id=users["alice"][1])) == 1
        assert not db.list_favorites(conn, profile_id=users["bob"][1])
        assert not public_featured.published_station_candidates(conn)
    for _ in range(3):
        assert (
            client.post(_ENDPOINT, json={"selection": "invalid"}, headers=headers).status_code
            == 404
        )
    assert client.post(_ENDPOINT, json={"selection": token}, headers=headers).status_code == 429


def test_fallback_never_overwrites_existing_shared_or_owner_metadata(web_library, monkeypatch):
    client, users = web_library
    monkeypatch.setattr(public_routes, "get_artwork_signing_key", lambda: _KEY)
    with db.connect() as conn:
        row = public_featured.featured_station_candidate(conn, as_of=datetime.now(UTC).date())
        assert row is not None
        for user, name in (("alice", "Alice private"), ("bob", "Bob private")):
            db.add_favorite_record(
                conn,
                {
                    "name": name,
                    "url": row["url"],
                    "homepage": "https://private.example.test/secret",
                },
                profile_id=users[user][1],
            )
        conn.commit()
        before = tuple(tuple(r) for r in conn.execute("SELECT * FROM favorites ORDER BY id"))
        shared = tuple(tuple(r) for r in conn.execute("SELECT * FROM stations ORDER BY id"))
    payload = client.get("/api/public/featured").json()
    assert payload["station"] == {"name": row["name"]}
    assert "private" not in str(payload).lower()
    result = client.post(
        _ENDPOINT, json={"selection": payload["selection"]}, headers=_login(client)
    )
    assert result.status_code == 200 and result.json()["added"] is False
    with db.connect() as conn:
        assert (
            tuple(tuple(r) for r in conn.execute("SELECT * FROM favorites ORDER BY id")) == before
        )
        assert tuple(tuple(r) for r in conn.execute("SELECT * FROM stations ORDER BY id")) == shared
        assert not public_featured.published_station_candidates(conn)


@pytest.mark.parametrize("error", [ValueError, RuntimeError, OSError])
def test_catalog_failure_is_safe_and_does_not_disable_community(tmp_path, monkeypatch, error):
    path = tmp_path / "failure.db"
    monkeypatch.setattr(db, "DB_FILE", path)
    db.init_db(path)

    def fail(*args, **kwargs):
        raise error("unavailable")

    monkeypatch.setattr(public_featured.BUNDLED_CATALOG, "search", fail)
    with db.connect(path) as conn:
        assert public_featured.featured_station_candidate(conn, as_of=_NOW.date()) is None
    result = TestClient(create_app()).get("/api/public/featured")
    assert result.status_code == 200 and result.json()["station"] is None
    assert "selection" not in result.json()
    with db.connect(path) as conn:
        owner = db.get_or_create_user(conn, "owner", password_hash="test")
        profile = db.ensure_default_profile(conn, user_id=owner)
        station = {"name": "Community", "url": "https://radio.example.test/live"}
        sid = db.upsert_station(conn, station)
        db.add_favorite_record(conn, station, profile_id=profile)
        set_station_publication(
            conn, user_id=owner, profile_id=profile, station_id=sid, published=True
        )
        assert (
            public_featured.featured_station_candidate(conn, as_of=_NOW.date())["name"]
            == "Community"
        )


def test_fallback_revalidates_under_writer_lock(web_library, monkeypatch):
    client, _ = web_library
    monkeypatch.setattr(public_routes, "get_artwork_signing_key", lambda: _KEY)
    token = client.get("/api/public/featured").json()["selection"]
    headers = _login(client)
    original = public_routes.verify_selection

    def invalidate_after_scan(conn, reference, key):
        assert not conn.in_transaction
        selected = original(conn, reference, key)
        assert selected is not None
        monkeypatch.setattr(public_featured.BUNDLED_CATALOG, "lookup", lambda url: None)
        return selected

    monkeypatch.setattr(public_routes, "verify_selection", invalidate_after_scan)
    with db.connect() as conn:
        before = _counts(conn)
    assert client.post(_ENDPOINT, json={"selection": token}, headers=headers).status_code == 404
    with db.connect() as conn:
        assert _counts(conn) == before


def test_operator_opt_out_invalidates_cached_featured_and_old_token(web_library, monkeypatch):
    client, _ = web_library
    monkeypatch.setattr(public_routes, "get_artwork_signing_key", lambda: _KEY)
    monkeypatch.delenv("FLUXTUNER_DISCOVERY_DISABLED", raising=False)
    headers = _login(client)
    enabled = client.get("/api/public/featured").json()
    assert enabled["browse_independent"] is True
    token = enabled["selection"]
    monkeypatch.setenv("FLUXTUNER_DISCOVERY_DISABLED", "independent")
    disabled = client.get("/api/public/featured").json()
    assert disabled["station"] is None and disabled["browse_independent"] is False
    assert "selection" not in disabled and "source" not in disabled
    with db.connect() as conn:
        before = _counts(conn)
    assert client.post(_ENDPOINT, json={"selection": token}, headers=headers).status_code == 404
    with db.connect() as conn:
        assert _counts(conn) == before
    monkeypatch.delenv("FLUXTUNER_DISCOVERY_DISABLED")
    assert client.get("/api/public/featured").json()["source"] == "independent"


def test_catalog_failure_warns_once_without_private_details(monkeypatch, caplog):
    from fluxtuner.core import discovery_provenance

    monkeypatch.setattr(discovery_provenance, "_FAILURE_REPORTED", set())

    def fail(*args, **kwargs):
        raise OSError("/private/secret")

    monkeypatch.setattr(public_featured.BUNDLED_CATALOG, "search", fail)
    for _ in range(3):
        assert public_featured.bundled_featured_candidate(_NOW.date()) is None
    assert caplog.text.count("Bundled catalog unavailable") == 1
    assert "/private/secret" not in caplog.text


def test_fallback_checks_registry_once_per_pool(monkeypatch):
    monkeypatch.delenv("FLUXTUNER_DISCOVERY_DISABLED", raising=False)
    calls = 0
    original = public_featured.source_ids

    def counted():
        nonlocal calls
        calls += 1
        return original()

    monkeypatch.setattr(public_featured, "source_ids", counted)
    candidate = public_featured.bundled_featured_candidate(_NOW.date())
    assert candidate is not None and calls == 1
    assert public_featured.revalidate_bundled_featured(candidate) == candidate
    assert calls == 2
