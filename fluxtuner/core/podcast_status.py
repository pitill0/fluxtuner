# SPDX-License-Identifier: MIT
"""Shared, safe podcast status and freshness presentation helpers."""

from __future__ import annotations

import re
from datetime import UTC, datetime

_REFRESH_MAX_AGE_SECONDS = 3600


_SAFE_REQUEST_REASONS = {
    "Remote redirect missing or limit exceeded.": "Invalid redirect or redirect limit reached",
    "Remote redirect limit exceeded.": "Redirect limit reached",
    "HTTPS-to-HTTP redirect is not allowed.": "Insecure HTTP redirect blocked",
    "Remote download timed out.": "Download timed out",
    "Compressed remote collections are not supported.": "Compressed response unsupported",
    "Unsupported remote response framing.": "Unsupported HTTP response framing",
    "Remote response ended before its declared length.": "Incomplete HTTP response",
    "Remote collection is empty.": "Empty response",
    "Unsupported RSS Content-Type.": "Response is not an accepted RSS/XML type",
    "Malformed RSS XML.": "Malformed RSS XML",
    "Expected RSS root.": "Response is not an RSS feed",
    "RSS scalar field too large.": "RSS metadata field exceeds the safety limit",
    "RSS structural limit exceeded.": "RSS structure exceeds the safety limit",
    "Duplicate episode identity.": "Duplicate episode identity in RSS",
    "Ambiguous podcast enclosures.": "Ambiguous audio enclosures in RSS",
    "RSS enclosure validation budget exhausted.": "Audio destination validation timed out",
    "Too many enclosure destinations in RSS feed.": "Too many audio destinations",
    "Stream hostname resolution failed.": "DNS resolution failed",
    "Stream hostname resolves to a blocked destination.": "Non-public network destination blocked",
    "Protected stream connection failed.": "HTTPS connection failed",
    "Metadata request budget is exhausted.": "Network request timed out",
    "Stream URL scheme is not allowed.": "Only HTTPS URLs are supported",
    "Stream URL is required.": "Enter an HTTPS RSS URL",
    "mpv exited before the IPC socket was ready.": "mpv exited before playback control was ready",
    "Podcast mpv IPC socket was not ready.": "mpv playback control socket was not ready",
    "Could not start podcast playback.": "Could not start mpv",
    "Local mpv IPC failed or timed out.": "mpv playback control timed out",
    "Local mpv IPC failed.": "mpv playback control failed",
    "Local mpv IPC closed without a response.": "mpv closed playback control without a response",
    "No active mpv playback session.": "mpv playback session ended before initialization",
}


def request_reason(exc: Exception) -> str:
    # Never display raw exception messages: they may contain private URLs or data.
    detail = str(exc)
    status = re.fullmatch(r"Remote collection returned HTTP ([1-5][0-9]{2})\.", detail)
    if status:
        return f"HTTP {status.group(1)} — check the URL or try again later"
    if re.fullmatch(r"Remote collection exceeds [0-9]{1,3} MiB\.", detail):
        return "RSS exceeds the download size limit"
    if isinstance(exc, TimeoutError):
        return "Network request timed out"
    return _SAFE_REQUEST_REASONS.get(detail, type(exc).__name__)


def clock_text(seconds: float | None) -> str:
    if seconds is None:
        return "--:--"
    minutes, remainder = divmod(int(seconds), 60)
    return f"{minutes}:{remainder:02d}"


def refresh_timestamp(value: str) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is not None:
            return stamp.astimezone(UTC)
    except (TypeError, ValueError, OverflowError):
        return None
    return None


def refresh_is_stale(stamp: datetime | None, now: datetime) -> bool:
    return stamp is None or (now - stamp).total_seconds() >= _REFRESH_MAX_AGE_SECONDS
