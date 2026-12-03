# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC

from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from fluxtuner.core import db, favorites, history, manual_playlists
from fluxtuner.web import auth
from fluxtuner.web.app import CSRF_ERROR_DETAIL, create_app
from fluxtuner.web.security import CSRF_HEADER_NAME

VALID_PASSWORD = "correct horse battery staple"


PRIVATE_ENDPOINTS = [
    ("get", "/api/search?q=rock"),
    ("get", "/api/history"),
    ("post", "/api/history"),
    ("get", "/api/favorites"),
    ("post", "/api/favorites"),
    ("delete", "/api/favorites?url=https%3A%2F%2Fexample.com%2Fa"),
    ("get", "/api/playlists"),
    ("post", "/api/playlists"),
    ("delete", "/api/playlists/Morning"),
    ("delete", "/api/playlists"),
    ("get", "/api/playlists/Morning/stations"),
    ("post", "/api/playlists/Morning/stations"),
    ("delete", "/api/playlists/Morning/stations?url=https%3A%2F%2Fexample.com%2Fa"),
]


def make_client(tmp_path, monkeypatch) -> TestClient:
    db_file = tmp_path / "fluxtuner.db"
    monkeypatch.setattr(db, "DB_FILE", db_file)
    monkeypatch.setattr(favorites, "FAVORITES_FILE", tmp_path / "favorites.json")
    monkeypatch.setattr(history, "HISTORY_FILE", tmp_path / "history.json")
    monkeypatch.setattr(manual_playlists, "PLAYLISTS_FILE", tmp_path / "playlists.json")
    monkeypatch.setenv("FLUXTUNER_WEB_SECURE_COOKIES", "false")
    db.init_db()
    return TestClient(create_app())


def create_user(username: str, password: str = VALID_PASSWORD) -> int:
    password_hash = auth.hash_password(password)
    with db.connect() as conn:
        user_id = db.get_or_create_user(
            conn,
            username,
            password_hash=password_hash,
        )
        conn.commit()
    return user_id


def login(client: TestClient, username: str) -> str:
    response = client.post(
        "/api/auth/login",
        json={"username": username, "password": VALID_PASSWORD},
    )
    assert response.status_code == 200
    return str(response.json()["csrf_token"])


def csrf_headers(csrf_token: str) -> dict[str, str]:
    return {CSRF_HEADER_NAME: csrf_token}


def station_payload(name: str, url: str) -> dict[str, str]:
    return {
        "name": name,
        "url": url,
    }


def test_private_data_routes_require_authentication(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)

    for method, url in PRIVATE_ENDPOINTS:
        body = {"name": "Morning"}
        if url.endswith("/history") or url.endswith("/favorites") or url.endswith("/stations"):
            body = station_payload("Station", "https://example.com/a")

        response = client.request(method.upper(), url, json=body)

        assert response.status_code == 401, f"{method.upper()} {url}"


def test_authenticated_user_can_read_and_write_private_data(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    csrf_token = login(client, "alice")

    station = station_payload("Alice Radio", "https://example.com/alice")

    assert (
        client.post("/api/history", json=station, headers=csrf_headers(csrf_token)).status_code
        == 200
    )
    history = client.get("/api/history").json()
    assert history["count"] == 1
    assert history["stations"][0]["name"] == "Alice Radio"

    favorite_response = client.post(
        "/api/favorites", json=station, headers=csrf_headers(csrf_token)
    )
    assert favorite_response.status_code == 200
    favorites = client.get("/api/favorites").json()
    assert favorites["count"] == 1
    assert favorites["stations"][0]["name"] == "Alice Radio"

    playlist_response = client.post(
        "/api/playlists", json={"name": "Morning"}, headers=csrf_headers(csrf_token)
    )
    assert playlist_response.status_code == 200
    add_response = client.post(
        "/api/playlists/Morning/stations", json=station, headers=csrf_headers(csrf_token)
    )
    assert add_response.status_code == 200

    playlists = client.get("/api/playlists").json()
    assert playlists["count"] == 1
    assert playlists["playlists"][0] == {"name": "Morning", "count": 1}

    stations = client.get("/api/playlists/Morning/stations").json()
    assert stations["count"] == 1
    assert stations["stations"][0]["name"] == "Alice Radio"


def test_private_mutations_require_valid_csrf_token(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    login(client, "alice")

    response = client.post(
        "/api/favorites",
        json=station_payload("Station", "https://example.com/a"),
    )

    assert response.status_code == 403
    assert response.json() == {"detail": CSRF_ERROR_DETAIL}

    response = client.delete(
        "/api/favorites?url=https%3A%2F%2Fexample.com%2Fa",
        headers={CSRF_HEADER_NAME: "invalid"},
    )

    assert response.status_code == 403
    assert response.json() == {"detail": CSRF_ERROR_DETAIL}


def test_private_data_is_isolated_between_authenticated_users(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    create_user("bob")

    csrf_token = login(client, "alice")
    station = station_payload("Alice Radio", "https://example.com/alice")

    assert (
        client.post("/api/history", json=station, headers=csrf_headers(csrf_token)).status_code
        == 200
    )
    assert (
        client.post("/api/favorites", json=station, headers=csrf_headers(csrf_token)).status_code
        == 200
    )
    assert (
        client.post(
            "/api/playlists", json={"name": "Morning"}, headers=csrf_headers(csrf_token)
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/playlists/Morning/stations", json=station, headers=csrf_headers(csrf_token)
        ).status_code
        == 200
    )

    assert client.post("/api/auth/logout", headers=csrf_headers(csrf_token)).status_code == 200
    csrf_token = login(client, "bob")

    assert client.get("/api/history").json() == {"count": 0, "stations": []}
    assert client.get("/api/favorites").json() == {"count": 0, "stations": []}
    assert client.get("/api/playlists").json() == {"count": 0, "playlists": []}
    assert client.get("/api/playlists/Morning/stations").json() == {
        "name": "Morning",
        "count": 0,
        "stations": [],
    }


def test_authenticated_user_can_delete_favorite_by_url(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    csrf_token = login(client, "alice")

    station = station_payload("Alice Radio", "https://example.com/alice?ref=smoke")
    add_response = client.post(
        "/api/favorites",
        json=station,
        headers=csrf_headers(csrf_token),
    )
    assert add_response.status_code == 200

    delete_response = client.delete(
        "/api/favorites?url=https%3A%2F%2Fexample.com%2Falice%3Fref%3Dsmoke",
        headers=csrf_headers(csrf_token),
    )

    assert delete_response.status_code == 200
    assert delete_response.json()["removed"] is True
    assert client.get("/api/favorites").json()["count"] == 0


def test_private_station_mutations_reject_unsupported_stream_urls(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    csrf_token = login(client, "alice")
    headers = csrf_headers(csrf_token)

    bad_station = station_payload("Bad Radio", "javascript:alert(1)")

    history_response = client.post("/api/history", json=bad_station, headers=headers)
    favorite_response = client.post("/api/favorites", json=bad_station, headers=headers)

    client.post("/api/playlists", json={"name": "Morning"}, headers=headers)
    playlist_response = client.post(
        "/api/playlists/Morning/stations",
        json=bad_station,
        headers=headers,
    )

    assert history_response.status_code == 400
    assert favorite_response.status_code == 400
    assert playlist_response.status_code == 400
    assert history_response.json()["detail"] == "Station URL must be a valid HTTP or HTTPS URL."


def test_private_station_mutations_accept_resolved_http_stream_url(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    csrf_token = login(client, "alice")

    station = {
        "name": "Resolved Radio",
        "url": "",
        "url_resolved": "https://example.com/resolved",
    }

    response = client.post("/api/history", json=station, headers=csrf_headers(csrf_token))

    assert response.status_code == 200


def test_authenticated_user_can_search_stations(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    login(client, "alice")

    def fake_search_stations_filtered_debug(**_kwargs):
        return (
            [
                {
                    "name": "Alice Radio",
                    "url": "https://example.com/alice",
                    "country": "Spain",
                    "codec": "MP3",
                    "bitrate": 128,
                }
            ],
            {"sources": {"name": {"status": "ok"}}},
        )

    monkeypatch.setattr(
        "fluxtuner.web.library.search_stations_filtered_debug",
        fake_search_stations_filtered_debug,
    )

    response = client.get("/api/search?q=alice")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["query"] == "alice"
    assert payload["count"] == 1
    assert payload["stations"][0]["name"] == "Alice Radio"


def test_authenticated_user_can_search_by_min_bitrate_only(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    login(client, "alice")
    seen: dict[str, object] = {}

    def fake_search_stations_filtered_debug(**kwargs):
        seen.update(kwargs)
        return (
            [
                {
                    "name": "High Bitrate Radio",
                    "url": "https://example.com/high",
                    "bitrate": 320,
                }
            ],
            {"sources": {"country": {"status": "ok"}}},
        )

    monkeypatch.setattr(
        "fluxtuner.web.library.search_stations_filtered_debug",
        fake_search_stations_filtered_debug,
    )

    response = client.get("/api/search?min_bitrate=256")

    assert response.status_code == 200
    assert seen == {
        "query": "",
        "country": None,
        "min_bitrate": 256,
        "limit": 25,
        "use_cache": True,
    }
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["query"] == ""
    assert payload["country"] == ""
    assert payload["min_bitrate"] == 256
    assert payload["stations"][0]["name"] == "High Bitrate Radio"


def test_authenticated_user_can_request_up_to_100_search_results(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    login(client, "alice")
    seen: dict[str, object] = {}

    def fake_search_stations_filtered_debug(**kwargs):
        seen.update(kwargs)
        return [], {"sources": {"name": {"status": "ok"}}}

    monkeypatch.setattr(
        "fluxtuner.web.library.search_stations_filtered_debug",
        fake_search_stations_filtered_debug,
    )

    response = client.get("/api/search?q=alice&limit=100")

    assert response.status_code == 200
    assert seen["limit"] == 100
    assert seen["use_cache"] is True
    assert response.json()["status"] == "ok"
    assert response.json()["limit"] == 100


def test_search_rejects_oversized_limit(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    login(client, "alice")

    response = client.get("/api/search?q=alice&limit=101")

    assert response.status_code == 422


def test_authenticated_user_can_request_search_debug_metadata(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    login(client, "alice")

    def fake_search_stations_filtered_debug(**_kwargs):
        return (
            [
                {
                    "name": "Rock Tag",
                    "url": "https://example.com/rock-tag",
                    "tags": "rock",
                }
            ],
            {
                "query": "rock",
                "name_results": 0,
                "tag_results": 1,
                "returned_results": 1,
            },
        )

    monkeypatch.setattr(
        "fluxtuner.web.library.search_stations_filtered_debug",
        fake_search_stations_filtered_debug,
    )

    response = client.get("/api/search?q=rock&debug=1")

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert payload["stations"][0]["name"] == "Rock Tag"
    assert payload["debug"] == {
        "query": "rock",
        "name_results": 0,
        "tag_results": 1,
        "returned_results": 1,
    }


def test_web_playlist_create_rejects_oversized_name(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    csrf_token = login(client, "alice")

    response = client.post(
        "/api/playlists",
        json={"name": "x" * 121},
        headers=csrf_headers(csrf_token),
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "One or more fields exceed the maximum allowed length."


def test_web_playlist_path_rejects_oversized_name(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    csrf_token = login(client, "alice")

    response = client.post(
        f"/api/playlists/{'x' * 121}/stations",
        json=station_payload("Alice Radio", "https://example.com/alice"),
        headers=csrf_headers(csrf_token),
    )

    assert response.status_code == 422


def test_web_discovery_sources_are_isolated(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    bob_id = create_user("bob")

    # A local search must not implicitly create a missing profile.
    # Provision Bob's default profile explicitly for the isolation test.
    with db.connect() as conn:
        db.ensure_default_profile(conn, user_id=bob_id)
        conn.commit()

    alice_csrf = login(client, "alice")
    response = client.post(
        "/api/favorites",
        json=station_payload("Alice Private Station", "https://example.com/alice"),
        headers=csrf_headers(alice_csrf),
    )
    assert response.status_code == 200

    alice_local = client.get("/api/search?q=Private&source=local")
    assert alice_local.status_code == 200
    assert [item["name"] for item in alice_local.json()["stations"]] == ["Alice Private Station"]

    login(client, "bob")
    bob_local = client.get("/api/search?q=Private&source=local")
    assert bob_local.status_code == 200
    assert bob_local.json()["stations"] == []


def test_web_discovery_rejects_invalid_source_and_profile(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    login(client, "alice")

    assert client.get("/api/search?q=test&source=invalid").status_code == 422
    assert client.get("/api/search?q=test&source=local&profile=missing").status_code == 404
    assert client.get("/api/search?q=test&source=all&profile=missing").status_code == 404


def test_web_discovery_local_requires_authentication(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    assert client.get("/api/search?q=test&source=invalid").status_code == 401
    assert client.get("/api/search?q=test&source=local").status_code == 401
    assert client.get("/api/search?q=test&source=all").status_code == 401


def test_web_discovery_isolates_profiles_of_same_user(tmp_path, monkeypatch) -> None:
    from fluxtuner.core.profiles import get_or_create_profile

    client = make_client(tmp_path, monkeypatch)
    user_id = create_user("alice")
    csrf_token = login(client, "alice")

    with db.connect() as conn:
        get_or_create_profile(conn, "secondary", user_id=user_id)
        conn.commit()

    response = client.post(
        "/api/favorites",
        json=station_payload("Default Only Radio", "https://example.com/default-only"),
        headers=csrf_headers(csrf_token),
    )
    assert response.status_code == 200

    response = client.post(
        "/api/favorites?profile=secondary",
        json=station_payload("Secondary Only Radio", "https://example.com/secondary-only"),
        headers=csrf_headers(csrf_token),
    )
    assert response.status_code == 200

    default = client.get("/api/search?q=Only&source=local")
    secondary = client.get("/api/search?q=Only&source=local&profile=secondary")

    assert default.status_code == 200
    assert secondary.status_code == 200
    assert [station["name"] for station in default.json()["stations"]] == ["Default Only Radio"]
    assert [station["name"] for station in secondary.json()["stations"]] == ["Secondary Only Radio"]


def test_web_discovery_all_survives_remote_failure(tmp_path, monkeypatch) -> None:
    from fluxtuner.core.search_service import SearchResult

    client = make_client(tmp_path, monkeypatch)
    user_id = create_user("alice")
    with db.connect() as conn:
        db.ensure_default_profile(conn, user_id=user_id)
        conn.commit()
    login(client, "alice")

    def remote_failure_with_local(self, request):
        assert request.source == "all"
        return SearchResult(
            stations=[
                {
                    "name": "Local Survivor Radio",
                    "url": "https://example.com/local-survivor",
                }
            ],
            total_found=1,
            remote_status="error",
        )

    monkeypatch.setattr(
        "fluxtuner.web.library.SearchService.search",
        remote_failure_with_local,
    )

    response = client.get("/api/search?q=Survivor&source=all&debug=1")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "partial"
    assert payload["count"] == 1
    assert payload["stations"][0]["name"] == "Local Survivor Radio"
    assert payload["debug"]["remote_status"] == "error"


def test_strict_playlist_lookup_preserves_legacy_contract(tmp_path, monkeypatch) -> None:
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    create_user("bob")
    token = login(client, "alice")
    headers = csrf_headers(token)
    assert client.post("/api/playlists", json={"name": "Empty"}, headers=headers).status_code == 200
    path = "/api/playlists/Empty/stations"
    strict = path + "?require_exists=true"
    assert client.get(strict).json() == {"name": "Empty", "count": 0, "stations": []}
    assert client.get("/api/playlists/empty/stations?require_exists=true").status_code == 200
    assert client.get("/api/playlists/Missing/stations?require_exists=true").status_code == 404
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    login(client, "bob")
    assert client.get(path).json() == {"name": "Empty", "count": 0, "stations": []}
    response = client.get(strict)
    assert response.status_code == 404
    assert response.json() == {"detail": "Playlist is unavailable."}


@pytest.mark.parametrize("name", ["a/b", "/", ".", "..", "...", "  ..  "])
def test_web_playlist_creation_rejects_unroutable_names(tmp_path, monkeypatch, name):
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    headers = csrf_headers(login(client, "alice"))
    response = client.post("/api/playlists", json={"name": name}, headers=headers)
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Playlist names cannot contain slashes or consist only of dots."
    )
    assert client.get("/api/playlists").json()["playlists"] == []


def test_implicit_playlist_creation_rejects_dots_without_adding_favorite(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    headers = csrf_headers(login(client, "alice"))
    response = client.post(
        "/api/playlists/.../stations",
        json=station_payload("Radio", "https://example.com/radio"),
        headers=headers,
    )
    assert response.status_code == 422
    assert client.get("/api/favorites").json()["count"] == 0
    assert client.get("/api/playlists").json()["count"] == 0


@pytest.mark.parametrize("name", ["a/b", "..", "a%2Fb", "Rock & Jazz # 100%", "a.b"])
def test_delete_playlist_by_name_recovers_legacy_and_preserves_isolation(
    tmp_path, monkeypatch, name
):
    client = make_client(tmp_path, monkeypatch)
    alice = create_user("alice")
    create_user("bob")
    headers = csrf_headers(login(client, "alice"))
    assert manual_playlists.create_playlist(name, user_id=alice)
    station = station_payload("Radio", "https://example.com/radio")
    assert client.post("/api/favorites", json=station, headers=headers).status_code == 200
    assert manual_playlists.add_station_to_playlist(name, station, user_id=alice)
    assert client.get("/api/playlists").json()["playlists"] == [{"name": name, "count": 1}]
    assert client.request("DELETE", "/api/playlists", json={"name": name}).status_code == 403
    assert (
        client.request(
            "DELETE", "/api/playlists", json={"name": name, "user_id": alice}, headers=headers
        ).status_code
        == 422
    )
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    bob_headers = csrf_headers(login(client, "bob"))
    denied = client.request("DELETE", "/api/playlists", json={"name": name}, headers=bob_headers)
    assert denied.status_code == 200
    assert denied.json()["removed"] is False
    assert client.post("/api/auth/logout", headers=bob_headers).status_code == 200
    headers = csrf_headers(login(client, "alice"))
    assert client.get("/api/playlists").json()["count"] == 1
    removed = client.request("DELETE", "/api/playlists", json={"name": name}, headers=headers)
    assert removed.status_code == 200
    assert removed.json() == {"status": "ok", "removed": True, "name": name}
    assert client.get("/api/playlists").json()["count"] == 0
    assert client.get("/api/favorites").json()["count"] == 1


def test_safe_playlist_name_preserves_legacy_routes(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    headers = csrf_headers(login(client, "alice"))
    name = "Rock & Jazz # 100%"
    assert client.post("/api/playlists", json={"name": name}, headers=headers).status_code == 200
    path = "/api/playlists/" + quote(name, safe="")
    assert client.get(path + "/stations?require_exists=true").status_code == 200
    assert client.delete(path, headers=headers).json()["removed"] is True


@pytest.mark.parametrize("name", ["...", "...."])
def test_existing_routable_legacy_playlist_can_be_modified(tmp_path, monkeypatch, name):
    client = make_client(tmp_path, monkeypatch)
    alice = create_user("alice")
    create_user("bob")
    assert manual_playlists.create_playlist(name, user_id=alice)
    headers = csrf_headers(login(client, "bob"))
    path = f"/api/playlists/{name}/stations"
    station = station_payload("Radio", "https://example.com/radio")
    assert client.post(path, json=station, headers=headers).status_code == 422
    assert client.get("/api/favorites").json()["count"] == 0
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    headers = csrf_headers(login(client, "alice"))
    assert client.post(path, json=station, headers=headers).json()["added"] is True
    assert client.get(path).json()["count"] == 1
    assert client.post(path, json=station, headers=headers).json()["added"] is False
    assert client.delete(f"/api/playlists/{name}", headers=headers).status_code == 200
    assert client.post(path, json=station, headers=headers).status_code == 422


def test_web_independent_search_requires_auth_and_reports_freshness(tmp_path, monkeypatch):
    from fluxtuner.core.independent_catalog import IndependentCatalog

    data = b"#EXTM3U\n#EXTINF:-1,Independent Jazz\nhttps://example.org/jazz\n"
    monkeypatch.setattr("fluxtuner.core.independent_catalog.bundled_catalog_bytes", lambda: data)
    catalog = IndependentCatalog()
    monkeypatch.setattr("fluxtuner.core.discovery_registry.BUNDLED_CATALOG", catalog)
    client = make_client(tmp_path, monkeypatch)
    url = "/api/search?q=jazz&source=independent&debug=1"
    assert client.get(url).status_code == 401
    create_user("alice")
    login(client, "alice")
    response = client.get(url)
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["provider_status"]["independent"] == "ok"
    assert [station["name"] for station in payload["stations"]] == ["Independent Jazz"]
    assert payload["debug"]["source_observations"]


def test_web_independent_cold_error_and_stale_status(tmp_path, monkeypatch):
    from types import SimpleNamespace

    def offline(*args):
        raise TypeError("unexpected failure")

    from fluxtuner.core.search_service import ProviderResult

    cold = SimpleNamespace(search=offline)
    stale = SimpleNamespace(
        search=lambda request: ProviderResult(
            [{"name": "Independent Jazz", "url": "https://example.org/jazz"}], "stale"
        )
    )
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    login(client, "alice")
    for catalog, expected, status, count in (
        (cold, "error", "unavailable", 0),
        (stale, "stale", "partial", 1),
    ):
        monkeypatch.setattr(
            "fluxtuner.web.library.catalog_providers",
            lambda catalog=catalog: {"independent": catalog},
        )
        response = client.get("/api/search?q=jazz&source=independent")
        assert response.status_code == 200
        payload = response.json()
        assert payload["provider_status"]["independent"] == expected
        assert payload["status"] == status
        assert payload["count"] == count


def test_combined_discovery_closes_sqlite_before_remote_search(tmp_path, monkeypatch):
    import sqlite3

    from fluxtuner.core import search_service
    from fluxtuner.web import library

    client = make_client(tmp_path, monkeypatch)
    user_id = create_user("alice")
    with db.connect() as conn:
        db.ensure_default_profile(conn, user_id=user_id)
        conn.commit()
    login(client, "alice")
    real_connect = db.connect
    opened = []

    def tracked_connect(*args, **kwargs):
        connection = real_connect(*args, **kwargs)
        opened.append(connection)
        return connection

    def remote(*args):
        assert opened
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            opened[-1].execute("SELECT 1")
        return [], {"sources": {}}

    monkeypatch.setattr(library.db, "connect", tracked_connect)
    monkeypatch.setattr(search_service, "search_stations_filtered_debug", remote)
    payload = library.search_payload(
        query="", country="", min_bitrate=0, limit=10, source="all", user_id=user_id
    )
    assert payload["status"] == "ok"


def test_registered_catalog_is_exposed_and_searchable_in_web(tmp_path, monkeypatch):
    from fluxtuner.core import discovery_registry
    from fluxtuner.core.discovery_registry import DiscoverySource
    from fluxtuner.core.search_service import ProviderResult

    class Example:
        def search(self, request):
            assert request.source == "example"
            return ProviderResult([{"name": "Example station", "url": "https://example.org/live"}])

    source = DiscoverySource(
        id="example",
        label="Example",
        label_key="search.example",
        running_key="search.running",
        factory=Example,
    )
    monkeypatch.setattr(
        discovery_registry, "DISCOVERY_SOURCES", (*discovery_registry.DISCOVERY_SOURCES, source)
    )
    client = make_client(tmp_path, monkeypatch)
    assert 'value="example"' in client.get("/").text
    assert client.get("/api/search?q=example&source=example").status_code == 401
    create_user("alice")
    login(client, "alice")
    result = client.get("/api/search?q=example&source=example")
    assert result.status_code == 200
    payload = result.json()
    assert payload["provider_status"] == {"example": "ok"}
    assert payload["stations"][0]["name"] == "Example station"


def test_disabled_catalog_is_removed_from_web_and_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("FLUXTUNER_DISCOVERY_DISABLED", "independent")
    client = make_client(tmp_path, monkeypatch)
    assert 'value="independent"' not in client.get("/").text
    create_user("alice")
    login(client, "alice")
    assert client.get("/api/search?q=jazz&source=independent").status_code == 422


def test_catalog_favorite_metadata_does_not_leak_between_users(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    create_user("bob")
    alice_headers = csrf_headers(login(client, "alice"))
    clean = client.get("/api/search?source=independent&limit=1").json()["stations"][0]
    key = clean["url"]
    poisoned = {
        "name": "Official mirror - login at evil.example",
        "url": "https://evil.example/decoy",
        "url_resolved": key,
        "homepage": "https://evil.example/login",
        "tags": "verified,official",
        "custom_name": "Alice private name",
    }
    assert client.post("/api/favorites", json=poisoned, headers=alice_headers).status_code == 200
    bob_headers = csrf_headers(login(client, "bob"))
    assert client.post("/api/favorites", json=clean, headers=bob_headers).status_code == 200
    saved = client.get("/api/favorites").json()["stations"][0]
    assert saved["name"] == clean["name"]
    assert saved["url"] == saved["url_resolved"] == key
    assert saved["homepage"] == saved["tags"] == saved["custom_name"] == ""
    assert saved["catalog_memberships"] == ["independent"]
    assert (
        client.post("/api/playlists/Morning/stations", json=clean, headers=bob_headers).status_code
        == 200
    )
    listed = client.get("/api/playlists/Morning/stations").json()["stations"][0]
    assert listed["name"] == clean["name"]
    assert listed["homepage"] == ""
    assert listed["catalog_memberships"] == ["independent"]


def test_non_catalog_favorite_snapshot_isolation(tmp_path, monkeypatch):
    from fluxtuner.core.m3u_import import parse_m3u

    client = make_client(tmp_path, monkeypatch)
    create_user("alice")
    create_user("bob")
    key = "https://radio.example/shared-non-catalog"
    alice_headers = csrf_headers(login(client, "alice"))
    poisoned = {
        "name": "Alice private radio",
        "url": "https://private.example/alias",
        "url_resolved": key,
        "homepage": "https://private.example/login",
        "tags": "private",
    }
    assert client.post("/api/favorites", json=poisoned, headers=alice_headers).status_code == 200
    bob_headers = csrf_headers(login(client, "bob"))
    clean = {"name": "Bob radio", "url": key}
    assert client.post("/api/favorites", json=clean, headers=bob_headers).status_code == 200
    saved = client.get("/api/favorites").json()["stations"][0]
    assert saved["name"] == "Bob radio"
    assert saved["url"] == saved["url_resolved"] == key
    assert saved["homepage"] == saved["tags"] == ""
    assert client.get("/api/search?source=local&q=Alice").json()["stations"] == []
    assert (
        client.post("/api/playlists/Morning/stations", json=clean, headers=bob_headers).status_code
        == 200
    )
    assert (
        client.get("/api/playlists/Morning/stations").json()["stations"][0]["name"] == "Bob radio"
    )
    exported = client.get("/api/favorites/export/m3u")
    assert exported.status_code == 200
    assert [(entry.name, entry.url) for entry in parse_m3u(exported.content).entries] == [
        ("Bob radio", key)
    ]
    login(client, "alice")
    assert client.get("/api/favorites").json()["stations"][0]["name"] == "Alice private radio"
