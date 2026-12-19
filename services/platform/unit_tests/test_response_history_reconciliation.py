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
        patch(PREFIX + "normalize_history_message", return_value={"message_id": "message"}),
        patch(
            PREFIX + "CommittedCollectorDelivery",
            return_value=committed,
        ) as factory,
    ):
        reconciler.tick([(binding, spool)], stop=Event())
    factory.assert_called_once_with("sessions", owner_user_id="owner", space_id="space")
    committed.assert_called_once_with({"message_id": "message"})
    assert spool.connection.execute("select completed from history_checkpoints").fetchone() == (1,)


def test_failed_delivery_keeps_original_page_for_retry():
    binding, spool, client = setup()
    reconciler = HistoryReconciler(client, "sessions", clock=lambda: 1000, monotonic=lambda: 1)
    with (
        patch(PREFIX + "normalize_history_message", return_value={}),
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
