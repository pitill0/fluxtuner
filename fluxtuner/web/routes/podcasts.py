# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Bounded, authenticated podcast API. No audio proxy or browser-supplied snapshot."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Annotated, Any, TypeVar

from fastapi import APIRouter, HTTPException, Path, Query, Request
from starlette.concurrency import run_in_threadpool

from fluxtuner.web import guards, podcast_admission, podcast_playback
from fluxtuner.web import podcast_service as service
from fluxtuner.web.security import SESSION_COOKIE_NAME

router = APIRouter(prefix="/api/podcasts")
_ID = Annotated[int, Path(ge=1, le=2**53 - 1)]
_T = TypeVar("_T")
MAX_BODY_BYTES = 8192
_SAFE_CONFLICTS = frozenset(
    {
        "Stop podcast playback first.",
        "Podcast preview was superseded.",
        "Invalid or expired podcast preview.",
        "Podcast is already followed.",
        "Stale or mismatched podcast refresh.",
        "Stale podcast refresh.",
        "Podcast session unavailable.",
        "Podcast session expired.",
        "Podcast session was replaced.",
        "Podcast event out of sequence.",
        "Podcast seek unavailable.",
        "Podcast seek was superseded.",
        "Podcast seek result pending.",
        "Playback request superseded.",
        "Podcast episode is unavailable.",
        "Podcast preview exceeds the storage limit.",
    }
)
_NOT_FOUND = frozenset(
    {
        "Podcast subscription unavailable for this profile.",
        "Podcast episode unavailable for this profile.",
    }
)


def _access(request: Request, profile: str | None, *, mutation: bool = True) -> service.Access:
    user = guards.require_authenticated_user(
        request, auth_required_detail="Authentication required."
    )
    if mutation:
        guards.require_csrf(request, csrf_error_detail="CSRF token is missing or invalid.")
    cookie = request.cookies.get(SESSION_COOKIE_NAME)
    if not cookie:
        raise HTTPException(401, "Authentication required.")
    return service.Access(int(user["id"]), cookie, profile)


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key.")
        result[key] = value
    return result


def _bad_constant(value: str) -> None:
    raise ValueError("Invalid JSON number.")


async def _body(request: Request, fields: set[str] | None = None) -> dict[str, Any]:
    if (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        != "application/json"
    ):
        raise HTTPException(415, "Expected a JSON request.")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_BODY_BYTES:
            raise HTTPException(413, "Podcast request exceeds 8 KiB.")
        raw.extend(chunk)
    try:
        body = json.loads(raw, object_pairs_hook=_pairs, parse_constant=_bad_constant)
    except (ValueError, RecursionError):
        raise HTTPException(400, "Invalid podcast JSON.") from None
    if not isinstance(body, dict) or (fields is not None and set(body) != fields):
        raise HTTPException(400, "Invalid podcast request fields.")
    return body


async def _invoke(call: Callable[..., _T], *args: Any) -> _T:
    # The synchronous service owns its physical network permit until it exits,
    # including when the HTTP task is cancelled while waiting on the worker.
    try:
        return await run_in_threadpool(call, *args)
    except podcast_playback.PlaybackUnauthorized:
        raise HTTPException(401, "Authentication required.") from None
    except podcast_admission.AdmissionDenied:
        raise HTTPException(
            429, "Podcast network service is busy. Try again later.", headers={"Retry-After": "60"}
        ) from None
    except service.NetworkFailure as exc:
        raise HTTPException(502, str(exc)) from None
    except podcast_playback.PlaybackConflict as exc:
        raise HTTPException(
            409, str(exc) if str(exc) in _SAFE_CONFLICTS else "Podcast playback conflict."
        ) from None
    except LookupError:
        raise HTTPException(404, "Podcast resource unavailable.") from None
    except ValueError as exc:
        message = str(exc)
        if message in _NOT_FOUND:
            raise HTTPException(404, "Podcast resource unavailable.") from None
        if message in _SAFE_CONFLICTS:
            raise HTTPException(409, message) from None
        raise HTTPException(400, "Invalid podcast request.") from None


@router.get("/subscriptions")
async def subscriptions(
    request: Request,
    profile: str | None = Query(None, max_length=80),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0, le=2**31 - 1),
) -> dict[str, Any]:
    return await _invoke(
        service.subscriptions, _access(request, profile, mutation=False), limit, offset
    )


@router.get("/subscriptions/{subscription_id}/episodes")
async def episodes(
    subscription_id: _ID,
    request: Request,
    profile: str | None = Query(None, max_length=80),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0, le=2**31 - 1),
) -> dict[str, Any]:
    return await _invoke(
        service.episodes, _access(request, profile, mutation=False), subscription_id, limit, offset
    )


@router.post("/preview")
async def preview(
    request: Request, profile: str | None = Query(None, max_length=80)
) -> dict[str, Any]:
    access = _access(request, profile)
    body = await _body(request, {"url"})
    url = body["url"]
    if not isinstance(url, str) or not 1 <= len(url) <= 4096:
        raise HTTPException(400, "Invalid HTTPS RSS URL.")
    return await _invoke(service.preview, access, url)


@router.post("/subscriptions")
async def follow(
    request: Request, profile: str | None = Query(None, max_length=80)
) -> dict[str, Any]:
    access = _access(request, profile)
    body = await _body(request, {"receipt"})
    receipt = body["receipt"]
    if not isinstance(receipt, str) or len(receipt) != 43:
        raise HTTPException(400, "Invalid podcast receipt.")
    return await _invoke(service.follow, access, receipt)


@router.post("/subscriptions/{subscription_id}/refresh")
async def refresh(
    subscription_id: _ID, request: Request, profile: str | None = Query(None, max_length=80)
) -> dict[str, Any]:
    access = _access(request, profile)
    await _body(request, set())
    return await _invoke(service.refresh, access, subscription_id)


@router.delete("/subscriptions/{subscription_id}")
async def unfollow(
    subscription_id: _ID, request: Request, profile: str | None = Query(None, max_length=80)
) -> dict[str, str]:
    access = _access(request, profile)
    body = await _body(request, {"confirmed"})
    if body["confirmed"] is not True:
        raise HTTPException(400, "Explicit confirmation is required.")
    return await _invoke(service.unfollow, access, subscription_id)


@router.post("/episodes/{episode_id}/listened")
async def listened(
    episode_id: _ID, request: Request, profile: str | None = Query(None, max_length=80)
) -> dict[str, bool]:
    access = _access(request, profile)
    body = await _body(request, {"listened"})
    if not isinstance(body["listened"], bool):
        raise HTTPException(400, "Invalid listened option.")
    return await _invoke(service.listened, access, episode_id, body["listened"])


@router.post("/episodes/{episode_id}/play")
async def play(
    episode_id: _ID, request: Request, profile: str | None = Query(None, max_length=80)
) -> dict[str, Any]:
    access = _access(request, profile)
    body = await _body(request, {"restart"})
    if not isinstance(body["restart"], bool):
        raise HTTPException(400, "Invalid restart option.")
    return await _invoke(service.play, access, episode_id, body["restart"])


@router.post("/playback/{token}/events")
async def event(
    token: str, request: Request, profile: str | None = Query(None, max_length=80)
) -> dict[str, Any]:
    access = _access(request, profile)
    if len(token) != 32 or any(char not in "0123456789abcdef" for char in token):
        raise HTTPException(400, "Invalid podcast playback token.")
    return await _invoke(service.event, access, token, await _body(request))


@router.get("/discovery/providers")
async def discovery_providers(
    request: Request, profile: str | None = Query(None, max_length=80)
) -> dict[str, Any]:
    return await _invoke(service.discovery_providers, _access(request, profile, mutation=False))


@router.post("/discovery/search")
async def discover(
    request: Request, profile: str | None = Query(None, max_length=80)
) -> dict[str, Any]:
    access = _access(request, profile)
    body = await _body(request, {"provider", "query", "country", "limit"})
    if (
        not isinstance(body["provider"], str)
        or not isinstance(body["query"], str)
        or not isinstance(body["country"], str)
        or type(body["limit"]) is not int
    ):
        raise HTTPException(400, "Invalid podcast search request.")
    return await _invoke(
        service.discover, access, body["provider"], body["query"], body["country"], body["limit"]
    )
