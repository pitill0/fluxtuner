from pathlib import Path

import pytest

from fluxtuner.core.local_audio import LocalTrack
from fluxtuner.core.local_queue import LocalQueue


def tracks(root: Path) -> tuple[LocalTrack, ...]:
    return tuple(LocalTrack(root / f"{i}.mp3", str(i)) for i in range(5))


def test_sequential_start_and_end(tmp_path):
    collection = tracks(tmp_path)
    queue = LocalQueue.start(tmp_path, collection, 2)
    assert queue.current == collection[2]
    assert queue.previous().current == collection[1]
    assert queue.next().current == collection[3]
    assert queue.next().next().next() is None
    assert queue.cursor == 2


def test_shuffle_visits_every_track_once(tmp_path):
    collection = tracks(tmp_path)
    queue = LocalQueue.start(tmp_path, collection, 3, shuffle=True)
    assert queue.current == collection[3]
    visited = []
    while queue is not None:
        visited.append(queue.current)
        queue = queue.next(automatic=True)
    assert len(visited) == len(collection)
    assert set(visited) == set(collection)


def test_repeat_modes_and_manual_navigation(tmp_path):
    collection = tracks(tmp_path)
    queue = LocalQueue.start(tmp_path, collection, 4, repeat="all")
    assert queue.next(automatic=True).current == collection[0]
    single = LocalQueue.start(tmp_path, collection, 2, repeat="one")
    assert single.next(automatic=True) is single
    assert single.next().current == collection[3]
    assert single.previous().current == collection[1]
    assert LocalQueue.start(tmp_path, collection, 0).previous().current == collection[0]


def test_modes_preserve_current_and_pending_unique(tmp_path):
    collection = tracks(tmp_path)
    queue = LocalQueue.start(tmp_path, collection, 1)
    shuffled = queue.with_modes(True, "all")
    assert shuffled.current == queue.current
    assert shuffled.cursor == 0
    assert set(shuffled.order) == set(queue.order)
    assert shuffled.with_modes(False, "off").order == (1, 0, 2, 3, 4)
    assert shuffled.with_modes(True, "one").order == shuffled.order


@pytest.mark.parametrize("index", [-1, 5])
def test_invalid_selection(tmp_path, index):
    with pytest.raises(ValueError):
        LocalQueue.start(tmp_path, tracks(tmp_path), index)


def test_empty_collection(tmp_path):
    with pytest.raises(ValueError):
        LocalQueue.start(tmp_path, (), 0)


def test_single_track(tmp_path):
    collection = tracks(tmp_path)[:1]
    queue = LocalQueue.start(tmp_path, collection, 0, shuffle=True)
    assert queue.next(automatic=True) is None
    assert queue.with_modes(True, "all").next().current == queue.current


def test_enable_shuffle_mid_collection_includes_unplayed_prefix(tmp_path):
    collection = tracks(tmp_path)
    queue = LocalQueue.start(tmp_path, collection, 2).next()
    assert queue is not None
    queue = queue.with_modes(True, "off")
    assert queue.current == collection[3]
    seen = {collection[2]}
    while queue is not None:
        assert queue.current not in seen
        seen.add(queue.current)
        queue = queue.next(automatic=True)
    assert seen == set(collection)


def test_repeat_wrap_resets_visited_for_next_cycle(tmp_path):
    collection = tracks(tmp_path)
    queue = LocalQueue.start(tmp_path, collection, 4, repeat="all").next()
    assert queue is not None and queue.current == collection[0]
    assert queue.visited == {0}
    queue = queue.with_modes(True, "off")
    assert queue.order[0] == 0
    assert set(queue.order) == set(range(5))


def test_disable_shuffle_sorts_only_unvisited(tmp_path):
    collection = tracks(tmp_path)
    queue = LocalQueue.start(tmp_path, collection, 3, shuffle=True).next()
    assert queue is not None
    current = queue.current
    visited = queue.visited
    linear = queue.with_modes(False, "off")
    assert linear.current == current
    assert linear.order[linear.cursor + 1 :] == tuple(sorted(set(range(5)) - visited))
