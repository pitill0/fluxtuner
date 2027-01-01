# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC

from __future__ import annotations

from collections.abc import Mapping
from contextlib import closing
from typing import Any

from fluxtuner.core import db
from fluxtuner.core.api import search_stations_filtered_debug
from fluxtuner.core.custom_stations import add_custom_station
from fluxtuner.core.description_recovery import history_names_for_keys
from fluxtuner.core.discovery_registry import catalog_providers, source_ids
from fluxtuner.core.favorites import (
    add_favorite,
    edit_favorite_description,
    list_favorites,
    load_favorites,
    normalize_favorite,
    remove_favorite,
)
from fluxtuner.core.history import add_history, load_history
from fluxtuner.core.manual_playlists import (
    add_station_to_playlist,
    create_playlist,
    delete_playlist,
    get_playlist_stations,
    load_playlists,
    remove_station_from_playlist,
)
from fluxtuner.core.profiles import get_profile_by_name, resolve_profile_id
from fluxtuner.core.public_featured import _safe_directory_url
from fluxtuner.core.search_service import (
    DiscoveryProvider,
    SearchRequest,
    SearchResult,
    SearchService,
    effective_provider_status,
    local_snapshot_for_profile,
)
from fluxtuner.core.stations import station_key
from fluxtuner.web.catalog_observations import persist_fresh_results
from fluxtuner.web.payloads import station_payload
from fluxtuner.web.validation import PLAYLIST_NAME_UNSAFE_DETAIL, UnsafeWebPlaylistName

SEARCH_STATUS_OK = "ok"
SEARCH_STATUS_PARTIAL = "partial"
SEARCH_STATUS_UNAVAILABLE = "unavailable"


def _discovery_status(result: SearchResult) -> str:
    statuses = tuple(effective_provider_status(result).values())
    if not statuses or all(status in ("ok", "unknown", "not_queried") for status in statuses):
        return SEARCH_STATUS_OK
    if result.stations or any(status in ("ok", "stale", "partial_error") for status in statuses):
        return SEARCH_STATUS_PARTIAL
    return SEARCH_STATUS_UNAVAILABLE


def _search_profile(
    request: SearchRequest,
    user_id: int,
    profile_name: str,
    providers: Mapping[str, DiscoveryProvider],
) -> SearchResult:
    with closing(db.connect()) as conn:
        profile = get_profile_by_name(conn, profile_name, user_id=user_id)
        if profile is None:
            raise ValueError("The requested profile is unavailable.")
        profile_id = int(profile["id"])
        if request.source == "local":
            return SearchService(local_connection=conn, profile_id=profile_id).search(request)
        local_snapshot = local_snapshot_for_profile(conn, profile_id, request)
    return SearchService(
        local_snapshot=local_snapshot, providers=providers, radio_observer=persist_fresh_results
    ).search(request)


def search_payload(
    *,
    query: str,
    country: str,
    min_bitrate: int,
    limit: int,
    debug: bool = False,
    source: str = "radio-browser",
    user_id: int | None = None,
    profile_name: str | None = None,
) -> dict[str, Any]:
    normalized_query = query.strip()
    country_filter = country.strip() or None
    bitrate_filter = min_bitrate if min_bitrate > 0 else None

    if source == "radio-browser":
        service = SearchService(
            radio_debug_backend=search_stations_filtered_debug, radio_observer=persist_fresh_results
        )
        result = service.search(
            SearchRequest(
                query=normalized_query,
                country=country_filter,
                min_bitrate=bitrate_filter,
                limit=limit,
                use_cache=not debug,
                source=source,
            )
        )
        stations = result.stations
        status = _discovery_status(result)
        debug_info = dict(service.radio_diagnostics)
        if service.radio_filtered_count:
            debug_info["filtered_count"] = service.radio_filtered_count
    else:
        if source not in source_ids():
            raise ValueError("Unknown station discovery source.")
        if user_id is None:
            raise ValueError("Authenticated user is required.")
        request = SearchRequest(
            query=normalized_query,
            country=country_filter,
            min_bitrate=bitrate_filter,
            limit=limit,
            use_cache=not debug,
            source=source,
        )
        providers = catalog_providers()
        if source not in ("local", "all"):
            result = SearchService(providers=providers).search(request)
        else:
            requested_profile = db.DEFAULT_PROFILE_NAME if profile_name is None else profile_name
            if not requested_profile:
                raise ValueError("The requested profile is unavailable.")
            result = _search_profile(request, user_id, requested_profile, providers)
        stations = result.stations
        status = _discovery_status(result)
        debug_info = {
            "source": source,
            "total_found": result.total_found,
            "unsupported_count": result.unsupported_count,
            "remote_status": result.remote_status,
            "provider_status": dict(effective_provider_status(result)),
            "source_observations": result.source_observations,
        }

    station_items = [station_payload(station) for station in stations]
    payload = {
        "status": status,
        "query": normalized_query,
        "country": country_filter or "",
        "min_bitrate": min_bitrate,
        "limit": limit,
        "count": len(stations),
        "stations": station_items,
    }
    if result.filtered_count:
        payload["filtered_count"] = result.filtered_count
    if result.filtered_by_provider:
        payload["filtered_by_provider"] = dict(result.filtered_by_provider)
    if source != "radio-browser":
        observations = result.source_observations or {}
        for station, item in zip(stations, station_items, strict=True):
            key = station_key(station)
            if key is not None and key in observations:
                item["discovery_sources"] = list(observations[key])
        payload["provider_status"] = debug_info["provider_status"]
    if debug:
        payload["debug"] = debug_info

    return payload


def history_payload(*, user_id: int, profile_name: str | None, limit: int) -> dict[str, Any]:
    stations = load_history(profile_name=profile_name, user_id=user_id)[:limit]
    return {
        "count": len(stations),
        "stations": [station_payload(station) for station in stations],
    }


def record_history_payload(
    station_data: dict[str, Any],
    *,
    user_id: int,
    profile_name: str | None,
) -> dict[str, Any]:
    add_history(
        station_data,
        profile_name=profile_name,
        user_id=user_id,
        count_web_public_play=True,
    )
    return {"status": "ok", "station": station_data}


def _history_name_suggestions(
    stations: list[dict[str, Any]], *, user_id: int, profile_name: str | None
) -> dict[str, str]:
    """Untrusted observations only: never use these as owner metadata."""
    keys = {key for station in stations if (key := station_key(station)) is not None}
    if not keys:
        return {}
    with closing(db.connect()) as conn:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")
        profile = get_profile_by_name(
            conn, profile_name or db.DEFAULT_PROFILE_NAME, user_id=user_id
        )
        if profile is None:
            return {}
        return history_names_for_keys(conn, int(profile["id"]), keys)


def _needs_private_history_label(station: dict[str, Any]) -> bool:
    return (
        not station.get("custom_name")
        and str(station.get("name") or "Unknown station").casefold() == "unknown station"
    )


def _publication_eligibility(station: dict[str, Any]) -> dict[str, bool]:
    url_publishable = _safe_directory_url(station.get("url")) and _safe_directory_url(
        station.get("url_resolved")
    )
    return {
        "url_publishable": url_publishable,
        "publication_eligible": not station.get("description_missing") and url_publishable,
    }


def favorites_payload(*, user_id: int, profile_name: str | None) -> dict[str, Any]:
    # Web favorites show the most recently added station first.
    # Preserve the shared storage order for desktop clients and exports.
    stations = list(reversed(load_favorites(profile_name=profile_name, user_id=user_id)))
    missing = sum(bool(station.get("description_missing")) for station in stations)
    suggestions = _history_name_suggestions(
        [station for station in stations if station.get("description_missing")],
        profile_name=profile_name,
        user_id=user_id,
    )
    return {
        "count": len(stations),
        **({"description_review_count": missing} if missing else {}),
        "stations": [
            {
                **station_payload(station),
                **(
                    {"unverified_history_name": suggestions[key]}
                    if station.get("description_missing")
                    and (key := station_key(station)) is not None
                    and key in suggestions
                    else {}
                ),
                "station_id": int(station["station_id"]),
                "published": bool(station["published"]),
                **(
                    {"catalog_memberships": station["catalog_memberships"]}
                    if station.get("catalog_memberships")
                    else {}
                ),
                "owner_name": station.get("owner_name", ""),
                "owner_homepage": station.get("owner_homepage", ""),
                "publication_revoked": bool(station.get("publication_revoked")),
                "description_missing": bool(station.get("description_missing")),
                **_publication_eligibility(station),
            }
            for station in stations
        ],
    }


def edit_favorite_payload(
    *, user_id: int, profile_name: str | None, station_id: int, name: str, homepage: str
) -> dict[str, Any]:
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        profile = get_profile_by_name(
            conn, profile_name or db.DEFAULT_PROFILE_NAME, user_id=user_id
        )
        if profile is None:
            raise LookupError("Favorite not found.")
        profile_id = int(profile["id"])
        changed = edit_favorite_description(conn, profile_id, station_id, name, homepage)
        conn.commit()
    return {"status": "ok", "changed": changed}


def create_favorite_payload(
    station_data: dict[str, Any],
    *,
    user_id: int,
    profile_name: str | None,
) -> dict[str, Any]:
    added = add_favorite(station_data, profile_name=profile_name, user_id=user_id)
    return {"status": "ok", "added": added, "station": station_data, "changed": added}


def delete_favorite_payload(
    url: str,
    *,
    user_id: int,
    profile_name: str | None,
) -> dict[str, Any]:
    removed = remove_favorite(url, profile_name=profile_name, user_id=user_id)
    return {"status": "ok", "removed": removed, "url": url}


def playlists_payload(*, user_id: int, profile_name: str | None) -> dict[str, Any]:
    items = load_playlists(profile_name=profile_name, user_id=user_id)
    return {
        "count": len(items),
        "playlists": [
            {
                "name": item["name"],
                "count": len(
                    get_playlist_stations(
                        item["name"],
                        profile_name=profile_name,
                        user_id=user_id,
                    )
                ),
            }
            for item in items
        ],
    }


def create_playlist_payload(
    name: str,
    *,
    user_id: int,
    profile_name: str | None,
) -> dict[str, Any]:
    created = create_playlist(name, profile_name=profile_name, user_id=user_id)
    return {"status": "ok", "created": created, "name": name}


def delete_playlist_payload(
    name: str,
    *,
    user_id: int,
    profile_name: str | None,
) -> dict[str, Any]:
    removed = delete_playlist(name, profile_name=profile_name, user_id=user_id)
    return {"status": "ok", "removed": removed, "name": name}


def playlist_stations_payload(
    name: str,
    *,
    user_id: int,
    profile_name: str | None,
    require_exists: bool = False,
) -> dict[str, Any]:
    stations = get_playlist_stations(
        name, profile_name=profile_name, user_id=user_id, require_exists=require_exists
    )
    # Private display only. Never replace the canonical name or owner metadata.
    suggestions = _history_name_suggestions(
        [station for station in stations if _needs_private_history_label(station)],
        profile_name=profile_name,
        user_id=user_id,
    )
    return {
        "name": name,
        "count": len(stations),
        "stations": [
            {
                **station_payload(station),
                **(
                    {"unverified_history_name": suggestions[key]}
                    if _needs_private_history_label(station)
                    and (key := station_key(station)) is not None
                    and key in suggestions
                    else {}
                ),
                **(
                    {"catalog_memberships": station["catalog_memberships"]}
                    if station.get("catalog_memberships")
                    else {}
                ),
            }
            for station in stations
        ],
    }


def add_station_to_playlist_payload(
    name: str,
    station_data: dict[str, Any],
    *,
    user_id: int,
    profile_name: str | None,
) -> dict[str, Any]:
    add_favorite(station_data, profile_name=profile_name, user_id=user_id)
    added = add_station_to_playlist(
        name,
        station_data,
        profile_name=profile_name,
        user_id=user_id,
    )
    return {"status": "ok", "added": added, "name": name, "station": station_data}


def add_station_to_existing_legacy_playlist_payload(
    name: str,
    station_data: dict[str, Any],
    *,
    user_id: int,
    profile_name: str | None,
) -> dict[str, Any]:
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        profile_id = resolve_profile_id(conn, user_id=user_id, profile_name=profile_name)
        if db.get_playlist_record(conn, name, profile_id=profile_id) is None:
            raise UnsafeWebPlaylistName(PLAYLIST_NAME_UNSAFE_DETAIL)
        db.add_favorite_record(conn, normalize_favorite(station_data), profile_id=profile_id)
        added = db.add_station_to_playlist_record(conn, name, station_data, profile_id=profile_id)
    return {"status": "ok", "added": added, "name": name, "station": station_data}


def remove_station_from_playlist_payload(
    name: str,
    url: str,
    *,
    user_id: int,
    profile_name: str | None,
) -> dict[str, Any]:
    removed = remove_station_from_playlist(
        name,
        {"url": url},
        profile_name=profile_name,
        user_id=user_id,
    )
    return {"status": "ok", "removed": removed, "name": name, "url": url}


def create_custom_station_payload(
    *,
    user_id: int,
    profile_name: str | None,
    name: str,
    url: str,
) -> dict[str, Any]:
    """Save a manual station within the authenticated user's profile."""
    with db.connect() as conn:
        if profile_name is None:
            profile_id = db.ensure_default_profile(conn, user_id=user_id)
        else:
            profile = get_profile_by_name(conn, profile_name, user_id=user_id)
            if profile is None:
                raise LookupError("The selected profile is unavailable.")
            profile_id = int(profile["id"])

        added = add_custom_station(
            conn, profile_id=profile_id, name=name, url=url, record_manual_provenance=True
        )
        saved = next(
            station
            for station in list_favorites(conn, profile_id=profile_id)
            if station.get("url_resolved") == url.strip()
        )
        payload = {
            "status": "ok",
            "added": added,
            "station": station_payload(saved),
        }
        conn.commit()
        return payload
