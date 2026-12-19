"""Durable, fixed-window history pagination, advanced after committed delivery."""


class HistoryCheckpoint:
    def __init__(self, connection):
        self.connection = connection
        connection.execute("""CREATE TABLE IF NOT EXISTS history_checkpoints (
            chat_id TEXT PRIMARY KEY,
            start_seconds INTEGER NOT NULL,
            end_seconds INTEGER NOT NULL,
            page_token TEXT,
            completed INTEGER NOT NULL DEFAULT 0
        )""")
        connection.commit()

    def window(self, chat_id, *, now_seconds, initial_seconds):
        if not chat_id.startswith("oc_") or initial_seconds < 0 or now_seconds < initial_seconds:
            raise ValueError("Invalid history window")
        row = self.connection.execute(
            "SELECT start_seconds,end_seconds,page_token,completed FROM history_checkpoints "
            "WHERE chat_id=?",
            (chat_id,),
        ).fetchone()
        if row is None:
            with self.connection:
                self.connection.execute(
                    "INSERT INTO history_checkpoints VALUES (?,?,?,NULL,0)",
                    (chat_id, initial_seconds, now_seconds),
                )
            return initial_seconds, now_seconds, None
        start, end, token, completed = row
        if completed:
            # Small overlap covers same-second delivery and source indexing delay.
            start, end, token = max(initial_seconds, end - 30), max(end, now_seconds), None
            with self.connection:
                self.connection.execute(
                    "UPDATE history_checkpoints SET start_seconds=?,end_seconds=?,"
                    "page_token=NULL,completed=0 WHERE chat_id=?",
                    (start, end, chat_id),
                )
        return start, end, token

    def deliver_page(self, chat_id, *, expected_window, records, has_more, next_token, deliver):
        if type(has_more) is not bool or not isinstance(records, list):
            raise ValueError("Invalid history page")
        if has_more and (
            not isinstance(next_token, str) or not next_token or len(next_token) > 4096
        ):
            raise ValueError("Missing history pagination token")
        row = self.connection.execute(
            "SELECT start_seconds,end_seconds,page_token,completed FROM history_checkpoints "
            "WHERE chat_id=?",
            (chat_id,),
        ).fetchone()
        if row is None or row[3] or tuple(row[:3]) != tuple(expected_window):
            raise ValueError("Stale history page")
        if has_more and next_token == row[2]:
            raise ValueError("History pagination did not advance")
        # The callback must commit intake before returning. Partial delivery is
        # retried by stable source message identity; no checkpoint moves on failure.
        for record in records:
            deliver(record)
        with self.connection:
            changed = self.connection.execute(
                "UPDATE history_checkpoints SET page_token=?,completed=? WHERE chat_id=? "
                "AND start_seconds=? AND end_seconds=? AND page_token IS ? AND completed=0",
                (next_token if has_more else None, int(not has_more), chat_id, *expected_window),
            ).rowcount
            if changed != 1:
                raise ValueError("History checkpoint changed during delivery")
