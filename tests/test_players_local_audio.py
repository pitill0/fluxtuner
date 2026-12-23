import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from fluxtuner.players.base import LocalIPCTimeout, PlayerError
from fluxtuner.players.ffplay import FfplayController
from fluxtuner.players.local_audio import resolve_local_mp3
from fluxtuner.players.mpv import MpvController


def test_local_boundary(tmp_path: Path):
    root = tmp_path / "rips"
    root.mkdir()
    sample = root / "- song ü.MP3"
    sample.write_bytes(b"fixture")
    assert resolve_local_mp3(sample, root=root) == sample.resolve()
    empty = root / "empty.mp3"
    empty.touch()
    with pytest.raises(PlayerError):
        resolve_local_mp3(empty, root=root)
    outside = tmp_path / "outside.mp3"
    outside.touch()
    link = root / "link.mp3"
    link.symlink_to(outside)
    hidden = root / ".recovery.mp3"
    hidden.touch()
    folder = root / "directory.mp3"
    folder.mkdir()
    alias = root / "alias"
    alias.symlink_to(tmp_path, target_is_directory=True)
    for invalid in (
        outside,
        link,
        hidden,
        folder,
        root / "missing.mp3",
        root / "x.m4a",
        alias / "outside.mp3",
        root / ".." / "outside.mp3",
        Path("relative.mp3"),
    ):
        with pytest.raises(PlayerError):
            resolve_local_mp3(invalid, root=root)


def test_unsupported_backend(tmp_path: Path):
    player = FfplayController()
    assert not player.capabilities().supports_local_audio
    with pytest.raises(PlayerError):
        player.play_file(tmp_path / "sample.mp3", root=tmp_path)


def test_local_command_and_eof(tmp_path: Path, monkeypatch):
    sample = tmp_path / "sample.mp3"
    sample.write_bytes(b"fixture")
    calls = []

    class Process:
        finished = False

        def __init__(self, args, **kwargs):
            calls.append(args)
            self.socket = Path(
                next(a.split("=", 1)[1] for a in args if a.startswith("--input-ipc-server="))
            )
            self.socket.touch()

        def poll(self):
            return 0 if self.finished else None

    monkeypatch.setattr("fluxtuner.players.mpv.ensure_mpv_available", lambda: "/usr/bin/mpv")
    monkeypatch.setattr("fluxtuner.players.mpv.subprocess.Popen", Process)
    player = MpvController()
    assert player.capabilities().supports_local_audio
    player.play_file(sample, root=tmp_path)
    assert calls[0][-2:] == ["--", str(sample.resolve())]
    assert "--no-config" in calls[0]
    assert "--demuxer-lavf-format=mp3" in calls[0]
    assert player.is_playing()
    with pytest.raises(PlayerError):
        player.load("https://example.invalid/radio")
    with pytest.raises(PlayerError):
        player.play(sample.as_uri())
    assert player.is_playing()
    ipc_dir = player.ipc_path.parent
    player.process.finished = True
    assert not player.is_playing()
    assert not ipc_dir.exists()
    assert player.ipc_path is None


def test_local_radio_transitions(tmp_path: Path, monkeypatch):
    sample = tmp_path / "sample.mp3"
    sample.write_bytes(b"fixture")
    commands = []

    class Process:
        finished = False

        def __init__(self, args, **kwargs):
            commands.append(args)
            self.socket = Path(
                next(a.split("=", 1)[1] for a in args if a.startswith("--input-ipc-server="))
            )
            self.socket.touch()

        def poll(self):
            return 0 if self.finished else None

        def wait(self, timeout):
            self.finished = True
            return 0

    monkeypatch.setattr("fluxtuner.players.mpv.ensure_mpv_available", lambda: "/usr/bin/mpv")
    monkeypatch.setattr("fluxtuner.players.mpv.subprocess.Popen", Process)
    player = MpvController()
    monkeypatch.setattr(player, "_new_ipc_path", lambda: tmp_path / "radio.sock")
    ipc_commands = []
    monkeypatch.setattr(player, "command", lambda args: ipc_commands.append(args))
    player.play("https://example.invalid/first")
    player.play("https://example.invalid/second")
    assert len(commands) == 1
    assert ipc_commands[-1] == ["loadfile", "https://example.invalid/second", "replace"]
    player.play_file(sample, root=tmp_path)
    assert len(commands) == 2
    local_dir = player.ipc_path.parent
    player.play("https://example.invalid/third")
    assert len(commands) == 3
    assert not local_dir.exists()
    assert commands[-1][-1] == "https://example.invalid/third"
    player.stop()
    assert not player.is_playing()


def test_queued_file_uses_existing_local_backend_and_explicit_eof(tmp_path, monkeypatch):
    player = MpvController()
    start = Mock()
    monkeypatch.setattr(player, "_play_local", start)
    path = tmp_path / "sample.mp3"
    player.play_queued_file(path, root=tmp_path)
    start.assert_called_once_with(path, root=tmp_path, keep_open=True)
    monkeypatch.setattr(player, "get_property", lambda name: name == "eof-reached")
    assert not player.local_eof_reached()
    player._local_ipc_dir = tmp_path
    assert player.local_eof_reached()
    monkeypatch.setattr(player, "get_property", lambda _name: None)
    assert not player.local_eof_reached()


def test_local_seek_is_bounded_and_never_targets_radio(tmp_path, monkeypatch):
    player = MpvController()
    command = Mock(return_value={"error": "success"})
    monkeypatch.setattr(player, "command", command)
    monkeypatch.setattr(player, "is_playing", lambda: True)
    monkeypatch.setattr(player, "get_property", lambda name: 12.5 if name == "duration" else None)
    assert player.capabilities().supports_local_seek
    with pytest.raises(PlayerError):
        player.seek_local(2)
    command.assert_not_called()
    player._local_ipc_dir = tmp_path
    for invalid in (-1, float("nan"), float("inf")):
        with pytest.raises(PlayerError):
            player.seek_local(invalid)
    command.assert_not_called()
    player.seek_local(99)
    command.assert_called_once_with(["seek", 12.5, "absolute", "exact"])
    command.return_value = {"error": "property unavailable"}
    with pytest.raises(PlayerError):
        player.seek_local(2)


def test_local_seek_requires_known_duration(tmp_path, monkeypatch):
    player = MpvController()
    player._local_ipc_dir = tmp_path
    monkeypatch.setattr(player, "is_playing", lambda: True)
    command = Mock()
    monkeypatch.setattr(player, "command", command)
    for invalid in (None, False, 0, -1, float("nan"), float("inf")):
        monkeypatch.setattr(player, "get_property", lambda _name, value=invalid: value)
        with pytest.raises(PlayerError):
            player.seek_local(2)
    command.assert_not_called()


def test_timing_snapshot_is_local_only(tmp_path, monkeypatch):
    player = MpvController()
    monkeypatch.setattr(player, "is_playing", lambda: True)
    props = {"pause": True, "mute": False, "volume": 55, "duration": 12.5, "time-pos": 4.5}
    getter = Mock(side_effect=props.__getitem__)
    monkeypatch.setattr(player, "get_property", getter)
    assert player.get_state() == {"playing": True, "paused": True, "muted": False, "volume": 55}
    assert [call.args[0] for call in getter.call_args_list] == ["pause", "mute", "volume"]
    player._local_ipc_dir = tmp_path
    assert player.get_state()["position"] == 4.5
    assert player.get_state()["duration"] == 12.5


def test_local_pause_reports_ipc_failure(tmp_path, monkeypatch):
    player = MpvController()
    player._local_ipc_dir = tmp_path
    command = Mock(return_value={"error": "failure"})
    monkeypatch.setattr(player, "command", command)
    with pytest.raises(PlayerError):
        player.toggle_pause()
    command.return_value = {"error": "success"}
    player.toggle_pause()
    command.assert_called_with(["cycle", "pause"])


def test_local_ipc_timeout_is_player_error(tmp_path, monkeypatch):
    player = MpvController()
    player._local_ipc_dir = tmp_path
    player.ipc_path = tmp_path / "mpv.sock"
    monkeypatch.setattr(player, "is_playing", lambda: True)
    exchange = Mock(side_effect=TimeoutError("hung"))
    monkeypatch.setattr(player, "_exchange_ipc", exchange)
    with pytest.raises(LocalIPCTimeout, match="IPC failed or timed out"):
        player.local_eof_reached()
    assert exchange.call_args.args[2] is not None
    player._local_ipc_dir = None
    with pytest.raises(TimeoutError):
        player.command(["get_property", "pause"])
    assert exchange.call_args.args[2] is None


def test_local_stop_after_ipc_failure_does_not_retry_ipc(tmp_path, monkeypatch):
    player = MpvController()
    private = tmp_path / "private"
    private.mkdir()
    player._local_ipc_dir = private
    player.ipc_path = private / "mpv.sock"
    player.ipc_path.touch()
    player._local_ipc_failed = True
    process = Mock()
    process.poll.return_value = None
    process.wait.side_effect = [subprocess.TimeoutExpired("mpv", 0.25), 0]
    player.process = process
    command = Mock()
    monkeypatch.setattr(player, "command", command)
    player.stop()
    command.assert_not_called()
    process.terminate.assert_called_once_with()
    process.kill.assert_called_once_with()
    assert [call.kwargs["timeout"] for call in process.wait.call_args_list] == [0.25, 0.5]
    assert player.process is None and player.ipc_path is None
    assert not player._local_ipc_failed and not private.exists()


def test_local_ipc_disconnect_is_not_eof(tmp_path, monkeypatch):
    player = MpvController()
    player._local_ipc_dir = tmp_path
    player.ipc_path = tmp_path / "mpv.sock"
    monkeypatch.setattr(player, "is_playing", lambda: True)
    monkeypatch.setattr(player, "_exchange_ipc", Mock(return_value=None))
    with pytest.raises(PlayerError, match="closed without a response"):
        player.local_eof_reached()
    assert player._local_ipc_failed


def test_local_ipc_deadline_does_not_reset(monkeypatch):
    clock = Mock(side_effect=[10.0, 10.1, 10.3])
    monkeypatch.setattr("fluxtuner.players.mpv.time.monotonic", clock)
    assert MpvController._ipc_timeout(10.25) == pytest.approx(0.25)
    assert MpvController._ipc_timeout(10.25) == pytest.approx(0.15)
    with pytest.raises(TimeoutError):
        MpvController._ipc_timeout(10.25)


def test_local_non_timeout_socket_failure_is_fatal(tmp_path, monkeypatch):
    player = MpvController()
    player._local_ipc_dir = tmp_path
    player.ipc_path = tmp_path / "mpv.sock"
    monkeypatch.setattr(player, "is_playing", lambda: True)
    monkeypatch.setattr(player, "_exchange_ipc", Mock(side_effect=ConnectionRefusedError()))
    with pytest.raises(PlayerError) as error:
        player.local_eof_reached()
    assert not isinstance(error.value, LocalIPCTimeout)
    assert player._local_ipc_failed


def test_local_mutating_ipc_timeout_is_not_replayed(tmp_path, monkeypatch):
    player = MpvController()
    player._local_ipc_dir = tmp_path
    player.ipc_path = tmp_path / "mpv.sock"
    monkeypatch.setattr(player, "is_playing", lambda: True)
    exchange = Mock(side_effect=TimeoutError("response lost"))
    monkeypatch.setattr(player, "_exchange_ipc", exchange)
    with pytest.raises(LocalIPCTimeout):
        player.toggle_pause()
    exchange.assert_called_once()
