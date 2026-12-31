# SPDX-License-Identifier: MIT
from __future__ import annotations

import json
import math
import os
import socket
import subprocess  # nosec B404
import tempfile
import time
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fluxtuner.logging_config import get_logger
from fluxtuner.players.base import LocalIPCTimeout, PlayerAdapter, PlayerError
from fluxtuner.players.capabilities import PlayerCapabilities
from fluxtuner.players.local_audio import resolve_local_mp3
from fluxtuner.players.security import resolve_executable, validate_stream_url

logger = get_logger(__name__)

# Bound local IPC independently of the unchanged radio command timeout.
_LOCAL_IPC_TIMEOUT = 0.25
_LOCAL_STOP_TIMEOUT = 0.25

# Linux accepts at most 107 pathname bytes; other Unix platforms can be shorter.
# Keep a private directory even when an isolated TMPDIR is too deeply nested.
_MAX_IPC_PATH_BYTES = 103


def _private_ipc_dir(prefix: str, *, base: str | None = None) -> Path:
    try:
        directory = Path(tempfile.mkdtemp(prefix=prefix, dir=base))
    except OSError:
        if base is None:
            raise
    else:
        if len(os.fsencode(directory / "mpv.sock")) <= _MAX_IPC_PATH_BYTES:
            return directory
        directory.rmdir()
    # mkdtemp creates an unpredictable, owner-only directory (0700).
    return Path(tempfile.mkdtemp(prefix=prefix, dir="/tmp"))  # nosec B108


def is_mpv_available() -> bool:
    """Return True when mpv is installed and available in PATH."""
    try:
        resolve_executable("mpv")
        return True
    except PlayerError:
        return False


def ensure_mpv_available() -> str:
    """Return the resolved mpv path or fail early."""
    return resolve_executable("mpv")


def play_stream(url: str) -> None:
    """Play a stream URL using mpv and block until mpv exits."""
    mpv_path = ensure_mpv_available()
    safe_url = validate_stream_url(url)

    logger.debug("Starting blocking mpv playback")
    with suppress(KeyboardInterrupt):
        subprocess.run([mpv_path, "--no-video", safe_url], check=False)  # noqa: S603  # nosec B603
    logger.debug("Blocking mpv playback finished")


@dataclass
class MpvController(PlayerAdapter):
    """Non-blocking mpv controller using mpv's JSON IPC socket."""

    process: subprocess.Popen[bytes] | None = field(default=None, init=False)
    ipc_path: Path | None = field(default=None, init=False)
    volume_step: int = 5
    _request_id: int = field(default=0, init=False)

    _radio_ipc_dir: Path | None = field(default=None, init=False)
    _local_ipc_dir: Path | None = field(default=None, init=False)
    _local_ipc_failed: bool = field(default=False, init=False)
    _podcast_ipc_dir: Path | None = field(default=None, init=False)

    def _restricted_session(self) -> bool:
        return self._local_ipc_dir is not None or self._podcast_ipc_dir is not None

    @classmethod
    def is_available(cls) -> bool:
        try:
            ensure_mpv_available()
            return True
        except PlayerError:
            return False

    @classmethod
    def capabilities(cls) -> PlayerCapabilities:
        return PlayerCapabilities(
            general_purpose=True,
            supports_pause=True,
            supports_volume=True,
            supports_mute=True,
            supports_local_audio=True,
            supports_local_seek=True,
        )

    def play(self, url: str) -> None:
        """Play a stream URL.

        If mpv is already running, replace the stream using IPC. This keeps the
        session alive and makes switching stations feel much smoother.
        """
        mpv_path = ensure_mpv_available()
        safe_url = validate_stream_url(url)

        logger.debug("Starting mpv playback")

        if self.is_playing() and self._restricted_session():
            self.stop()

        if self.is_playing():
            logger.debug("Replacing current mpv stream through IPC")
            self.load(safe_url)
            return

        try:
            self.ipc_path = self._new_ipc_path()
            self.process = subprocess.Popen(  # noqa: S603  # nosec B603
                [
                    mpv_path,
                    "--no-video",
                    "--really-quiet",
                    "--force-window=no",
                    f"--input-ipc-server={self.ipc_path}",
                    safe_url,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._wait_for_ipc_socket()
            if not self.ipc_path.exists():
                raise PlayerError("Radio mpv IPC socket was not ready.")
        except (OSError, PlayerError) as exc:
            # Do not leave an audible, uncontrolled radio process behind.
            # Terminate directly: the IPC endpoint may never have become ready.
            try:
                if self.process is not None and self.process.poll() is None:
                    self._terminate_process(self.process, local=False)
            except (OSError, subprocess.TimeoutExpired) as cleanup_exc:
                # Keep ownership so that stop() can retry cleanup.
                raise PlayerError("Could not stop failed radio mpv startup.") from cleanup_exc
            self.process = None
            self._cleanup_ipc_socket()
            raise PlayerError("Could not start radio mpv playback.") from exc
        logger.debug("mpv playback process started")

    def play_file(self, path: Path, *, root: Path) -> None:
        """Start a separate, restricted MP3 session (experimental)."""
        self._play_local(path, root=root, keep_open=False)

    def play_queued_file(self, path: Path, *, root: Path) -> None:
        self._play_local(path, root=root, keep_open=True)

    def local_eof_reached(self) -> bool:
        return self._local_ipc_dir is not None and self.get_property("eof-reached") is True

    def _play_local(self, path: Path, *, root: Path, keep_open: bool) -> None:
        safe_path = resolve_local_mp3(path, root=root)
        mpv_path = ensure_mpv_available()
        self.stop()
        # Never reuse a radio process for local audio or vice versa.
        try:
            self._local_ipc_dir = _private_ipc_dir("ft-local-")
            self.ipc_path = self._local_ipc_dir / "mpv.sock"
            self.process = subprocess.Popen(  # noqa: S603  # nosec B603
                [
                    mpv_path,
                    "--no-config",
                    "--load-scripts=no",
                    "--ytdl=no",
                    "--no-video",
                    "--really-quiet",
                    "--force-window=no",
                    "--idle=no",
                    f"--keep-open={'yes' if keep_open else 'no'}",
                    "--no-input-terminal",
                    "--no-resume-playback",
                    "--audio-display=no",
                    "--autoload-files=no",
                    "--demuxer=lavf",
                    "--demuxer-lavf-format=mp3",
                    "--demuxer-lavf-o=protocol_whitelist=file",
                    f"--input-ipc-server={self.ipc_path}",
                    "--",
                    str(safe_path),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._wait_for_ipc_socket()
            if not self.ipc_path.exists():
                raise PlayerError("Local mpv IPC socket was not ready.")
        except (OSError, PlayerError) as exc:
            self.stop()
            raise PlayerError("Could not start local mpv playback.") from exc

    def play_podcast(self, url: str, *, demuxer: str) -> None:
        """Start a new restricted episode after the caller's protected media probe.

        The worker must probe immediately before playback. mpv still performs
        its own DNS resolution and redirects; this is not a pinned connection.
        """
        safe_url = validate_stream_url(url)
        target = urlsplit(safe_url)
        if (
            target.scheme != "https"
            or target.username is not None
            or target.password is not None
            or target.fragment
            or demuxer not in {"mp3", "aac", "mov"}
        ):
            raise PlayerError("Unsupported podcast media.")
        mpv_path = ensure_mpv_available()
        self.stop()
        try:
            self._podcast_ipc_dir = _private_ipc_dir("ft-podcast-")
            self.ipc_path = self._podcast_ipc_dir / "mpv.sock"
            env = {
                key: value
                for key, value in os.environ.items()
                if key.lower() not in {"http_proxy", "https_proxy", "all_proxy", "no_proxy"}
            }
            self.process = subprocess.Popen(  # noqa: S603  # nosec B603
                [
                    mpv_path,
                    "--no-config",
                    "--load-scripts=no",
                    "--ytdl=no",
                    "--load-unsafe-playlists=no",
                    "--no-video",
                    "--really-quiet",
                    "--force-window=no",
                    "--idle=no",
                    "--keep-open=yes",
                    "--no-input-terminal",
                    "--no-resume-playback",
                    "--audio-display=no",
                    "--autoload-files=no",
                    "--tls-verify=yes",
                    "--network-timeout=8",
                    "--demuxer=lavf",
                    f"--demuxer-lavf-format={demuxer}",
                    "--demuxer-lavf-o-append=protocol_whitelist=https,tls,tcp",
                    "--stream-lavf-o-append=protocol_whitelist=https,tls,tcp",
                    f"--input-ipc-server={self.ipc_path}",
                    "--",
                    safe_url,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
            )
            self._wait_for_ipc_socket()
            if not self.ipc_path.exists():
                raise PlayerError("Podcast mpv IPC socket was not ready.")
        except PlayerError:
            self.stop()
            raise
        except OSError as exc:
            self.stop()
            raise PlayerError("Could not start podcast playback.") from exc

    def seek_podcast(self, seconds: float) -> None:
        if self._podcast_ipc_dir is None or not self.is_playing():
            raise PlayerError("No active podcast session.")
        if not math.isfinite(seconds) or seconds < 0:
            raise PlayerError("Invalid podcast seek position.")
        if self.get_property("seekable") is not True:
            raise PlayerError("Podcast media is not seekable.")
        duration = self.get_property("duration")
        if (
            not isinstance(duration, (int, float))
            or isinstance(duration, bool)
            or not math.isfinite(duration)
            or duration <= 0
        ):
            raise PlayerError("Podcast duration unavailable.")
        response = self.command(["seek", min(seconds, duration), "absolute", "exact"])
        if not response or response.get("error") != "success":
            raise PlayerError("Podcast seek failed.")

    def load(self, url: str) -> None:
        """Replace the currently playing URL without restarting mpv."""
        safe_url = validate_stream_url(url)
        if self._restricted_session():
            raise PlayerError("Cannot load radio into a restricted playback session.")
        logger.debug("Loading replacement stream into mpv")
        self.command(["loadfile", safe_url, "replace"])

    def stop(self) -> None:
        """Stop the current mpv process if it is still running."""
        if not self.process:
            logger.debug("mpv stop requested without active process")
            self._cleanup_ipc_socket()
            return

        process = self.process
        if process.poll() is None:
            logger.debug("Stopping mpv playback process")
            local = self._restricted_session()
            if local and self._local_ipc_failed:
                # A failed local IPC request already established that a graceful
                # quit may block. Do not incur another IPC timeout on this path.
                self._terminate_process(process, local=True)
            else:
                try:
                    self.command(["quit"])
                    process.wait(timeout=_LOCAL_STOP_TIMEOUT if local else 2)
                except Exception:  # noqa: BLE001
                    logger.debug("Graceful mpv stop failed; terminating process", exc_info=True)
                    self._terminate_process(process, local=local)

        self.process = None
        self._cleanup_ipc_socket()
        logger.debug("mpv playback process stopped")

    @staticmethod
    def _terminate_process(process: subprocess.Popen[bytes], *, local: bool) -> None:
        with suppress(ProcessLookupError):
            process.terminate()
        try:
            process.wait(timeout=_LOCAL_STOP_TIMEOUT if local else 3)
        except subprocess.TimeoutExpired:
            logger.debug("mpv process did not terminate; killing process", exc_info=True)
            with suppress(ProcessLookupError):
                process.kill()
            process.wait(timeout=0.5 if local else 3)

    def is_playing(self) -> bool:
        """Return True if mpv is currently running."""
        if self.process is None:
            self._cleanup_ipc_socket()
            return False

        if self.process.poll() is None:
            return True

        self.process = None
        self._cleanup_ipc_socket()
        return False

    def toggle_pause(self) -> None:
        """Toggle pause/resume in the current mpv instance."""
        response = self.command(["cycle", "pause"])
        if self._restricted_session() and (not response or response.get("error") != "success"):
            raise PlayerError("Local pause/resume failed.")

    def seek_local(self, seconds: float) -> None:
        if self._local_ipc_dir is None or not self.is_playing():
            raise PlayerError("No active local audio session.")
        if not math.isfinite(seconds) or seconds < 0:
            raise PlayerError("Invalid local seek position.")
        duration = self.get_property("duration")
        if (
            not isinstance(duration, (int, float))
            or isinstance(duration, bool)
            or not math.isfinite(duration)
            or duration <= 0
        ):
            raise PlayerError("Local duration unavailable.")
        response = self.command(["seek", min(seconds, duration), "absolute", "exact"])
        if not response or response.get("error") != "success":
            raise PlayerError("Local seek failed.")

    def toggle_mute(self) -> None:
        """Toggle mute in the current mpv instance."""
        self.command(["cycle", "mute"])

    def volume_up(self) -> None:
        """Increase playback volume."""
        self.command(["add", "volume", self.volume_step])

    def volume_down(self) -> None:
        """Decrease playback volume."""
        self.command(["add", "volume", -self.volume_step])

    def set_volume(self, volume: int | float) -> None:
        """Set playback volume to an absolute value."""
        safe_volume = max(0, min(100, int(round(volume))))
        self.command(["set_property", "volume", safe_volume])

    def set_mute(self, muted: bool) -> None:
        """Set mute to an absolute value."""
        self.command(["set_property", "mute", bool(muted)])

    def get_property(self, name: str) -> Any:
        """Return an mpv property through JSON IPC."""
        response = self.command(["get_property", name])
        if not response or response.get("error") != "success":
            return None
        return response.get("data")

    def get_state(self) -> dict[str, Any]:
        """Return a compact snapshot of the current mpv state."""
        if not self.is_playing():
            return {"playing": False}
        state = {
            "playing": True,
            "paused": bool(self.get_property("pause")),
            "muted": bool(self.get_property("mute")),
            "volume": self.get_property("volume"),
        }
        if self._restricted_session():
            state["position"] = self.get_property("time-pos")
            state["duration"] = self.get_property("duration")
        if self._podcast_ipc_dir is not None:
            state["seekable"] = self.get_property("seekable") is True
            state["eof"] = self.get_property("eof-reached") is True
        return state

    def _next_request_payload(self, command: list[Any]) -> tuple[int, bytes]:
        self._request_id += 1
        request_id = self._request_id
        payload = (
            json.dumps(
                {"command": command, "request_id": request_id},
            ).encode("utf-8")
            + b"\n"
        )
        return request_id, payload

    def command(self, command: list[Any]) -> dict[str, Any] | None:
        """Send a JSON IPC command to mpv and return the matching response.

        mpv can emit async event messages on the IPC socket. A request_id lets us
        ignore those events and read until the response for this command arrives.
        """
        if not self.is_playing() or not self.ipc_path:
            raise PlayerError("No active mpv playback session.")

        request_id, payload = self._next_request_payload(command)

        local = self._restricted_session()
        deadline = time.monotonic() + _LOCAL_IPC_TIMEOUT if local else None
        try:
            response = self._exchange_ipc(request_id, payload, deadline)
        except TimeoutError as exc:
            if not local:
                raise
            self._local_ipc_failed = True
            raise LocalIPCTimeout("Local mpv IPC failed or timed out.") from exc
        except OSError as exc:
            if not local:
                raise
            self._local_ipc_failed = True
            raise PlayerError("Local mpv IPC failed.") from exc
        if local:
            if response is None and command != ["quit"]:
                self._local_ipc_failed = True
                raise PlayerError("Local mpv IPC closed without a response.")
            self._local_ipc_failed = False
        return response

    @staticmethod
    def _ipc_timeout(deadline: float | None) -> float:
        if deadline is None:
            return 1.5
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Local mpv IPC deadline exceeded.")
        return remaining

    def _exchange_ipc(
        self, request_id: int, payload: bytes, deadline: float | None
    ) -> dict[str, Any] | None:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(self._ipc_timeout(deadline))
            client.connect(str(self.ipc_path))
            client.settimeout(self._ipc_timeout(deadline))
            client.sendall(payload)

            buffer = b""
            while True:
                client.settimeout(self._ipc_timeout(deadline))
                chunk = client.recv(4096)
                if not chunk:
                    logger.debug("mpv IPC socket closed before command response")
                    return None
                buffer += chunk

                while b"\n" in buffer:
                    line, buffer = buffer.split(b"\n", 1)
                    if not line.strip():
                        continue
                    try:
                        message = json.loads(line.decode("utf-8"))
                    except json.JSONDecodeError:
                        logger.debug("Ignoring invalid JSON message from mpv IPC")
                        continue
                    if message.get("request_id") == request_id:
                        return message

    def _new_ipc_path(self) -> Path:
        runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or None
        self._radio_ipc_dir = _private_ipc_dir("ft-radio-", base=runtime_dir)
        return self._radio_ipc_dir / "mpv.sock"

    def _wait_for_ipc_socket(self, timeout: float = 2.0) -> None:
        if not self.ipc_path:
            return

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.ipc_path.exists():
                return
            if self.process and self.process.poll() is not None:
                logger.debug("mpv exited before IPC socket became ready")
                raise PlayerError("mpv exited before the IPC socket was ready.")
            time.sleep(0.05)

    def _cleanup_ipc_socket(self) -> None:
        if self.ipc_path and self.ipc_path.exists():
            with suppress(OSError):
                self.ipc_path.unlink()
        self.ipc_path = None
        if self._radio_ipc_dir is not None:
            with suppress(OSError):
                self._radio_ipc_dir.rmdir()
            self._radio_ipc_dir = None
        if self._local_ipc_dir is not None:
            with suppress(OSError):
                self._local_ipc_dir.rmdir()
            self._local_ipc_dir = None
        if self._podcast_ipc_dir is not None:
            with suppress(OSError):
                self._podcast_ipc_dir.rmdir()
            self._podcast_ipc_dir = None
        self._local_ipc_failed = False

    def supports_pause(self) -> bool:
        return True

    def supports_volume(self) -> bool:
        return True

    def supports_mute(self) -> bool:
        return True
