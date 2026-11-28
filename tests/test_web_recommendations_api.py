# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Web recommendation authorization, CSRF and acceptance contracts."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluxtuner.core import db, share_service
from fluxtuner.web import auth
from fluxtuner.web.app import create_app
from fluxtuner.web.security import CSRF_HEADER_NAME

PASSWORD = "correct horse battery staple"
STREAM = "https://radio.example/one"


def _client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(db, "DB_FILE", tmp_path / "shares.db")
    monkeypatch.setenv("FLUXTUNER_WEB_SECURE_COOKIES", "false")
    db.init_db()
    with db.connect() as conn:
        for username in ("alice", "bob", "charlie"):
            identifier = db.get_or_create_user(
                conn, username, password_hash=auth.hash_password(PASSWORD)
            )
            profile = db.ensure_default_profile(conn, user_id=identifier)
            if username == "alice":
                db.add_favorite_record(
                    conn, {"name": "Radio One", "url": STREAM}, profile_id=profile
                )
        conn.commit()
    return TestClient(create_app())


def _login(client: TestClient, username: str) -> dict[str, str]:
    result = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert result.status_code == 200
    return {CSRF_HEADER_NAME: str(result.json()["csrf_token"])}


def _send(client: TestClient, headers: dict[str, str]) -> int:
    response = client.post(
        "/api/recommendations",
        json={"recipient_username": "bob", "kind": "station", "station_key": STREAM},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return int(response.json()["id"])


def test_recommendation_endpoints_require_authentication(tmp_path, monkeypatch) -> None:
    client = _client(tmp_path, monkeypatch)
    for method, url in (
        ("get", "/api/recommendations"),
        ("post", "/api/recommendations"),
        ("post", "/api/recommendations/1/accept"),
        ("post", "/api/recommendations/1/reject"),
    ):
        body = (
            {"recipient_username": "bob", "kind": "station", "station_key": STREAM}
            if url == "/api/recommendations" and method == "post"
            else None
        )
        assert client.request(method, url, json=body).status_code == 401


def test_send_list_and_accept_are_scoped(tmp_path, monkeypatch) -> None:
    client = _client(tmp_path, monkeypatch)
    alice_csrf = _login(client, "alice")
    identifier = _send(client, alice_csrf)
    sent = client.get("/api/recommendations?direction=sent")
    assert sent.status_code == 200
    assert [entry["id"] for entry in sent.json()["recommendations"]] == [identifier]
    assert "snapshot_json" not in sent.text

    assert client.post("/api/auth/logout", headers=alice_csrf).status_code == 200
    charlie_csrf = _login(client, "charlie")
    assert client.get("/api/recommendations").json() == {"recommendations": []}
    denied = client.post(f"/api/recommendations/{identifier}/accept", headers=charlie_csrf)
    assert denied.status_code == 409
    assert denied.json()["detail"] == "Recommendation unavailable."

    assert client.post("/api/auth/logout", headers=charlie_csrf).status_code == 200
    bob_csrf = _login(client, "bob")
    inbox = client.get("/api/recommendations")
    assert inbox.status_code == 200
    assert inbox.json()["recommendations"][0]["counterpart_username"] == "alice"
    assert client.post(f"/api/recommendations/{identifier}/accept").status_code == 403
    accepted = client.post(f"/api/recommendations/{identifier}/accept", headers=bob_csrf)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "accepted"
    assert (
        client.post(f"/api/recommendations/{identifier}/accept", headers=bob_csrf).status_code
        == 409
    )
    with db.connect() as conn:
        share = conn.execute(
            "SELECT status, snapshot_json FROM playlist_shares WHERE id = ?", (identifier,)
        ).fetchone()
        assert share["status"] == "accepted"
        assert share["snapshot_json"] is None


def test_mutations_require_csrf_and_validate_inputs(tmp_path, monkeypatch) -> None:
    client = _client(tmp_path, monkeypatch)
    headers = _login(client, "alice")
    selection = {"recipient_username": "bob", "kind": "station", "station_key": STREAM}
    assert client.post("/api/recommendations", json=selection).status_code == 403
    assert (
        client.post(
            "/api/recommendations", json={**selection, "sender_user_id": 999}, headers=headers
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/recommendations",
            json={"recipient_username": "bob", "kind": "station"},
            headers=headers,
        ).status_code
        == 400
    )
    identifier = _send(client, headers)
    assert client.post(f"/api/recommendations/{identifier}/reject").status_code == 403


def test_unknown_recipient_and_duplicate_hide_details(tmp_path, monkeypatch) -> None:
    client = _client(tmp_path, monkeypatch)
    headers = _login(client, "alice")
    missing = client.post(
        "/api/recommendations",
        json={"recipient_username": "unknown", "kind": "station", "station_key": STREAM},
        headers=headers,
    )
    assert missing.status_code == 409
    assert missing.json()["detail"] == "Recommendation could not be sent."
    _send(client, headers)
    duplicate = client.post(
        "/api/recommendations",
        json={"recipient_username": "bob", "kind": "station", "station_key": STREAM},
        headers=headers,
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == missing.json()["detail"]


def test_rejection_does_not_import_station(tmp_path, monkeypatch) -> None:
    client = _client(tmp_path, monkeypatch)
    alice_csrf = _login(client, "alice")
    identifier = _send(client, alice_csrf)
    assert client.post("/api/auth/logout", headers=alice_csrf).status_code == 200
    bob_csrf = _login(client, "bob")
    result = client.post(f"/api/recommendations/{identifier}/reject", headers=bob_csrf)
    assert result.status_code == 200
    assert result.json() == {"id": identifier, "status": "rejected"}


@pytest.mark.parametrize(
    "source_name, requested_name",
    [("a/b", None), (".", None), ("..", None), ("...", None), ("....", None), ("Morning", "..")],
)
def test_accept_rejects_unroutable_playlist_atomically(
    tmp_path, monkeypatch, source_name, requested_name
):
    client = _client(tmp_path, monkeypatch)
    with db.connect() as conn:
        alice = db.get_user_by_username(conn, "alice")
        bob = db.get_user_by_username(conn, "bob")
        ap = db.ensure_default_profile(conn, user_id=alice["id"])
        bp = db.ensure_default_profile(conn, user_id=bob["id"])
        assert db.create_playlist_record(conn, source_name, profile_id=ap)
        assert db.add_station_to_playlist_record(
            conn, source_name, {"name": "Radio One", "url": STREAM}, profile_id=ap
        )
        conn.commit()
    headers = _login(client, "alice")
    sent = client.post(
        "/api/recommendations",
        json={"recipient_username": "bob", "kind": "playlist", "playlist_name": source_name},
        headers=headers,
    )
    if source_name != "Morning":
        assert sent.status_code == 422, sent.text
        assert "slashes" in sent.json()["detail"]
        with db.connect() as conn:
            assert conn.execute("SELECT count(*) FROM playlist_shares").fetchone()[0] == 0
            identifier = share_service.create_share(
                conn,
                sender_user_id=alice["id"],
                recipient_username="bob",
                source_profile_id=ap,
                kind="playlist",
                playlist_name=source_name,
            )
    else:
        assert sent.status_code == 201, sent.text
        identifier = sent.json()["id"]
    path = f"/api/recommendations/{identifier}/accept"
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    headers = _login(client, "charlie")
    payload = {"destination_playlist_name": requested_name}
    assert client.post(path, headers=headers, json=payload).status_code == 409
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    headers = _login(client, "bob")
    rejected = client.post(path, headers=headers, json=payload)
    assert rejected.status_code == 422, rejected.text
    assert "slashes" in rejected.json()["detail"]
    with db.connect() as conn:
        assert db.list_playlists(conn, profile_id=bp) == []
        assert db.list_favorites(conn, profile_id=bp) == []
        assert conn.execute("SELECT status FROM playlist_shares").fetchone()[0] == "pending"
    recovered = client.post(path, headers=headers, json={"destination_playlist_name": "Recovered"})
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["playlist_name"] == "Recovered"
