"""Normalize official message-history records without fabricating callback events.

This adapter does not fetch messages or advance a checkpoint. Callers must keep
history pagination durable and acknowledge only after the existing intake commits.
"""

import json
from datetime import UTC, datetime


def normalize_history_message(record: dict, *, chat_id: str) -> dict | None:
    if not isinstance(record, dict):
        raise ValueError("Invalid history record")
    if not isinstance(chat_id, str) or not chat_id.startswith("oc_") or len(chat_id) > 200:
        raise ValueError("Invalid history chat identity")
    # Deleted messages and unsupported bodies cannot become alert text.
    if record.get("deleted") is True or record.get("msg_type") != "text":
        return None
    if record.get("chat_id") != chat_id:
        raise ValueError("History message chat identity mismatch")
    message_id = record.get("message_id")
    if not isinstance(message_id, str) or not message_id or len(message_id) > 240:
        raise ValueError("Invalid history message identity")
    try:
        content = json.loads(record["body"]["content"])["text"]
        timestamp = int(record["create_time"])
        datetime.fromtimestamp(timestamp / 1000, UTC)
        sender_type = record["sender"]["sender_type"]
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        raise ValueError("Invalid history message body") from None
    if not isinstance(content, str) or len(content.encode()) > 256_000:
        raise ValueError("Invalid history message text")
    if sender_type not in {"app", "user", "bot"}:
        raise ValueError("Invalid history sender type")
    return {
        "type": "im.message.receive_v1",
        "chat_type": "group",
        "message_type": "text",
        "chat_id": chat_id,
        "message_id": message_id,
        "content": content,
        "sender_type": "bot" if sender_type == "app" else sender_type,
        "create_time": str(timestamp),
        # Keep provenance explicit: this is an API result, not a received event.
        "original_event": {
            "source": "feishu_message_history",
            "message": {
                "message_id": message_id,
                "chat_id": chat_id,
                "msg_type": "text",
                "create_time": str(timestamp),
                "body": {"content": record["body"]["content"]},
                "sender": {"sender_type": sender_type},
            },
        },
    }
