# SPDX-License-Identifier: MIT
"""Shared, side-effect-free presentation policy for the native audio libraries."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Library(Enum):
    RADIO = "radio"
    MUSIC = "music"
    PODCASTS = "podcasts"


class AudioSource(Enum):
    IDLE = "idle"
    RADIO = "radio"
    MUSIC = "music"
    PODCAST = "podcast"


@dataclass(frozen=True)
class NativePresentation:
    """A projection, not a second playback or recording state machine."""

    library: Library
    source: AudioSource
    show_radio_tools: bool
    show_radio_metadata: bool
    show_record_start: bool
    enable_record_start: bool
    show_record_stop: bool
    show_finite_timing: bool
    show_pause: bool
    show_seek: bool
    enable_seek: bool
    show_queue_modes: bool


def project_native(
    library: Library,
    source: AudioSource,
    *,
    recording_active: bool = False,
    recording_available: bool = False,
    station_selected: bool = False,
    supports_pause: bool = False,
    supports_seek: bool = False,
    seekable: bool = False,
) -> NativePresentation:
    """Project existing owner state without reading IPC, storage or UI widgets.

    ``source`` is the committed audio owner, including a paused finite session;
    it is never inferred from the visible library or a selected station.
    Recording is independent of audio ownership. A running radio recording
    always exposes its stop action, even in another library.
    """
    radio_view = library is Library.RADIO
    finite = source in (AudioSource.MUSIC, AudioSource.PODCAST)
    record_start = radio_view and not finite and not recording_active
    seek = finite and supports_seek
    return NativePresentation(
        library=library,
        source=source,
        show_radio_tools=radio_view,
        show_radio_metadata=source is AudioSource.RADIO,
        show_record_start=record_start,
        enable_record_start=record_start and recording_available and station_selected,
        show_record_stop=recording_active,
        show_finite_timing=finite,
        show_pause=finite and supports_pause,
        show_seek=seek,
        enable_seek=seek and seekable,
        show_queue_modes=source is AudioSource.MUSIC,
    )
