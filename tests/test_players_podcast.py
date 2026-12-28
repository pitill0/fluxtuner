import os
import socket
import tempfile
from pathlib import Path
from unittest.mock import Mock

import pytest

from fluxtuner.players.base import LocalIPCTimeout, PlayerError
from fluxtuner.players.mpv import MpvController, _private_ipc_dir


@pytest.mark.parametrize("demuxer", ["mp3", "mov", "aac"])
def test_podcast_has_own_restricted_process(monkeypatch, demuxer):
    calls = []

    class Process:
        finished = False

        def __init__(self, args, **kwargs):
            calls.append((args, kwargs))
            self.socket = Path(
                next(arg.split("=", 1)[1] for arg in args if arg.startswith("--input-ipc-server="))
            )
            self.socket.touch()

        def poll(self):
            return 0 if self.finished else None

    monkeypatch.setattr("fluxtuner.players.mpv.ensure_mpv_available", lambda: "/usr/bin/mpv")
    monkeypatch.setattr("fluxtuner.players.mpv.subprocess.Popen", Process)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example")
    player = MpvController()
    player.play_podcast("https://media.example/a", demuxer=demuxer)
    args, kwargs = calls[0]
    assert args[-2:] == ["--", "https://media.example/a"]
    assert set(
        [
            "--no-config",
            "--load-scripts=no",
            "--ytdl=no",
            "--load-unsafe-playlists=no",
            "--tls-verify=yes",
            "--demuxer-lavf-o-append=protocol_whitelist=https,tls,tcp",
            "--stream-lavf-o-append=protocol_whitelist=https,tls,tcp",
            f"--demuxer-lavf-format={demuxer}",
        ]
    ).issubset(args)
    assert "HTTPS_PROXY" not in kwargs["env"]
    assert player._local_ipc_dir is None
    assert player._podcast_ipc_dir is not None
    with pytest.raises(PlayerError):
        player.load("https://radio.example/stream")
    with pytest.raises(PlayerError):
        player.seek_local(2)
    ipc_dir = player._podcast_ipc_dir
    player.process.finished = True
    assert not player.is_playing()
    assert not ipc_dir.exists()
    assert player._podcast_ipc_dir is None


@pytest.mark.parametrize(
    ("url", "demuxer"),
    [
        ("http://media.example/a", "mp3"),
        ("https://user:pass@media.example/a", "mp3"),
        ("https://media.example/a", "hls"),
    ],
)
def test_invalid_podcast_target_does_not_start(url, demuxer):
    with pytest.raises(PlayerError):
        MpvController().play_podcast(url, demuxer=demuxer)


def test_seek_requires_podcast_and_seekable_duration(tmp_path, monkeypatch):
    player = MpvController()
    with pytest.raises(PlayerError):
        player.seek_podcast(10)
    player._podcast_ipc_dir = tmp_path
    monkeypatch.setattr(player, "is_playing", lambda: True)
    properties = {"seekable": False, "duration": 100}
    monkeypatch.setattr(player, "get_property", properties.get)
    command = Mock(return_value={"error": "success"})
    monkeypatch.setattr(player, "command", command)
    with pytest.raises(PlayerError, match="not seekable"):
        player.seek_podcast(80)
    command.assert_not_called()
    properties["seekable"] = True
    player.seek_podcast(120)
    command.assert_called_once_with(["seek", 100, "absolute", "exact"])


def test_podcast_ipc_timeout_is_not_retried(tmp_path, monkeypatch):
    player = MpvController()
    player._podcast_ipc_dir = tmp_path
    player.ipc_path = tmp_path / "mpv.sock"
    monkeypatch.setattr(player, "is_playing", lambda: True)
    exchange = Mock(side_effect=TimeoutError)
    monkeypatch.setattr(player, "_exchange_ipc", exchange)
    with pytest.raises(LocalIPCTimeout):
        player.toggle_pause()
    assert exchange.call_count == 1
    assert exchange.call_args.args[2] is not None


@pytest.mark.parametrize("prefix", ["ft-local-", "ft-podcast-"])
def test_private_ipc_dir_supports_real_unix_socket_with_long_tmpdir(tmp_path, monkeypatch, prefix):
    nested = tmp_path / ("nested-" * 20)
    nested.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(nested))
    directory = _private_ipc_dir(prefix)
    endpoint = directory / "mpv.sock"
    try:
        assert len(os.fsencode(endpoint)) <= 103
        assert directory.stat().st_mode & 0o777 == 0o700
        with (
            socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server,
            socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client,
        ):
            server.bind(str(endpoint))
            server.listen(1)
            client.connect(str(endpoint))
            connection, _ = server.accept()
            connection.close()
    finally:
        endpoint.unlink(missing_ok=True)
        directory.rmdir()
    assert not list(nested.iterdir())
