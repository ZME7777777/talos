import sqlite3
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from talos.modules.response_spaces.application.history_reconciliation import HistoryReconciler

PREFIX = "talos.modules.response_spaces.application.history_reconciliation."


def setup():
    binding = SimpleNamespace(owner_user_id="owner", space_id="space", chat_ids={"oc_group"})
    spool = SimpleNamespace(connection=sqlite3.connect(":memory:"))
    client = Mock()
    client.page.return_value = ([{"message_id": "message"}], False, None)
    return binding, spool, client


def test_committed_delivery_precedes_checkpoint_advance():
    binding, spool, client = setup()
    committed = Mock(return_value={"accepted": True})
    reconciler = HistoryReconciler(client, "sessions", clock=lambda: 1000, monotonic=lambda: 1)
    with (
        patch(
            PREFIX + "normalize_history_message",
            return_value={"message_id": "message", "create_time": "900000"},
        ),
        patch(
            PREFIX + "CommittedCollectorDelivery",
            return_value=committed,
        ) as factory,
    ):
        reconciler.tick([(binding, spool)], stop=Event())
    factory.assert_called_once_with("sessions", owner_user_id="owner", space_id="space")
    committed.assert_called_once_with({"message_id": "message", "create_time": "900000"})
    assert spool.connection.execute("select completed from history_checkpoints").fetchone() == (1,)


def test_failed_delivery_keeps_original_page_for_retry():
    binding, spool, client = setup()
    reconciler = HistoryReconciler(client, "sessions", clock=lambda: 1000, monotonic=lambda: 1)
    with (
        patch(PREFIX + "normalize_history_message", return_value={"create_time": "900000"}),
        patch(
            PREFIX + "CommittedCollectorDelivery",
            return_value=Mock(side_effect=RuntimeError()),
        ),
        pytest.raises(RuntimeError),
    ):
        reconciler.tick([(binding, spool)], stop=Event())
    assert spool.connection.execute(
        "select completed,page_token from history_checkpoints"
    ).fetchone() == (0, None)


def test_stop_does_not_fetch_history():
    binding, spool, client = setup()
    stop = Event()
    stop.set()
    HistoryReconciler(client, "sessions").tick([(binding, spool)], stop=stop)
    client.page.assert_not_called()


def test_removed_destination_is_not_read_from_stale_rotation():
    binding, spool, client = setup()
    ticks = iter([1, 1, 4, 4])
    reconciler = HistoryReconciler(
        client, "sessions", clock=lambda: 1000, monotonic=lambda: next(ticks)
    )
    client.page.return_value = ([], False, None)
    reconciler.tick([(binding, spool)], stop=Event())
    client.page.reset_mock()
    reconciler.tick([], stop=Event())
    client.page.assert_not_called()


def test_failing_destination_does_not_starve_other_spaces():
    binding, spool, client = setup()
    other = SimpleNamespace(owner_user_id="owner", space_id="space-b", chat_ids={"oc_other"})
    other_spool = SimpleNamespace(connection=sqlite3.connect(":memory:"))
    ticks = iter([1, 1, 4, 4])
    reconciler = HistoryReconciler(
        client, "sessions", clock=lambda: 1000, monotonic=lambda: next(ticks)
    )
    client.page.side_effect = [RuntimeError("source unavailable"), ([], False, None)]
    destinations = [(binding, spool), (other, other_spool)]
    with pytest.raises(RuntimeError):
        reconciler.tick(destinations, stop=Event())
    reconciler.tick(destinations, stop=Event())
    assert [call.args[0] for call in client.page.call_args_list] == ["oc_group", "oc_other"]
    assert spool.connection.execute("select completed from history_checkpoints").fetchone() == (0,)
    assert other_spool.connection.execute(
        "select completed from history_checkpoints"
    ).fetchone() == (1,)


@pytest.mark.parametrize("timestamp", ["699999", "1001000"])
def test_out_of_window_history_record_cannot_commit_or_advance(timestamp):
    binding, spool, client = setup()
    reconciler = HistoryReconciler(client, "sessions", clock=lambda: 1000, monotonic=lambda: 1)
    committed = Mock(return_value={"accepted": True})
    with (
        patch(PREFIX + "normalize_history_message", return_value={"create_time": timestamp}),
        patch(PREFIX + "CommittedCollectorDelivery", return_value=committed),
        pytest.raises(ValueError, match="outside requested window"),
    ):
        reconciler.tick([(binding, spool)], stop=Event())
    committed.assert_not_called()
    assert spool.connection.execute(
        "select completed,page_token from history_checkpoints"
    ).fetchone() == (0, None)
