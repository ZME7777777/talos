import sqlite3

import pytest

from talos.modules.response_spaces.infrastructure.history_checkpoint import HistoryCheckpoint


def test_delivery_failure_replays_same_window_after_reopen(tmp_path):
    path = tmp_path / "checkpoint.sqlite3"
    connection = sqlite3.connect(path)
    checkpoint = HistoryCheckpoint(connection)
    window = checkpoint.window("oc_group", now_seconds=200, initial_seconds=100)
    delivered = []

    def fail(record):
        delivered.append(record)
        raise RuntimeError("database unavailable")

    with pytest.raises(RuntimeError):
        checkpoint.deliver_page(
            "oc_group",
            expected_window=window,
            records=[1, 2],
            has_more=True,
            next_token="next",
            deliver=fail,
        )
    connection.close()
    connection = sqlite3.connect(path)
    checkpoint = HistoryCheckpoint(connection)
    assert checkpoint.window("oc_group", now_seconds=300, initial_seconds=100) == window
    checkpoint.deliver_page(
        "oc_group",
        expected_window=window,
        records=[1, 2],
        has_more=True,
        next_token="next",
        deliver=delivered.append,
    )
    assert checkpoint.window("oc_group", now_seconds=300, initial_seconds=100) == (100, 200, "next")
    connection.close()


def test_completed_window_overlaps_without_skipping_time():
    checkpoint = HistoryCheckpoint(sqlite3.connect(":memory:"))
    window = checkpoint.window("oc_group", now_seconds=200, initial_seconds=100)
    checkpoint.deliver_page(
        "oc_group",
        expected_window=window,
        records=[],
        has_more=False,
        next_token=None,
        deliver=lambda _: None,
    )
    assert checkpoint.window("oc_group", now_seconds=300, initial_seconds=100) == (170, 300, None)


def test_invalid_or_repeated_cursor_cannot_advance_or_deliver():
    checkpoint = HistoryCheckpoint(sqlite3.connect(":memory:"))
    window = checkpoint.window("oc_group", now_seconds=200, initial_seconds=100)
    with pytest.raises(ValueError):
        checkpoint.deliver_page(
            "oc_group",
            expected_window=window,
            records=[1],
            has_more=True,
            next_token=None,
            deliver=lambda _: pytest.fail(),
        )


def test_moving_bootstrap_floor_cannot_skip_downtime_after_completed_window():
    checkpoint = HistoryCheckpoint(sqlite3.connect(":memory:"))
    window = checkpoint.window("oc_group", now_seconds=200, initial_seconds=100)
    checkpoint.deliver_page(
        "oc_group",
        expected_window=window,
        records=[],
        has_more=False,
        next_token=None,
        deliver=lambda _: None,
    )
    # A restart may calculate a newer bootstrap floor. The persisted coverage,
    # rather than that moving floor, must determine where catch-up begins.
    assert checkpoint.window("oc_group", now_seconds=1000, initial_seconds=900) == (
        170,
        1000,
        None,
    )
