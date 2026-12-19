import io
import json
from urllib.parse import parse_qs, urlparse

import pytest

from talos.modules.response_spaces.infrastructure.feishu_history_client import (
    FeishuHistoryClient,
    HistoryReadError,
)


def test_history_scope_pagination_and_cached_token():
    requests = []
    responses = iter(
        [
            {"code": 0, "tenant_access_token": "private-token", "expire": 7200},
            {
                "code": 0,
                "data": {"items": [{"message_id": "one"}], "has_more": True, "page_token": "next"},
            },
            {"code": 0, "data": {"items": [], "has_more": False}},
        ]
    )

    def open_request(request, timeout):
        assert timeout == 10
        requests.append(request)
        return io.BytesIO(json.dumps(next(responses)).encode())

    client = FeishuHistoryClient("cli_test", "secret", opener=open_request)
    assert client.page("oc_group", (100, 200, None))[1:] == (True, "next")
    assert client.page("oc_group", (100, 200, "next")) == ([], False, None)
    assert len(requests) == 3
    query = parse_qs(urlparse(requests[-1].full_url).query)
    assert query["container_id"] == ["oc_group"]
    assert query["start_time"] == ["100"] and query["end_time"] == ["200"]
    assert query["page_token"] == ["next"]
    assert "private-token" not in requests[-1].full_url


def test_transport_failures_do_not_disclose_credentials():
    def fail(*args, **kwargs):
        raise RuntimeError("secret private-token")

    client = FeishuHistoryClient("cli_test", "secret", opener=fail)
    with pytest.raises(HistoryReadError) as error:
        client.page("oc_group", (100, 200, None))
    assert "secret" not in str(error.value)
    assert error.value.__suppress_context__


@pytest.mark.parametrize("window", [(-1, 2, None), (3, 2, None), (1, 2, ""), (True, 2, None)])
def test_invalid_page_scope_never_requests_network(window):
    def fail(*args, **kwargs):
        pytest.fail("network called")

    with pytest.raises(ValueError):
        FeishuHistoryClient("cli_test", "secret", opener=fail).page("oc_group", window)
