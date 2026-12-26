# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC

"""Run the browser queue contracts with Node, including Python semantic parity."""

import json
import random
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run_node(*args, payload=None):
    node = shutil.which("node")
    if not node:
        if __name__ == "__main__":
            raise RuntimeError("Node.js is required for the engineering gate")
        import pytest

        pytest.skip("Node.js is not installed")
    result = subprocess.run(
        [node, "tests/web_local_queue.mjs", *args],
        cwd=ROOT,
        input=payload,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def _check_behavior():
    output = _run_node()
    assert "BEHAVIOR_GATE=PASS" in output
    assert "TRANSITIONS=20000" in output
    return output


class _ZeroRandom:
    def shuffle(self, items):
        for i in range(len(items) - 1, 0, -1):
            items[i], items[0] = items[0], items[i]


def _snapshot(queue):
    if queue is None:
        return None
    return {
        "current": int(queue.current.title),
        "order": list(queue.order),
        "cursor": queue.cursor,
        "shuffle": queue.shuffle,
        "repeat": queue.repeat,
        "visited": sorted(queue.visited),
    }


def _parity_cases():
    from unittest.mock import patch

    from fluxtuner.core.local_audio import LocalTrack
    from fluxtuner.core.local_queue import LocalQueue

    rng = random.Random(426)
    modes = ("off", "all", "one")
    root = Path("/synthetic")
    cases = []
    with patch("fluxtuner.core.local_queue.SystemRandom", _ZeroRandom):
        for _ in range(240):
            n = rng.randint(1, 32)
            index = rng.randrange(n)
            shuffle = rng.choice((True, False))
            repeat = rng.choice(modes)
            tracks = tuple(LocalTrack(root / f"{i}.mp3", str(i)) for i in range(n))
            queue = LocalQueue.start(root, tracks, index, shuffle=shuffle, repeat=repeat)
            steps = []
            cases.append([n, index, shuffle, repeat, _snapshot(queue), steps])
            for _ in range(50):
                action = rng.choice(("next", "previous", "eof", "modes"))
                op = [action]
                if action == "modes":
                    new_shuffle, new_repeat = rng.choice((True, False)), rng.choice(modes)
                    op.extend((new_shuffle, new_repeat))
                    queue = queue.with_modes(new_shuffle, new_repeat)
                elif action == "previous":
                    queue = queue.previous()
                else:
                    queue = queue.next(automatic=action == "eof")
                steps.append([op, _snapshot(queue)])
                if queue is None:
                    break
    return cases


def _check_parity():
    output = _run_node("--parity", payload=json.dumps(_parity_cases()))
    assert "PYTHON_PARITY=PASS CASES=240" in output
    return output


def test_local_queue_behavior():
    _check_behavior()


def test_local_queue_python_parity():
    _check_parity()


if __name__ == "__main__":
    # Standalone gate does not require the global pytest or application install.
    sys.path.insert(0, str(ROOT))
    print(_check_behavior(), end="")
    print(_check_parity(), end="")
