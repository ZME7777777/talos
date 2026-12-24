from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from talos.modules.model_providers.application import service
from talos.modules.model_providers.infrastructure.codex_oauth import (
    OAuthTokens,
    discover_codex_model_profiles,
)
from talos.modules.model_providers.presentation import router
from talos.runtime.openhands import OpenHandsRuntime
from talos.runtime.request import runtime_provider
from talos.shared.errors import DomainError
from talos.shared.models import AgentConversationBinding, ProviderModel
from talos.shared.settings import settings_context


def test_codex_account_refresh_save_and_runtime(client, db_session_factory, settings, monkeypatch):
    provider = client.post(
        "/api/v1/model-providers", json={"name": "Codex", "auth_type": "CODEX_OAUTH"}
    ).json()
    provider_id = provider["id"]
    path = f"/api/v1/model-providers/{provider_id}"
    with settings_context(settings), db_session_factory() as db:
        service.save_oauth_tokens(
            db,
            provider_id,
            OAuthTokens("access", "refresh", datetime.now(UTC) + timedelta(hours=1), "acct", None),
        )

    catalog = [
        {"slug": "gpt-5.6-luna", "visibility": "list", "priority": 5, "context_window": 272000},
        {"slug": "gpt-6.1-sol", "visibility": "list", "priority": 2},
        {
            "slug": "gpt-6.3-astra",
            "visibility": "list",
            "priority": 1,
            "supported_reasoning_levels": [{"effort": "medium"}, "ultra", "medium"],
            "default_reasoning_level": "medium",
            "context_window": 272000,
            "max_context_window": 872000,
        },
        {"slug": "gpt-5.6-sol", "visibility": "hide"},
    ]

    def upstream(request):
        assert request.headers["ChatGPT-Account-ID"] == "acct"
        assert request.url.params["client_version"] == settings.codex_client_version
        return httpx.Response(200, json={"models": catalog})

    async def discover(_http, *args):
        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as http:
            return await discover_codex_model_profiles(http, *args)

    monkeypatch.setattr(router, "discover_codex_model_profiles", discover)

    def refresh():
        result = client.post(f"{path}/discover-models")
        assert result.status_code == 200, result.text
        return result.json()["provider"]

    def save(current, models):
        response = client.put(
            path,
            json={
                "name": "Codex",
                "auth_type": "CODEX_OAUTH",
                "row_version": current["row_version"],
                "models": models,
            },
        )
        assert response.status_code == 200, response.text
        return response.json()

    current = refresh()
    first = {model["model_name"]: model for model in current["models"]}
    assert set(first) == {"gpt-6.3-astra", "gpt-6.1-sol", "gpt-5.6-luna"}
    assert first["gpt-6.3-astra"]["is_default"]
    assert first["gpt-5.6-luna"]["context_window"] == 922000
    current = save(
        current,
        [
            {"model_name": "gpt-5.6-luna", "is_default": True},
            {"model_name": "gpt-6.1-sol", "enabled": False},
            {"model_name": "gpt-6.3-astra"},
        ],
    )
    assert client.post(f"{path}/test").json()["model_count"] == 3
    saved = {m["model_name"]: m for m in client.get(path).json()["models"]}
    assert saved["gpt-5.6-luna"]["is_default"]
    assert not saved["gpt-6.1-sol"]["enabled"]
    assert saved["gpt-6.3-astra"]["supported_reasoning_efforts"] == ["medium", "ultra"]

    binding_id = str(uuid4())
    with db_session_factory() as db:
        db.add(
            AgentConversationBinding(
                id=binding_id,
                runtime_session_id=str(uuid4()),
                host_kind="FLOW_NODE",
                host_id=str(uuid4()),
                conversation_scope_id=str(uuid4()),
                model_provider_id=provider_id,
                model_name="gpt-5.6-luna",
                openhands_conversation_id=str(uuid4()),
                create_idempotency_key=f"historical:{binding_id}",
            )
        )
        db.commit()
    catalog[0]["visibility"] = "hide"
    current = refresh()
    assert {m["model_name"] for m in current["models"]} == {"gpt-6.1-sol", "gpt-6.3-astra"}
    saved = save(
        current,
        [
            {"model_name": "gpt-6.3-astra", "is_default": True},
            {"model_name": "gpt-6.1-sol", "enabled": False},
        ],
    )
    assert saved["session_reconfigured"] == 0
    assert next(m for m in saved["models"] if m["is_default"])["context_window"] == 272000
    node = {"asset": {"executor": {"model_provider_id": provider_id}}}
    with settings_context(settings), db_session_factory() as db:
        assert db.get(AgentConversationBinding, binding_id).model_name == "gpt-5.6-luna"
        retired = db.scalar(
            select(ProviderModel).filter_by(provider_id=provider_id, model_name="gpt-5.6-luna")
        )
        assert retired.codex_retired and not retired.enabled and not retired.is_default
        with pytest.raises(DomainError) as exc:
            runtime_provider(db, node, "gpt-5.6-luna")
        assert exc.value.code == "MODEL_UNAVAILABLE"
        selected = runtime_provider(db, node)
        assert selected.reasoning_effort == "medium"
        explicit = runtime_provider(db, node, "gpt-6.3-astra", "ultra")
        llm = OpenHandsRuntime(settings)._llm_payload(explicit)
        assert llm["model"] == llm["model_canonical_name"] == "openai/gpt-6.3-astra"
        assert llm["api_mode"] == "responses" and llm["stream"]
        assert llm["litellm_extra_body"]["reasoning"] == {"effort": "ultra"}
        assert llm["max_input_tokens"] == 272000

    catalog.clear()
    assert client.post(f"{path}/discover-models").status_code == 503
    assert client.get(path).json()["models"] == saved["models"]


@pytest.mark.asyncio
async def test_codex_catalog_version_override_and_unknown_window():
    def upstream(request):
        assert request.url.params["client_version"] == "0.180.0"
        assert request.headers["User-Agent"] == "codex_cli_rs/0.180.0 (Talos)"
        return httpx.Response(
            200,
            json={
                "models": [
                    {"slug": "gpt-6.2-sol", "visibility": "list", "context_window": True},
                    {"slug": "gpt-6.2-astra", "visibility": "list", "context_window": -1},
                    {"slug": "gpt-6.1-terra", "visibility": "list", "max_context_window": 872000},
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as http:
        profiles = await discover_codex_model_profiles(http, "access", None, "0.180.0")
    assert len(profiles) == 3
    assert all(profile.context_window is None for profile in profiles)
