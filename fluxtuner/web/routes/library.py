# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC

from __future__ import annotations

import sqlite3
from contextlib import closing
from typing import Any, Literal

from fastapi import APIRouter, Body, HTTPException, Path, Query, Request, Response

from fluxtuner.core import db
from fluxtuner.core.custom_stations import _validate_name
from fluxtuner.core.description_recovery import (
    InvalidReviewEntry,
    UnavailableReviewEntry,
    apply_description_recovery,
    preview_description_recovery,
)
from fluxtuner.core.discovery_registry import source_ids
from fluxtuner.core.exporters import export_m3u, export_pls
from fluxtuner.core.favorite_export import resolve_favorite_entries
from fluxtuner.core.favorites import favorite_station_from_row
from fluxtuner.core.manual_playlists import PlaylistNotFoundError
from fluxtuner.core.playlist_export import resolve_playlist_entries
from fluxtuner.web import context as web_context
from fluxtuner.web import guards as web_guards
from fluxtuner.web import library
from fluxtuner.web.artwork_payloads import with_artwork_references
from fluxtuner.web.m3u_import import _profile_id
from fluxtuner.web.payloads import station_input_payload, station_payload
from fluxtuner.web.routes.artwork import get_artwork_signing_key
from fluxtuner.web.security import SESSION_COOKIE_NAME
from fluxtuner.web.validation import (
    UnsafeWebPlaylistName,
    is_routable_legacy_playlist_name,
    is_supported_web_url,
    playlist_name,
    playlist_name_too_long,
    station_stream_url,
    validate_web_playlist_name,
)

INVALID_STATION_URL_DETAIL = "Station URL must be a valid HTTP or HTTPS URL."
PLAYLIST_REQUIRED_DETAIL = "Playlist name is required."
FIELD_TOO_LONG_DETAIL = "One or more fields exceed the maximum allowed length."
MAX_PLAYLIST_NAME_LENGTH = 120
AUTH_REQUIRED_DETAIL = "Authentication required."
CSRF_ERROR_DETAIL = "CSRF token is missing or invalid."
RECOVERY_INVALID_DETAIL = "Invalid description recovery request."

router = APIRouter()
required_body = Body(...)


def _require_authenticated_user(request: Request) -> dict[str, Any]:
    return web_guards.require_authenticated_user(
        request,
        auth_required_detail=AUTH_REQUIRED_DETAIL,
    )


def _require_csrf(request: Request) -> None:
    web_guards.require_csrf(
        request,
        csrf_error_detail=CSRF_ERROR_DETAIL,
    )


def _require_station_stream_url(station_data: dict[str, Any]) -> None:
    if not is_supported_web_url(station_stream_url(station_data)):
        raise HTTPException(status_code=400, detail=INVALID_STATION_URL_DETAIL)


def _with_artwork_refs(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    """Keep artwork optional even if its persistent signing key is unavailable."""
    token = request.cookies.get(SESSION_COOKIE_NAME, "")
    if not token or not any(
        isinstance(item, dict) and item.get("favicon") for item in payload.get("stations", [])
    ):
        return payload
    try:
        return with_artwork_references(payload, token, get_artwork_signing_key())
    except (OSError, ValueError):
        return payload


@router.get("/api/search")
def search(
    request: Request,
    q: str = Query(default="", max_length=120),
    country: str = Query(default="", max_length=80),
    min_bitrate: int = Query(default=0, ge=0, le=1000),
    limit: int = Query(default=25, ge=1, le=100),
    debug: bool = Query(default=False),
    source: str = Query(default="radio-browser", max_length=80),
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)
    if source not in source_ids():
        raise HTTPException(status_code=422, detail="Unknown station discovery source.")

    try:
        payload = library.search_payload(
            query=q,
            country=country,
            min_bitrate=min_bitrate,
            limit=limit,
            debug=debug,
            source=source,
            user_id=int(user["id"]),
            profile_name=web_context.effective_profile_name(profile),
        )
        return _with_artwork_refs(payload, request)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/history")
def history(
    request: Request,
    limit: int = Query(default=25, ge=1, le=100),
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)

    return _with_artwork_refs(
        library.history_payload(
            user_id=int(user["id"]),
            profile_name=web_context.effective_profile_name(profile),
            limit=limit,
        ),
        request,
    )


@router.post("/api/history")
def record_history(
    request: Request,
    station: dict[str, Any] = required_body,
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)
    _require_csrf(request)

    try:
        station_data = station_input_payload(station)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _require_station_stream_url(station_data)

    return library.record_history_payload(
        station_data,
        user_id=int(user["id"]),
        profile_name=web_context.effective_profile_name(profile),
    )


@router.get("/api/favorites")
def favorites(
    request: Request,
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)

    return _with_artwork_refs(
        library.favorites_payload(
            user_id=int(user["id"]),
            profile_name=web_context.effective_profile_name(profile),
        ),
        request,
    )


@router.get("/api/favorites/export/{format_name}")
def export_web_favorites(
    request: Request,
    format_name: Literal["m3u", "pls"] = Path(...),
    profile: str | None = Query(default=None, max_length=80),
) -> Response:
    """Download only favorites belonging to the authenticated profile."""
    return _export_web_favorites(request, format_name=format_name, profile=profile)


@router.get("/api/favorites/stations/{station_id}/export/m3u")
def export_web_favorite_station(
    request: Request,
    station_id: int = Path(..., ge=1),
    profile: str | None = Query(default=None, max_length=80),
) -> Response:
    """Download one favorite as M3U without exposing other users' stations."""
    return _export_web_favorites(request, format_name="m3u", profile=profile, station_id=station_id)


def _export_web_favorites(
    request: Request,
    *,
    format_name: Literal["m3u", "pls"],
    profile: str | None,
    station_id: int | None = None,
) -> Response:
    user = _require_authenticated_user(request)
    if not db.DB_FILE.is_file():
        raise HTTPException(status_code=404, detail="Favorites are unavailable.")
    try:
        with closing(sqlite3.connect(f"{db.DB_FILE.resolve().as_uri()}?mode=ro", uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            profile_id = _profile_id(
                conn,
                user_id=int(user["id"]),
                profile_name=web_context.effective_profile_name(profile),
            )
            entries = resolve_favorite_entries(
                conn,
                user_id=int(user["id"]),
                profile_id=profile_id,
                station_id=station_id,
            )
    except (LookupError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Favorites are unavailable.") from exc
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail="Favorites export is unavailable.") from exc
    try:
        content = export_m3u(entries) if format_name == "m3u" else export_pls(entries)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Favorites cannot be exported.") from exc

    filename = (
        "fluxtuner-station.m3u" if station_id is not None else f"fluxtuner-favorites.{format_name}"
    )
    return Response(
        content=content,
        media_type="audio/x-mpegurl" if format_name == "m3u" else "audio/x-scpls",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/api/library/description-recovery")
def preview_legacy_descriptions(
    request: Request,
    after: int = Query(default=0, ge=0, le=2**63 - 1),
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)
    try:
        with closing(db.connect()) as conn:
            conn.execute("PRAGMA query_only=ON")
            conn.execute("BEGIN")
            profile_id = _profile_id(conn, user_id=int(user["id"]), profile_name=profile)
            return preview_description_recovery(conn, profile_id, after=after)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/api/library/description-recovery")
def recover_legacy_descriptions(
    request: Request,
    payload: dict[str, Any] = required_body,
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)
    _require_csrf(request)
    try:
        with closing(db.connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            profile_id = _profile_id(conn, user_id=int(user["id"]), profile_name=profile)
            if (
                set(payload) != {"profile_id", "entries"}
                or type(payload["profile_id"]) is not int
                or payload["profile_id"] != profile_id
            ):
                raise ValueError(RECOVERY_INVALID_DETAIL)
            return apply_description_recovery(conn, profile_id, payload["entries"])
    except UnavailableReviewEntry as exc:
        raise HTTPException(
            status_code=404, detail={"code": "unavailable", "index": exc.index}
        ) from exc
    except InvalidReviewEntry as exc:
        raise HTTPException(
            status_code=400, detail={"code": "invalid", "index": exc.index}
        ) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=RECOVERY_INVALID_DETAIL) from exc


@router.put("/api/favorites/{station_id}/description")
def edit_favorite(
    request: Request,
    station_id: int,
    payload: dict[str, Any] = required_body,
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)
    _require_csrf(request)

    try:
        if set(payload) != {"name", "homepage"}:
            raise ValueError("Provide name and homepage only.")
        name = _validate_name(payload["name"])
        homepage = payload["homepage"]
        if not isinstance(homepage, str) or (homepage and not is_supported_web_url(homepage)):
            raise ValueError("Invalid homepage.")
        station_input_payload({"name": name, "homepage": homepage})
        return library.edit_favorite_payload(
            user_id=int(user["id"]),
            profile_name=web_context.effective_profile_name(profile),
            station_id=station_id,
            name=name,
            homepage=homepage,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Favorite not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/favorites")
def create_favorite(
    request: Request,
    station: dict[str, Any] = required_body,
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)
    _require_csrf(request)

    try:
        station_data = station_input_payload(station)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _require_station_stream_url(station_data)

    return library.create_favorite_payload(
        station_data,
        user_id=int(user["id"]),
        profile_name=web_context.effective_profile_name(profile),
    )


@router.delete("/api/favorites")
def delete_favorite(
    request: Request,
    url: str = Query(..., min_length=1, max_length=4096),
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)
    _require_csrf(request)

    return library.delete_favorite_payload(
        url,
        user_id=int(user["id"]),
        profile_name=web_context.effective_profile_name(profile),
    )


@router.get("/api/playlists")
def playlists(
    request: Request,
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)

    return library.playlists_payload(
        user_id=int(user["id"]),
        profile_name=web_context.effective_profile_name(profile),
    )


@router.post("/api/playlists")
def create_web_playlist(
    request: Request,
    payload: dict[str, Any] = required_body,
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)
    _require_csrf(request)

    name = playlist_name(payload)
    if not name:
        raise HTTPException(status_code=400, detail=PLAYLIST_REQUIRED_DETAIL)
    if playlist_name_too_long(name):
        raise HTTPException(status_code=400, detail=FIELD_TOO_LONG_DETAIL)

    _require_web_playlist_name(name)
    return library.create_playlist_payload(
        name,
        user_id=int(user["id"]),
        profile_name=web_context.effective_profile_name(profile),
    )


def _require_web_playlist_name(name: str) -> None:
    try:
        validate_web_playlist_name(name)
    except UnsafeWebPlaylistName as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/api/playlists")
def delete_web_playlist_by_name(
    request: Request,
    payload: dict[str, Any] = required_body,
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)
    _require_csrf(request)
    name = payload.get("name")
    if set(payload) != {"name"} or not isinstance(name, str) or not name.strip():
        raise HTTPException(status_code=422, detail=PLAYLIST_REQUIRED_DETAIL)
    return library.delete_playlist_payload(
        name.strip(),
        user_id=int(user["id"]),
        profile_name=web_context.effective_profile_name(profile),
    )


@router.delete("/api/playlists/{name}")
def delete_web_playlist(
    request: Request,
    name: str = Path(..., min_length=1, max_length=MAX_PLAYLIST_NAME_LENGTH),
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)
    _require_csrf(request)

    return library.delete_playlist_payload(
        name,
        user_id=int(user["id"]),
        profile_name=web_context.effective_profile_name(profile),
    )


@router.get("/api/playlists/{name}/stations")
def playlist_stations(
    request: Request,
    name: str = Path(..., min_length=1, max_length=MAX_PLAYLIST_NAME_LENGTH),
    profile: str | None = Query(default=None, max_length=80),
    require_exists: bool = False,
) -> dict[str, Any]:
    user = _require_authenticated_user(request)

    try:
        payload = library.playlist_stations_payload(
            name,
            user_id=int(user["id"]),
            profile_name=web_context.effective_profile_name(profile),
            require_exists=require_exists,
        )
    except PlaylistNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Playlist is unavailable.") from exc
    return _with_artwork_refs(payload, request)


@router.get("/api/playlists/{name}/export/{format_name}")
def export_web_playlist(
    request: Request,
    name: str = Path(..., min_length=1, max_length=MAX_PLAYLIST_NAME_LENGTH),
    format_name: Literal["m3u", "pls"] = Path(...),
    profile: str | None = Query(default=None, max_length=80),
) -> Response:
    """Export only a playlist owned by the authenticated user and profile."""
    user = _require_authenticated_user(request)

    if not db.DB_FILE.is_file():
        raise HTTPException(status_code=404, detail="Playlist is unavailable.")

    try:
        with closing(sqlite3.connect(f"{db.DB_FILE.resolve().as_uri()}?mode=ro", uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            profile_id = _profile_id(
                conn,
                user_id=int(user["id"]),
                profile_name=web_context.effective_profile_name(profile),
            )
            entries = resolve_playlist_entries(
                conn,
                user_id=int(user["id"]),
                profile_id=profile_id,
                playlist_name=name,
            )
    except (LookupError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Playlist is unavailable.") from exc
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail="Playlist export is unavailable.") from exc

    try:
        content = export_m3u(entries) if format_name == "m3u" else export_pls(entries)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Playlist cannot be exported.") from exc

    media_type = "audio/x-mpegurl" if format_name == "m3u" else "audio/x-scpls"
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="fluxtuner-playlist.{format_name}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/api/playlists/{name}/stations")
def add_web_station_to_playlist(
    request: Request,
    name: str = Path(..., min_length=1, max_length=MAX_PLAYLIST_NAME_LENGTH),
    station: dict[str, Any] = required_body,
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)
    _require_csrf(request)

    try:
        station_data = station_input_payload(station)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _require_station_stream_url(station_data)

    if is_routable_legacy_playlist_name(name):
        try:
            return library.add_station_to_existing_legacy_playlist_payload(
                name,
                station_data,
                user_id=int(user["id"]),
                profile_name=web_context.effective_profile_name(profile),
            )
        except UnsafeWebPlaylistName as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    _require_web_playlist_name(name)
    return library.add_station_to_playlist_payload(
        name,
        station_data,
        user_id=int(user["id"]),
        profile_name=web_context.effective_profile_name(profile),
    )


@router.delete("/api/playlists/{name}/stations")
def remove_web_station_from_playlist(
    request: Request,
    name: str = Path(..., min_length=1, max_length=MAX_PLAYLIST_NAME_LENGTH),
    url: str = Query(..., min_length=1, max_length=4096),
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)
    _require_csrf(request)

    return library.remove_station_from_playlist_payload(
        name,
        url,
        user_id=int(user["id"]),
        profile_name=web_context.effective_profile_name(profile),
    )


def _manual_stations(
    user_id: int,
    profile: str | None,
) -> dict[str, Any]:
    """Read manual entries belonging to one authenticated profile."""
    with closing(db.connect()) as conn:
        profile_id = _profile_id(conn, user_id=user_id, profile_name=profile)
        rows = conn.execute(
            """
            SELECT DISTINCT s.*, f.custom_name, f.station_snapshot_json
            FROM station_sources AS src
            JOIN station_source_memberships AS member
              ON member.source_id = src.id
            JOIN stations AS s ON s.id = member.station_id
            JOIN favorites AS f
              ON f.station_id = s.id
             AND f.profile_id = src.profile_id
            WHERE src.profile_id = ?
              AND src.kind = 'manual_entry'
            ORDER BY COALESCE(f.custom_name, s.name), s.url
            """,
            (profile_id,),
        ).fetchall()

        stations = [
            station_payload({**favorite_station_from_row(row), "custom_name": row["custom_name"]})
            for row in rows
        ]
        return {"count": len(stations), "stations": stations}


@router.get("/api/stations/custom")
def list_custom_stations(
    request: Request,
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)
    try:
        return _manual_stations(
            int(user["id"]),
            web_context.effective_profile_name(profile),
        )
    except (LookupError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.post("/api/stations/custom")
def create_custom_station(
    request: Request,
    payload: dict[str, Any] = required_body,
    profile: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    user = _require_authenticated_user(request)
    _require_csrf(request)

    if (
        set(payload) != {"name", "url"}
        or not isinstance(payload.get("name"), str)
        or not isinstance(payload.get("url"), str)
    ):
        raise HTTPException(
            status_code=400,
            detail="Provide only a station name and stream URL as text.",
        )

    try:
        return library.create_custom_station_payload(
            user_id=int(user["id"]),
            profile_name=profile,
            name=payload["name"],
            url=payload["url"],
        )
    except LookupError:
        raise HTTPException(
            status_code=404, detail="The selected profile is unavailable."
        ) from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
