from copy import deepcopy

import pytest

from talos.modules.response_spaces.infrastructure.feishu_history import normalize_history_message


def message():
    return {
        "message_id": "om_history_1",
        "chat_id": "oc_group",
        "msg_type": "text",
        "create_time": "1797700484843",
        "body": {"content": '{"text":"ERROR disk readonly"}'},
        "sender": {"sender_type": "app"},
    }


def test_history_preserves_message_identity_and_explicit_provenance():
    record = message()
    result = normalize_history_message(record, chat_id="oc_group")
    assert result["message_id"] == record["message_id"]
    assert result["content"] == "ERROR disk readonly"
    assert result["original_event"]["source"] == "feishu_message_history"
    assert "header" not in result["original_event"]


@pytest.mark.parametrize("change", ["chat", "id", "body", "timestamp", "sender"])
def test_invalid_or_cross_chat_records_cannot_enter_intake(change):
    record = deepcopy(message())
    if change == "chat":
        record["chat_id"] = "oc_other"
    if change == "id":
        record["message_id"] = ""
    if change == "body":
        record["body"]["content"] = "invalid"
    if change == "timestamp":
        record["create_time"] = "invalid"
    if change == "sender":
        record["sender"]["sender_type"] = None
    with pytest.raises(ValueError):
        normalize_history_message(record, chat_id="oc_group")


@pytest.mark.parametrize("change", ["deleted", "unsupported"])
def test_deleted_and_unsupported_records_are_not_stringified(change):
    record = message()
    if change == "deleted":
        record["deleted"] = True
    else:
        record["msg_type"] = "interactive"
    assert normalize_history_message(record, chat_id="oc_group") is None


def test_unknown_api_fields_do_not_leak_into_agent_evidence():
    record = message()
    record["access_token"] = "must-not-copy"
    record["sender"]["extra_secret"] = "must-not-copy"
    result = normalize_history_message(record, chat_id="oc_group")
    assert "must-not-copy" not in str(result)


def test_history_normalization_is_accepted_by_existing_intake_parser():
    from talos.modules.response_spaces.infrastructure.cli_events import parse_cli_message

    normalized = normalize_history_message(message(), chat_id="oc_group")
    parsed = parse_cli_message(normalized)
    assert parsed.message_id == "om_history_1"
    assert parsed.sender_type == "bot"
    assert normalized["original_event"]["message"]["sender"]["sender_type"] == "app"
