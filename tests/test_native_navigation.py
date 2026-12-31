"""The two native consumers must agree on library and transport visibility."""

from __future__ import annotations

import pytest

from fluxtuner.core.native_navigation import AudioSource, Library, project_native


@pytest.mark.parametrize("library", list(Library))
@pytest.mark.parametrize("source", list(AudioSource))
@pytest.mark.parametrize("recording", [False, True])
def test_library_and_audio_owner_are_independent(library, source, recording):
    view = project_native(
        library,
        source,
        recording_active=recording,
        recording_available=True,
        station_selected=True,
        supports_pause=True,
        supports_seek=True,
        seekable=True,
    )
    finite = source in (AudioSource.MUSIC, AudioSource.PODCAST)
    start = library is Library.RADIO and not finite and not recording
    assert view.library is library
    assert view.source is source
    assert view.show_radio_tools is (library is Library.RADIO)
    assert view.show_radio_metadata is (source is AudioSource.RADIO)
    assert view.show_record_start is start
    assert view.enable_record_start is start
    assert view.show_record_stop is recording
    assert view.show_finite_timing is finite
    assert view.show_pause is finite
    assert view.show_seek is finite
    assert view.enable_seek is finite
    assert view.show_queue_modes is (source is AudioSource.MUSIC)


@pytest.mark.parametrize("available", [False, True])
@pytest.mark.parametrize("selected", [False, True])
def test_record_start_requires_backend_and_station(available, selected):
    view = project_native(
        Library.RADIO,
        AudioSource.IDLE,
        recording_available=available,
        station_selected=selected,
    )
    assert view.show_record_start
    assert view.enable_record_start is (available and selected)
    assert not view.show_record_stop


@pytest.mark.parametrize("source", [AudioSource.MUSIC, AudioSource.PODCAST])
@pytest.mark.parametrize("pause", [False, True])
@pytest.mark.parametrize("seek", [False, True])
@pytest.mark.parametrize("seekable", [False, True])
def test_finite_transport_respects_runtime_capabilities(source, pause, seek, seekable):
    view = project_native(
        Library.RADIO,
        source,
        supports_pause=pause,
        supports_seek=seek,
        seekable=seekable,
    )
    assert view.show_finite_timing
    assert view.show_pause is pause
    assert view.show_seek is seek
    assert view.enable_seek is (seek and seekable)
    assert not view.show_record_start


@pytest.mark.parametrize("source", list(AudioSource))
def test_navigation_preserves_transport_projection(source):
    options = dict(recording_active=True, supports_pause=True, supports_seek=True, seekable=True)
    projections = [project_native(library, source, **options) for library in Library]
    for view in projections:
        assert view.source is source
        assert view.show_record_stop
        assert not view.show_record_start
        assert view.show_finite_timing == projections[0].show_finite_timing
        assert view.show_radio_metadata == projections[0].show_radio_metadata
        assert view.show_pause == projections[0].show_pause
        assert view.show_seek == projections[0].show_seek
        assert view.enable_seek == projections[0].enable_seek
        assert view.show_queue_modes == projections[0].show_queue_modes
