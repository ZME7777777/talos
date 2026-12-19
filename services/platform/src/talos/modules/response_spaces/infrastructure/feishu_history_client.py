"""Bounded Feishu history reads; application secrets remain ingress-only."""

import json
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class HistoryReadError(RuntimeError):
    """Safe failure without credentials, response payloads or request URLs."""


class FeishuHistoryClient:
    def __init__(self, app_id, app_secret, *, opener=urlopen, clock=time.monotonic):
        if not isinstance(app_id, str) or not app_id.startswith("cli_"):
            raise ValueError("Invalid application identity")
        if not isinstance(app_secret, str) or not app_secret:
            raise ValueError("Missing application credential")
        self._app_id, self._secret = app_id, app_secret
        self._opener, self._clock = opener, clock
        self._token, self._expires = None, 0

    def _read(self, request):
        try:
            with self._opener(request, timeout=10) as response:
                raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ValueError()
            body = json.loads(raw)
            if not isinstance(body, dict) or body.get("code") != 0:
                raise ValueError()
            return body
        except Exception:
            raise HistoryReadError("Feishu history request failed") from None

    def _access_token(self):
        if self._token is not None and self._clock() < self._expires:
            return self._token
        request = Request(
            "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
            data=json.dumps({"app_id": self._app_id, "app_secret": self._secret}).encode(),
            headers={"Content-Type": "application/json"},
        )
        result = self._read(request)
        token, expires = result.get("tenant_access_token"), result.get("expire")
        if not isinstance(token, str) or not token or type(expires) is not int or expires <= 60:
            raise HistoryReadError("Invalid Feishu token response")
        self._token, self._expires = token, self._clock() + expires - 60
        return token

    def page(self, chat_id, window):
        start, end, page_token = window
        if (
            not isinstance(chat_id, str)
            or not chat_id.startswith("oc_")
            or len(chat_id) > 200
            or type(start) is not int
            or type(end) is not int
            or start < 0
            or end < start
            or (
                page_token is not None
                and (not isinstance(page_token, str) or not page_token or len(page_token) > 4096)
            )
        ):
            raise ValueError("Invalid history page scope")
        parameters = {
            "container_id_type": "chat",
            "container_id": chat_id,
            "start_time": str(start),
            "end_time": str(end),
            "sort_type": "ByCreateTimeAsc",
            "page_size": "50",
        }
        if page_token is not None:
            parameters["page_token"] = page_token
        try:
            result = self._read(
                Request(
                    "https://open.feishu.cn/open-apis/im/v1/messages?" + urlencode(parameters),
                    headers={"Authorization": "Bearer " + self._access_token()},
                )
            )
        except HistoryReadError:
            # A cached token may have been revoked before its advertised expiry.
            # Retry only on the next bounded collection cycle; the caller keeps
            # the fixed page/checkpoint unchanged when this request fails.
            self._token, self._expires = None, 0
            raise
        data = result.get("data")
        if not isinstance(data, dict):
            raise HistoryReadError("Invalid Feishu history response")
        items, more, token = data.get("items", []), data.get("has_more"), data.get("page_token")
        if (
            not isinstance(items, list)
            or len(items) > 50
            or any(not isinstance(item, dict) for item in items)
            or type(more) is not bool
            or (more and (not isinstance(token, str) or not token or len(token) > 4096))
        ):
            raise HistoryReadError("Invalid Feishu history page")
        return items, more, token if more else None
