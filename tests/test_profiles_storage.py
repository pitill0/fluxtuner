# SPDX-License-Identifier: MIT

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

import pytest

from fluxtuner.core import db, profiles


def patch_db_file(tmp_path: Path, monkeypatch) -> Path:
    db_file = tmp_path / "fluxtuner.db"
    monkeypatch.setattr(db, "DB_FILE", db_file)
    return db_file


def test_get_profile_by_name_returns_default_profile(
    tmp_path: Path,
    monkeypatch,
) -> None:
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()

    with db.connect() as conn:
        profile = profiles.get_profile_by_name(conn, "default")

    assert profile is not None
    assert profile["name"] == "default"
    assert profile["display_name"] == "Default"


def test_get_profile_by_name_is_case_insensitive(
    tmp_path: Path,
    monkeypatch,
) -> None:
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()

    with db.connect() as conn:
        profile = profiles.get_profile_by_name(conn, "DEFAULT")

    assert profile is not None
    assert profile["name"] == "default"


def test_get_profile_by_name_returns_none_for_blank_name(
    tmp_path: Path,
    monkeypatch,
) -> None:
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()

    with db.connect() as conn:
        profile = profiles.get_profile_by_name(conn, "   ")

    assert profile is None


def test_get_or_create_profile_creates_profile(
    tmp_path: Path,
    monkeypatch,
) -> None:
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()

    with db.connect() as conn:
        profile_id = profiles.get_or_create_profile(
            conn,
            "work",
            display_name="Work",
        )
        profile = profiles.get_profile_by_name(conn, "work")

    assert profile is not None
    assert profile["id"] == profile_id
    assert profile["name"] == "work"
    assert profile["display_name"] == "Work"


def test_get_or_create_profile_reuses_existing_profile_case_insensitive(
    tmp_path: Path,
    monkeypatch,
) -> None:
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()

    with db.connect() as conn:
        first_profile_id = profiles.get_or_create_profile(
            conn,
            "work",
            display_name="Work",
        )
        second_profile_id = profiles.get_or_create_profile(
            conn,
            "WORK",
            display_name="Ignored",
        )
        profile = profiles.get_profile_by_name(conn, "work")

    assert second_profile_id == first_profile_id
    assert profile is not None
    assert profile["display_name"] == "Work"


def test_get_or_create_profile_requires_name(
    tmp_path: Path,
    monkeypatch,
) -> None:
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()

    with db.connect() as conn:
        try:
            profiles.get_or_create_profile(conn, "   ")
        except ValueError as exc:
            assert str(exc) == "Profile name is required."
        else:
            raise AssertionError("Expected ValueError")


def test_list_profiles_returns_profiles_in_creation_order(
    tmp_path: Path,
    monkeypatch,
) -> None:
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()

    with db.connect() as conn:
        profiles.get_or_create_profile(conn, "work", display_name="Work")
        profiles.get_or_create_profile(conn, "testing", display_name="Testing")
        loaded = profiles.list_profiles(conn)

    assert [(item["name"], item["display_name"]) for item in loaded] == [
        ("default", "Default"),
        ("work", "Work"),
        ("testing", "Testing"),
    ]


def test_profiles_are_unique_per_user(
    tmp_path: Path,
    monkeypatch,
) -> None:
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()

    with db.connect() as conn:
        laura_id = db.get_or_create_user(conn, "laura")
        guest_id = db.get_or_create_user(conn, "guest")

        laura_profile_id = profiles.get_or_create_profile(
            conn,
            "work",
            user_id=laura_id,
        )
        guest_profile_id = profiles.get_or_create_profile(
            conn,
            "work",
            user_id=guest_id,
        )
        repeated_laura_profile_id = profiles.get_or_create_profile(
            conn,
            "WORK",
            user_id=laura_id,
        )

        laura_profiles = profiles.list_profiles(conn, user_id=laura_id)
        guest_profiles = profiles.list_profiles(conn, user_id=guest_id)

    assert laura_profile_id != guest_profile_id
    assert repeated_laura_profile_id == laura_profile_id
    assert [profile["name"] for profile in laura_profiles] == ["work"]
    assert [profile["name"] for profile in guest_profiles] == ["work"]


def test_load_profiles_does_not_reinitialize_current_database(
    tmp_path: Path,
    monkeypatch,
) -> None:
    patch_db_file(tmp_path, monkeypatch)
    db.init_db()

    def forbidden_init_db(*_args, **_kwargs):
        raise AssertionError("load_profiles reinitialized a current database")

    monkeypatch.setattr(db, "init_db", forbidden_init_db)

    loaded = profiles.load_profiles()

    assert loaded
    assert loaded[0]["name"] == "default"


def test_default_profile_concurrent_creation(tmp_path: Path, monkeypatch) -> None:
    db_file = patch_db_file(tmp_path, monkeypatch)
    db.init_db()
    with closing(db.connect(db_file)) as conn, conn:
        user_id = db.get_or_create_user(conn, "concurrent-profile-user")

    # Every worker reaches the insertion only after observing the missing row.
    barrier = Barrier(8, timeout=10)
    original_now = db.utc_now

    def synchronized_now() -> str:
        barrier.wait()
        return original_now()

    def create_profile() -> int:
        with closing(db.connect(db_file)) as conn, conn:
            return db.ensure_default_profile(conn, user_id=user_id)

    with monkeypatch.context() as patch:
        patch.setattr(db, "utc_now", synchronized_now)
        with ThreadPoolExecutor(max_workers=8) as executor:
            futures = [executor.submit(create_profile) for _ in range(8)]
            ids = [future.result(timeout=20) for future in futures]

    assert len(set(ids)) == 1
    with closing(db.connect(db_file)) as conn:
        rows = conn.execute("SELECT id FROM profiles WHERE user_id = ?", (user_id,)).fetchall()
        assert [row["id"] for row in rows] == [ids[0]]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_default_profile_does_not_hide_foreign_key_errors(tmp_path: Path, monkeypatch) -> None:
    db_file = patch_db_file(tmp_path, monkeypatch)
    db.init_db()
    with closing(db.connect(db_file)) as conn, pytest.raises(sqlite3.IntegrityError):
        db.ensure_default_profile(conn, user_id=999999)


def test_default_profile_before_unique_index_migration(tmp_path: Path, monkeypatch) -> None:
    db_file = patch_db_file(tmp_path, monkeypatch)
    with closing(db.connect(db_file)) as conn, conn:
        db.create_schema(conn)
        user_id = db.ensure_default_user(conn)
        assert not any(
            row["name"] == "idx_profiles_user_name_nocase"
            for row in conn.execute("PRAGMA index_list(profiles)")
        )
        profile_id = db.ensure_default_profile(conn, user_id=user_id)
        assert db.ensure_default_profile(conn, user_id=user_id) == profile_id
        assert (
            conn.execute("SELECT COUNT(*) FROM profiles WHERE user_id = ?", (user_id,)).fetchone()[
                0
            ]
            == 1
        )
