import logging
from pathlib import Path

import pytest

from fluxtuner.players.mpv import MpvController


class FinishedProcess:
    def poll(self):
        return 0


def test_mpv_play_uses_resolved_executable(monkeypatch) -> None:
    from fluxtuner.players.mpv import MpvController

    created_commands = []

    class FakePopen:
        def __init__(self, command, **_kwargs):
            created_commands.append(command)

        finished = False

        def poll(self):
            return 0 if self.finished else None

    controller = MpvController()

    monkeypatch.setattr("fluxtuner.players.mpv.resolve_executable", lambda _name: "/usr/bin/mpv")
    monkeypatch.setattr("subprocess.Popen", FakePopen)
    monkeypatch.setattr(controller, "_wait_for_ipc_socket", lambda: controller.ipc_path.touch())

    controller.play("https://example.com/stream")

    assert created_commands
    assert created_commands[0][0] == "/usr/bin/mpv"
    assert created_commands[0][-1] == "https://example.com/stream"
    controller.process.finished = True
    assert not controller.is_playing()


def test_mpv_play_rejects_invalid_stream_url(monkeypatch) -> None:
    from fluxtuner.players.base import PlayerError
    from fluxtuner.players.mpv import MpvController

    controller = MpvController()

    monkeypatch.setattr("fluxtuner.players.mpv.resolve_executable", lambda _name: "/usr/bin/mpv")

    with pytest.raises(PlayerError):
        controller.play("file:///tmp/test.mp3")


def test_mpv_is_playing_cleans_up_finished_process(tmp_path: Path) -> None:
    controller = MpvController()
    ipc_path = tmp_path / "mpv.sock"
    ipc_path.write_text("", encoding="utf-8")

    controller.process = FinishedProcess()  # type: ignore[assignment]
    controller.ipc_path = ipc_path

    assert controller.is_playing() is False
    assert controller.process is None
    assert controller.ipc_path is None
    assert not ipc_path.exists()


class RunningProcess:
    def poll(self):
        return None


def test_mpv_is_playing_returns_true_for_running_process(tmp_path: Path) -> None:
    controller = MpvController()
    ipc_path = tmp_path / "mpv.sock"
    ipc_path.write_text("", encoding="utf-8")

    controller.process = RunningProcess()  # type: ignore[assignment]
    controller.ipc_path = ipc_path

    assert controller.is_playing() is True
    assert controller.process is not None
    assert controller.ipc_path == ipc_path
    assert ipc_path.exists()


def test_mpv_play_logs_without_stream_url(monkeypatch, caplog) -> None:
    from fluxtuner.players.mpv import MpvController

    created_commands = []

    class FakePopen:
        def __init__(self, command, **_kwargs):
            created_commands.append(command)

        finished = False

        def poll(self):
            return 0 if self.finished else None

    controller = MpvController()

    monkeypatch.setattr("fluxtuner.players.mpv.resolve_executable", lambda _name: "/usr/bin/mpv")
    monkeypatch.setattr("subprocess.Popen", FakePopen)
    monkeypatch.setattr(controller, "_wait_for_ipc_socket", lambda: controller.ipc_path.touch())

    with caplog.at_level(logging.DEBUG):
        controller.play("https://example.com/private-stream")

    assert created_commands
    assert "Starting mpv playback" in caplog.text
    assert "https://example.com/private-stream" not in caplog.text
    controller.process.finished = True
    assert not controller.is_playing()


@pytest.mark.parametrize("runtime", ["long-xdg", "long-tmp", "short-xdg", "missing-xdg"])
def test_radio_private_ipc_real_socket(tmp_path, monkeypatch, runtime):
    import os
    import socket
    import tempfile
    from unittest.mock import Mock

    nested = tmp_path / ("nested-" * 20)
    nested.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(nested))
    if runtime == "long-xdg":
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(nested))
    elif runtime == "missing-xdg":
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(nested / "missing"))
    elif runtime == "short-xdg":
        # A short private base independent of the pytest workspace length.
        monkeypatch.setenv("XDG_RUNTIME_DIR", "/tmp")
    else:
        monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)

    calls = []

    class Process:
        def __init__(self, args, **kwargs):
            calls.append(args)
            self.finished = False
            self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            endpoint = next(a.split("=", 1)[1] for a in args if a.startswith("--input-ipc-server="))
            try:
                self.server.bind(endpoint)
                self.server.listen(1)
            except OSError:
                self.server.close()
                raise

        def poll(self):
            return 0 if self.finished else None

        def wait(self, timeout):
            self.server.close()
            self.finished = True
            return 0

    monkeypatch.setattr("fluxtuner.players.mpv.ensure_mpv_available", lambda: "/usr/bin/mpv")
    monkeypatch.setattr("fluxtuner.players.mpv.subprocess.Popen", Process)
    player = MpvController()
    command = Mock(return_value={"error": "success"})
    monkeypatch.setattr(player, "command", command)
    player.play("https://example.com/first")
    directory = player.ipc_path.parent
    try:
        assert len(os.fsencode(player.ipc_path)) <= 103
        assert directory.stat().st_mode & 0o777 == 0o700
        assert not player._restricted_session()
        assert player._radio_ipc_dir == directory
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.connect(str(player.ipc_path))
            connection, _ = player.process.server.accept()
            connection.close()
        player.play("https://example.com/second")
        assert len(calls) == 1
        assert player.ipc_path.parent == directory
        command.assert_called_once_with(["loadfile", "https://example.com/second", "replace"])
    finally:
        player.stop()
    assert not directory.exists()
    assert player.ipc_path is None
    assert player._radio_ipc_dir is None
    assert not list(nested.iterdir())


@pytest.mark.parametrize("failure", ["spawn", "early-exit", "not-ready"])
def test_radio_startup_failure_cleans_owned_ipc(tmp_path, monkeypatch, failure):
    from unittest.mock import Mock

    from fluxtuner.players.base import PlayerError

    player = MpvController()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr("fluxtuner.players.mpv.ensure_mpv_available", lambda: "/usr/bin/mpv")
    process = Mock()
    process.poll.return_value = 1 if failure == "early-exit" else None
    directories = []

    def spawn(*args, **kwargs):
        directories.append(player.ipc_path.parent)
        if failure == "spawn":
            raise OSError("fixture spawn failure")
        return process

    monkeypatch.setattr("fluxtuner.players.mpv.subprocess.Popen", spawn)
    if failure == "not-ready":
        monkeypatch.setattr(player, "_wait_for_ipc_socket", lambda: None)
    with pytest.raises(PlayerError, match="Could not start radio mpv playback"):
        player.play("https://example.com/stream")
    assert len(directories) == 1
    assert not directories[0].exists()
    assert player.process is None
    assert player.ipc_path is None
    assert player._radio_ipc_dir is None
    if failure == "not-ready":
        process.terminate.assert_called_once_with()
        process.wait.assert_called_once_with(timeout=3)
    else:
        process.terminate.assert_not_called()


def test_radio_ipc_directory_is_unique_and_owned(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    first, second = MpvController(), MpvController()
    first.ipc_path = first._new_ipc_path()
    second.ipc_path = second._new_ipc_path()
    first_dir, second_dir = first.ipc_path.parent, second.ipc_path.parent
    try:
        assert first_dir != second_dir
        first.stop()
        assert not first_dir.exists()
        assert second_dir.exists()
    finally:
        first.stop()
        second.stop()
    assert not second_dir.exists()
