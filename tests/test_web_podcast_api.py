# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
from __future__ import annotations

from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from threading import Event, Thread

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluxtuner.core import db, podcast_store
from fluxtuner.core.podcast_rss import PodcastEpisode, PodcastFeed
from fluxtuner.network import podcast_discovery
from fluxtuner.network.podcast_feed import PodcastSnapshot
from fluxtuner.web import auth, podcast_admission, podcast_service
from fluxtuner.web.routes.podcasts import router
from fluxtuner.web.security import (
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    csrf_token_for_session_token,
)

ROOT = "/api/podcasts"
FEED = "https://feeds.example/rss"
AUDIO = "https://media.example/audio.mp3"
SNAPSHOT = PodcastSnapshot(
    FEED,
    PodcastFeed(
        "Podcast [literal]",
        (PodcastEpisode("id", "id", "Episode [literal]", AUDIO, "audio/mpeg", None, 100),),
        0,
    ),
    '"v1"',
    None,
)


def client_for(cookie=None):
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    if cookie:
        client.cookies.set(SESSION_COOKIE_NAME, cookie)
        client.headers[CSRF_HEADER_NAME] = csrf_token_for_session_token(cookie)
    return client


@pytest.fixture
def api(tmp_path, monkeypatch):
    path = tmp_path / "podcasts.db"
    monkeypatch.setattr(db, "DB_FILE", path)
    db.init_db(path)
    with closing(db.connect()) as conn, conn:
        user = db.get_or_create_user(conn, "pod-api")
        profile = db.get_or_create_profile(conn, "default", user_id=user)
        db.get_or_create_profile(conn, "second", user_id=user)
        outsider = db.get_or_create_user(conn, "pod-outsider")
        db.get_or_create_profile(conn, "default", user_id=outsider)
        cookies = (
            auth.create_session(conn, user),
            auth.create_session(conn, user),
            auth.create_session(conn, outsider),
        )
    calls = []

    def fetch(url, **kwargs):
        calls.append((url, kwargs))
        return replace(SNAPSHOT, feed_url=url)

    monkeypatch.setattr(podcast_service, "fetch_podcast_feed", fetch)
    monkeypatch.setattr(podcast_service, "probe_podcast_media", lambda url: calls.append((url, {})))
    return client_for(cookies[0]), client_for(cookies[1]), client_for(cookies[2]), profile, calls


def subscribe(client):
    response = client.post(ROOT + "/preview", json={"url": FEED})
    assert response.status_code == 200, response.text
    result = client.post(ROOT + "/subscriptions", json={"receipt": response.json()["receipt"]})
    assert result.status_code == 200, result.text
    sub = result.json()["id"]
    episode = client.get(f"{ROOT}/subscriptions/{sub}/episodes").json()["episodes"][0]["id"]
    return sub, episode


def test_preview_exact_snapshot_and_one_use(api):
    client, second, foreign, _, calls = api
    result = client.post(ROOT + "/preview", json={"url": FEED}).json()
    assert result["title"] == SNAPSHOT.feed.title
    assert FEED not in str(result) and AUDIO not in str(result)
    payload = {"receipt": result["receipt"]}
    for other, suffix in ((second, ""), (foreign, ""), (client, "?profile=second")):
        assert other.post(ROOT + "/subscriptions" + suffix, json=payload).status_code == 409
    assert client.post(ROOT + "/subscriptions", json={**payload, "snapshot": {}}).status_code == 400
    followed = client.post(ROOT + "/subscriptions", json=payload)
    assert followed.status_code == 200
    assert client.post(ROOT + "/subscriptions", json=payload).status_code == 409
    assert len(calls) == 1
    sub = followed.json()["id"]
    assert foreign.get(f"{ROOT}/subscriptions/{sub}/episodes").status_code == 404
    assert (
        client.get(ROOT + "/subscriptions").json()["subscriptions"][0]["title"] == result["title"]
    )


def test_body_auth_and_csrf_before_network(api):
    client, _, _, _, calls = api
    assert client_for().get(ROOT + "/subscriptions").status_code == 401
    assert (
        client.post(
            ROOT + "/preview", json={"url": FEED}, headers={CSRF_HEADER_NAME: "bad"}
        ).status_code
        == 403
    )
    headers = {"Content-Type": "application/json"}
    for raw, status in (
        (b'{"url":"a","url":"b"}', 400),
        (b'{"url":NaN}', 400),
        (b'{"url":"' + b"x" * 8192 + b'"}', 413),
        (b'{"url":"http://example.org"}', 400),
        (b'{"url":"https://user:pass@example.org"}', 400),
    ):
        assert client.post(ROOT + "/preview", content=raw, headers=headers).status_code == status
    assert client.post(ROOT + "/preview", data={"url": FEED}).status_code == 415
    assert not calls


def test_play_event_and_active_guards(api):
    client, second, foreign, profile, calls = api
    sub, episode = subscribe(client)
    play = f"{ROOT}/episodes/{episode}/play"
    assert foreign.post(play, json={"restart": False}).status_code == 404
    assert client.post(play, json={"restart": 1}).status_code == 400
    assert client.post(play, json={"restart": False, "url": AUDIO}).status_code == 400
    reply = client.post(play, json={"restart": False})
    assert reply.status_code == 200, reply.text
    token = reply.json()["token"]
    assert reply.json()["url"] == AUDIO and calls[-1][0] == AUDIO
    event = f"{ROOT}/playback/{token}/events"
    sample = {"kind": "ready", "sequence": 1, "position": 10, "duration": 100, "seekable": True}
    assert second.post(event, json=sample).status_code == 409
    assert foreign.post(event, json=sample).status_code == 409
    assert client.post(event, json={**sample, "position": True}).status_code == 400
    assert client.post(event, json={**sample, "sequence": 2}).status_code == 409
    assert client.post(event, json=sample).status_code == 200
    assert client.post(event, json=sample).json()["replayed"] is True
    assert (
        client.request(
            "DELETE", f"{ROOT}/subscriptions/{sub}", json={"confirmed": True}
        ).status_code
        == 409
    )
    assert (
        client.post(f"{ROOT}/episodes/{episode}/listened", json={"listened": True}).status_code
        == 409
    )
    assert (
        client.post(event, json={**sample, "kind": "stop", "sequence": 2, "position": 30}).json()[
            "closed"
        ]
        is True
    )
    with closing(db.connect()) as conn:
        row = conn.execute(
            "SELECT position_seconds,session_id FROM podcast_progress WHERE profile_id=?",
            (profile,),
        ).fetchone()
        assert tuple(row) == (30, None)
    assert (
        client.post(f"{ROOT}/episodes/{episode}/listened", json={"listened": True}).status_code
        == 200
    )
    assert (
        client.request(
            "DELETE", f"{ROOT}/subscriptions/{sub}", json={"confirmed": False}
        ).status_code
        == 400
    )
    assert (
        client.request(
            "DELETE", f"{ROOT}/subscriptions/{sub}", json={"confirmed": True}
        ).status_code
        == 200
    )


def test_refresh_304_and_stale_revision(api, monkeypatch):
    client, _, _, profile, _ = api
    sub, _ = subscribe(client)
    route = f"{ROOT}/subscriptions/{sub}/refresh"

    def unchanged(url, **kwargs):
        assert url == FEED and kwargs["etag"] == '"v1"'
        return PodcastSnapshot(FEED, None)

    monkeypatch.setattr(podcast_service, "fetch_podcast_feed", unchanged)
    result = client.post(route, json={})
    assert result.json() == {"id": sub, "revision": 2, "not_modified": True}

    def concurrent(url, **kwargs):
        with closing(db.connect()) as conn, conn:
            podcast_store.refresh(conn, profile, sub, 2, replace(SNAPSHOT, etag='"v2"'))
        return PodcastSnapshot(FEED, None)

    monkeypatch.setattr(podcast_service, "fetch_podcast_feed", concurrent)
    assert client.post(route, json={}).status_code == 409
    assert client.get(ROOT + "/subscriptions").json()["subscriptions"][0]["revision"] == 3


def test_revoked_after_network_does_not_commit(api, monkeypatch):
    client, _, _, _, _ = api

    def fetch(url):
        with closing(db.connect()) as conn, conn:
            conn.execute("UPDATE web_sessions SET revoked_at=?", (auth.utc_now().isoformat(),))
        return replace(SNAPSHOT, feed_url=url)

    monkeypatch.setattr(podcast_service, "fetch_podcast_feed", fetch)
    assert client.post(ROOT + "/preview", json={"url": FEED}).status_code == 401
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT count(*) FROM web_podcast_previews").fetchone()[0] == 0


def test_preview_expiry_and_network_error_are_safe(api, monkeypatch):
    client, _, _, _, _ = api
    token = client.post(ROOT + "/preview", json={"url": FEED}).json()["receipt"]
    with closing(db.connect()) as conn, conn:
        conn.execute(
            "UPDATE web_podcast_previews SET created_at=created_at-901, expires_at=expires_at-901"
        )
    assert client.post(ROOT + "/subscriptions", json={"receipt": token}).status_code == 409

    def fail(url):
        raise ValueError("private secret https://secret.example/?token=hidden")

    monkeypatch.setattr(podcast_service, "fetch_podcast_feed", fail)
    result = client.post(ROOT + "/preview", json={"url": FEED})
    assert result.status_code == 502 and "secret" not in result.text


def test_limits_are_shared_and_reject_without_io(api, monkeypatch):
    client, second, foreign, _, calls = api
    monkeypatch.setattr(podcast_admission, "USER_LIMIT", 2)
    monkeypatch.setattr(podcast_admission, "INSTANCE_LIMIT", 3)
    assert client.post(ROOT + "/preview", json={"url": FEED}).status_code == 200
    assert second.post(ROOT + "/preview", json={"url": FEED}).status_code == 200
    assert client.post(ROOT + "/preview", json={"url": FEED}).status_code == 429
    assert foreign.post(ROOT + "/preview", json={"url": FEED}).status_code == 200
    assert foreign.post(ROOT + "/preview", json={"url": FEED}).status_code == 429
    assert len(calls) == 3


def test_physical_permit_is_held_until_worker_exits(api, monkeypatch):
    client, second, foreign, _, _ = api
    entered = [Event(), Event()]
    release = Event()
    results = []

    def fetch(url):
        index = 0 if url.endswith("/1") else 1
        entered[index].set()
        assert release.wait(5)
        return replace(SNAPSHOT, feed_url=url)

    monkeypatch.setattr(podcast_service, "fetch_podcast_feed", fetch)
    threads = [
        Thread(
            target=lambda c=c, n=n: results.append(
                c.post(ROOT + "/preview", json={"url": f"{FEED}/{n}"}).status_code
            )
        )
        for n, c in ((1, client), (2, foreign))
    ]
    try:
        for thread in threads:
            thread.start()
        assert all(flag.wait(5) for flag in entered)
        assert second.post(ROOT + "/preview", json={"url": FEED}).status_code == 429
    finally:
        release.set()
        for thread in threads:
            thread.join(10)
    assert sorted(results) == [200, 200]


def test_maintenance_cleans_expired_receipts_and_sessions(api):
    from fluxtuner.web import maintenance

    client, _, _, _, _ = api
    _, episode = subscribe(client)
    assert (
        client.post(f"{ROOT}/episodes/{episode}/play", json={"restart": False}).status_code == 200
    )
    assert client.post(ROOT + "/preview", json={"url": FEED + "/other"}).status_code == 200
    maintenance.run_auth_maintenance(now=auth.utc_now() + timedelta(seconds=1900))
    with closing(db.connect()) as conn:
        for table in ("web_podcast_sessions", "web_podcast_previews", "web_podcast_network_limits"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
        assert conn.execute("SELECT session_id FROM podcast_progress").fetchone()[0] is None


def test_podcast_routes_registered_in_product_app():
    from fluxtuner.web.app import create_app

    app = create_app()
    paths = app.openapi()["paths"]
    expected = {
        "/subscriptions": {"get", "post"},
        "/subscriptions/{subscription_id}/episodes": {"get"},
        "/preview": {"post"},
        "/discovery/providers": {"get"},
        "/discovery/search": {"post"},
        "/subscriptions/{subscription_id}/refresh": {"post"},
        "/subscriptions/{subscription_id}": {"delete"},
        "/episodes/{episode_id}/listened": {"post"},
        "/episodes/{episode_id}/play": {"post"},
        "/playback/{token}/events": {"post"},
    }
    for suffix, methods in expected.items():
        assert methods <= paths.get(ROOT + suffix, {}).keys(), (suffix, methods)


def test_pagination_does_not_change_native_list_contract(api):
    client, _, _, profile, _ = api
    sub, _ = subscribe(client)
    with closing(db.connect()) as conn, conn:
        extra = replace(SNAPSHOT.feed.episodes[0], identity="extra", guid="extra")
        podcast_store.refresh(
            conn,
            profile,
            sub,
            1,
            replace(
                SNAPSHOT, feed=replace(SNAPSHOT.feed, episodes=(*SNAPSHOT.feed.episodes, extra))
            ),
        )
        native = podcast_store.list_episodes(conn, profile, sub)
        assert len(native) == 2
    page = client.get(f"{ROOT}/subscriptions/{sub}/episodes?limit=1").json()
    second = client.get(f"{ROOT}/subscriptions/{sub}/episodes?limit=1&offset=1").json()
    assert page["next_offset"] == 1 and second["next_offset"] is None
    assert [page["episodes"][0]["id"], second["episodes"][0]["id"]] == [row["id"] for row in native]
    assert client.get(f"{ROOT}/subscriptions/{sub}/episodes?limit=201").status_code == 422


def test_protected_feed_boundary_rejects_loopback(api, monkeypatch):
    from fluxtuner.network.podcast_feed import fetch_podcast_feed

    client, _, _, _, _ = api
    monkeypatch.setattr(podcast_service, "fetch_podcast_feed", fetch_podcast_feed)
    response = client.post(ROOT + "/preview", json={"url": "https://127.0.0.1/rss"})
    assert response.status_code == 502
    assert "127.0.0.1" not in response.text


def test_unfollow_during_refresh_does_not_resurrect_subscription(api, monkeypatch):
    client, _, _, profile, _ = api
    sub, _ = subscribe(client)

    def fetch(url, **kwargs):
        with closing(db.connect()) as conn, conn:
            assert podcast_store.unfollow(conn, profile, sub)
        return replace(SNAPSHOT, feed_url=url)

    monkeypatch.setattr(podcast_service, "fetch_podcast_feed", fetch)
    response = client.post(f"{ROOT}/subscriptions/{sub}/refresh", json={})
    assert response.status_code == 404
    assert client.get(ROOT + "/subscriptions").json()["subscriptions"] == []


def test_cancelled_await_does_not_release_physical_worker(api, monkeypatch):
    import asyncio

    from fluxtuner.web.routes.podcasts import _invoke

    client, _, _, _, _ = api
    cookie = client.cookies.get(SESSION_COOKIE_NAME)
    with closing(db.connect()) as conn:
        user = auth.get_session_user(conn, cookie)
    access = podcast_service.Access(user["id"], cookie, None)
    entered, release, completed = Event(), Event(), Event()

    def fetch(url):
        entered.set()
        assert release.wait(5)
        return replace(SNAPSHOT, feed_url=url)

    real_preview = podcast_service.preview
    worker_results = []

    def worker():
        try:
            result = real_preview(access, FEED)
            worker_results.append(result)
            return result
        finally:
            completed.set()

    monkeypatch.setattr(podcast_service, "fetch_podcast_feed", fetch)

    async def scenario():
        task = asyncio.create_task(_invoke(worker))
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            assert task.cancel()
            # AnyIO may propagate native cancellation immediately or defer it
            # until the synchronous worker exits. Do not wait for cancellation
            # before releasing the worker: that would exhaust its watchdog.
            await asyncio.wait({task}, timeout=0.1)
            if task.done():
                assert task.cancelled()
            assert not completed.is_set(), "Worker exited before the permit check."
            with (
                podcast_admission.physical_slot(),
                pytest.raises(podcast_admission.AdmissionDenied),
                podcast_admission.physical_slot(),
            ):
                pytest.fail("Physical permit was released prematurely.")
            assert not completed.is_set(), "Worker exited during the permit check."
        finally:
            release.set()
            assert await asyncio.to_thread(completed.wait, 5)
        done, _ = await asyncio.wait({task}, timeout=5)
        assert task in done, "Cancellation did not finish after worker exit."
        with pytest.raises(asyncio.CancelledError):
            task.result()
        # Cancellation must not hide a worker exception or leak a permit.
        assert len(worker_results) == 1
        assert worker_results[0]["title"] == SNAPSHOT.feed.title
        with podcast_admission.physical_slot(), podcast_admission.physical_slot():
            pass

    asyncio.run(scenario())


DISCOVERY_BODY = {"provider": "apple", "query": "linux", "country": "ES", "limit": 20}
DISCOVERY_PATH = ROOT + "/discovery/search"
DISCOVERY_ENV = "FLUXTUNER_PODCAST_DISCOVERY_APPLE"


@pytest.fixture
def catalog(monkeypatch):
    monkeypatch.setenv(DISCOVERY_ENV, "1")
    requests = []

    class Provider:
        provider_id = "apple"

        def fetch(self, request):
            requests.append(request)
            return (podcast_discovery.CatalogRow("Example", "Author", FEED),)

    monkeypatch.setattr(podcast_discovery, "ApplePodcastProvider", Provider)
    return requests


def test_catalog_disabled_by_default(api, monkeypatch):
    client, _, _, _, calls = api
    monkeypatch.delenv(DISCOVERY_ENV, raising=False)

    def unexpected():
        pytest.fail("Disabled catalog must not construct a provider.")

    monkeypatch.setattr(podcast_discovery, "ApplePodcastProvider", unexpected)
    assert client.get(ROOT + "/discovery/providers").json() == {"providers": []}
    assert client.post(DISCOVERY_PATH, json=DISCOVERY_BODY).json() == {
        "hits": [],
        "status": "disabled",
        "filtered_count": 0,
    }
    assert not calls
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT count(*) FROM web_podcast_network_limits").fetchone()[0] == 0


def test_catalog_search_normalized_and_no_rss_mutation(api, catalog):
    client, _, _, _, calls = api
    assert client.get(ROOT + "/discovery/providers").json() == {"providers": ["apple"]}
    response = client.post(DISCOVERY_PATH, json=DISCOVERY_BODY)
    assert response.status_code == 200
    assert response.json() == {
        "hits": [{"provider": "apple", "title": "Example", "author": "Author", "feed_url": FEED}],
        "status": "ok",
        "filtered_count": 0,
    }
    assert catalog == [podcast_discovery.SearchRequest("linux", "ES")]
    assert not calls
    assert client.get(ROOT + "/subscriptions").json()["subscriptions"] == []
    with closing(db.connect()) as conn:
        for table in ("web_podcast_previews", "podcast_progress"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


@pytest.mark.parametrize(
    "change",
    [
        {"provider": "https://evil.example"},
        {"provider": "fyyd"},
        {"query": "x"},
        {"query": 42},
        {"country": "ESP"},
        {"country": 42},
        {"limit": True},
        {"limit": 21},
        {"limit": 0},
        {"url": "https://evil.example"},
    ],
)
def test_catalog_invalid_request_no_io(api, catalog, change):
    client, _, _, _, calls = api
    assert client.post(DISCOVERY_PATH, json={**DISCOVERY_BODY, **change}).status_code == 400
    assert not catalog and not calls
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT count(*) FROM web_podcast_network_limits").fetchone()[0] == 0


def test_catalog_auth_csrf_and_profile(api, catalog):
    client, _, _, _, _ = api
    assert client_for().get(ROOT + "/discovery/providers").status_code == 401
    assert client_for().post(DISCOVERY_PATH, json=DISCOVERY_BODY).status_code == 401
    assert (
        client.post(
            DISCOVERY_PATH, json=DISCOVERY_BODY, headers={CSRF_HEADER_NAME: "bad"}
        ).status_code
        == 403
    )
    response = client.post(DISCOVERY_PATH + "?profile=missing", json=DISCOVERY_BODY)
    assert response.status_code == 404
    assert not catalog


def test_catalog_spacing_shared_and_reversal(api, catalog, monkeypatch):
    client, second, foreign, _, _ = api
    clock = [auth.utc_now()]
    monkeypatch.setattr(auth, "utc_now", lambda: clock[0])
    assert client.post(DISCOVERY_PATH, json=DISCOVERY_BODY).status_code == 200
    clock[0] += timedelta(seconds=5)
    assert second.post(DISCOVERY_PATH, json=DISCOVERY_BODY).status_code == 429
    clock[0] -= timedelta(seconds=6)
    assert foreign.post(DISCOVERY_PATH, json=DISCOVERY_BODY).status_code == 429
    clock[0] += timedelta(seconds=7)
    assert foreign.post(DISCOVERY_PATH, json=DISCOVERY_BODY).status_code == 200
    assert len(catalog) == 2
    with closing(db.connect()) as conn:
        assert (
            conn.execute(
                "SELECT attempts FROM web_podcast_network_limits WHERE scope='instance'"
            ).fetchone()[0]
            == 2
        )


def test_catalog_general_quota_and_atomicity(api, catalog, monkeypatch):
    client, _, foreign, _, calls = api
    clock = [auth.utc_now()]
    monkeypatch.setattr(auth, "utc_now", lambda: clock[0])
    monkeypatch.setattr(podcast_admission, "USER_LIMIT", 1)
    assert client.post(ROOT + "/preview", json={"url": FEED}).status_code == 200
    assert client.post(DISCOVERY_PATH, json=DISCOVERY_BODY).status_code == 429
    assert foreign.post(DISCOVERY_PATH, json=DISCOVERY_BODY).status_code == 200
    assert len(catalog) == len(calls) == 1


def test_catalog_revocation_after_io(api, catalog, monkeypatch):
    client, _, _, _, _ = api

    def search(request, provider):
        with closing(db.connect()) as conn, conn:
            conn.execute("UPDATE web_sessions SET revoked_at=?", (auth.utc_now().isoformat(),))
        return podcast_discovery.SearchResult((), podcast_discovery.SearchStatus.OK)

    monkeypatch.setattr(podcast_discovery, "search_podcasts", search)
    assert client.post(DISCOVERY_PATH, json=DISCOVERY_BODY).status_code == 401


def test_catalog_provider_error_is_not_empty_success(api, catalog, monkeypatch):
    client, _, _, _, _ = api

    def search(request, provider):
        return podcast_discovery.SearchResult((), podcast_discovery.SearchStatus.RATE_LIMITED)

    monkeypatch.setattr(podcast_discovery, "search_podcasts", search)
    result = client.post(DISCOVERY_PATH, json=DISCOVERY_BODY)
    assert result.status_code == 200
    assert result.json() == {"hits": [], "status": "rate_limited", "filtered_count": 0}


def test_catalog_maintenance_preserves_live_spacing(api, catalog, monkeypatch):
    from fluxtuner.web import maintenance

    client, _, _, _, _ = api
    clock = [auth.utc_now()]
    monkeypatch.setattr(auth, "utc_now", lambda: clock[0])
    assert client.post(DISCOVERY_PATH, json=DISCOVERY_BODY).status_code == 200
    clock[0] += timedelta(seconds=5)
    maintenance.run_auth_maintenance(now=clock[0])
    assert client.post(DISCOVERY_PATH, json=DISCOVERY_BODY).status_code == 429
    clock[0] += timedelta(seconds=60)
    maintenance.run_auth_maintenance(now=clock[0])
    with closing(db.connect()) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM web_podcast_network_limits WHERE scope='catalog:apple'"
            ).fetchone()[0]
            == 0
        )
    assert client.post(DISCOVERY_PATH, json=DISCOVERY_BODY).status_code == 200


def test_catalog_concurrent_workers_share_spacing(api, catalog, monkeypatch):
    client, _, foreign, _, _ = api
    now = auth.utc_now()
    monkeypatch.setattr(auth, "utc_now", lambda: now)
    entered, release = Event(), Event()
    results = []

    def search(request, provider):
        entered.set()
        assert release.wait(5)
        return podcast_discovery.SearchResult((), podcast_discovery.SearchStatus.OK)

    # Admission is committed before the network call, even on another connection.
    monkeypatch.setattr(podcast_discovery, "search_podcasts", search)
    thread = Thread(
        target=lambda: results.append(client.post(DISCOVERY_PATH, json=DISCOVERY_BODY).status_code)
    )
    try:
        thread.start()
        assert entered.wait(5)
        assert foreign.post(DISCOVERY_PATH, json=DISCOVERY_BODY).status_code == 429
    finally:
        release.set()
        thread.join(10)
    assert results == [200]
