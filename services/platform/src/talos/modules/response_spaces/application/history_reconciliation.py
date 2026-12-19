"""Bounded history catch-up through the same committed, owner-scoped intake."""

import time
from collections import deque

from talos.modules.response_spaces.application.collector_delivery import CommittedCollectorDelivery
from talos.modules.response_spaces.infrastructure.feishu_history import normalize_history_message
from talos.modules.response_spaces.infrastructure.history_checkpoint import HistoryCheckpoint


class HistoryReconciler:
    def __init__(self, client, sessions, *, clock=time.time, monotonic=time.monotonic):
        self.client, self.sessions = client, sessions
        self.clock, self.monotonic = clock, monotonic
        self._next = 0
        self._rotation = deque()

    def tick(self, destinations, *, stop):
        """One page per tick, fair across destinations; failures retain coverage."""
        if stop.is_set() or self.monotonic() < self._next:
            return
        self._next = self.monotonic() + 2
        current = {
            (binding.owner_user_id, binding.space_id, chat): (binding, spool)
            for binding, spool in destinations
            for chat in binding.chat_ids
        }
        self._rotation = deque(key for key in self._rotation if key in current)
        known = set(self._rotation)
        self._rotation.extend(sorted(key for key in current if key not in known))
        if not self._rotation:
            return
        key = self._rotation.popleft()
        self._rotation.append(key)
        binding, spool = current[key]
        chat = key[2]
        checkpoint = HistoryCheckpoint(spool.connection)
        now = int(self.clock())
        window = checkpoint.window(chat, now_seconds=now, initial_seconds=max(0, now - 300))
        records, more, token = self.client.page(chat, window)
        committed = CommittedCollectorDelivery(
            self.sessions,
            owner_user_id=binding.owner_user_id,
            space_id=binding.space_id,
        )

        def deliver(record):
            if stop.is_set():
                raise InterruptedError("History delivery stopped")
            payload = normalize_history_message(record, chat_id=chat)
            if payload is not None:
                # Feishu history bounds are seconds; message timestamps are
                # milliseconds. Reject unexpected records before intake so a
                # malformed page cannot silently expand collection coverage.
                timestamp = int(payload["create_time"])
                if timestamp < window[0] * 1000 or timestamp >= (window[1] + 1) * 1000:
                    raise ValueError("History message outside requested window")
                result = committed(payload)
                if result.get("accepted") is not True:
                    # A removed trigger must not silently advance its checkpoint.
                    raise ValueError("History destination no longer accepts messages")

        checkpoint.deliver_page(
            chat,
            expected_window=window,
            records=records,
            has_more=more,
            next_token=token,
            deliver=deliver,
        )
