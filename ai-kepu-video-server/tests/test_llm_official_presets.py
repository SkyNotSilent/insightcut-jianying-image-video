"""Official text presets must select runnable model IDs without migrating accounts."""

from types import SimpleNamespace

import pytest

from src.config import Config
from src.text.generator import ArticleGenerator
from src.text.provider_catalog import (
    get_provider,
    infer_provider,
    list_llm_providers,
    list_provider_models,
    should_pass_base_url,
)
from src.text.provider_models import ProviderModelSyncError, refresh_provider_models


PRESETS = {
    "zai": (
        "智谱 GLM",
        "zhipu",
        "zai/glm-5.3-flash",
        "https://open.bigmodel.cn/api/paas/v4",
    ),
    "openai": ("OpenAI", "gpt", "openai/gpt-5.4-mini", "https://api.openai.com/v1"),
    "anthropic": (
        "Anthropic",
        "claude",
        "anthropic/claude-sonnet-5",
        "https://api.anthropic.com",
    ),
    "moonshot": (
        "Kimi（月之暗面）",
        "moonshot",
        "moonshot/kimi-k3",
        "https://api.moonshot.cn/v1",
    ),
    "mimo": (
        "小米 MiMo",
        "xiaomi",
        "openai/mimo-v2.6-pro",
        "https://api.xiaomimimo.com/v1",
    ),
    "minimax": ("MiniMax", "海螺", "minimax/MiniMax-M3", "https://api.minimax.cn/v1"),
    "deepseek": (
        "DeepSeek",
        "深度求索",
        "deepseek/deepseek-v4-pro",
        "https://api.deepseek.com",
    ),
}


def test_official_providers_are_first_without_losing_unlisted_providers():
    providers = list_llm_providers(
        {"third-party-model": {"litellm_provider": "third-party", "mode": "chat"}}
    )
    ids = [p["id"] for p in providers]
    assert ids[: len(PRESETS)] == list(PRESETS)
    assert "third-party" in ids and "custom" in ids
    assert len(set(ids)) == len(ids)


@pytest.mark.parametrize("provider_id", PRESETS)
def test_preset_saves_and_builds_canonical_completion(
    provider_id, tmp_path, monkeypatch
):
    monkeypatch.setattr(Config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(Config, "LEGACY_CONFIG_FILE", tmp_path / "legacy.json")
    name, alias, expected_model, url = PRESETS[provider_id]
    provider = get_provider(provider_id)
    assert provider["name"] == name
    assert alias in [item.casefold() for item in provider["aliases"]]
    assert provider["config_status"] == "ready"
    assert provider["recommended_model"] == expected_model
    assert expected_model in {
        model["id"] for model in list_provider_models(provider_id)
    }
    assert (provider.get("preset_base_url") or provider["default_base_url"]) == url

    Config.save_model_config(
        {
            "llm": {
                "provider": provider_id,
                "base_url": url,
                "model": expected_model,
                "api_key": "fixture-key",
            }
        }
    )
    generator = ArticleGenerator(generation_config={"retry_count": 0})
    kwargs = generator._build_completion_kwargs([], 128)
    assert kwargs["model"] == expected_model
    assert kwargs["api_key"] == "fixture-key"
    if provider_id == "deepseek":
        assert "api_base" not in kwargs  # Existing SDK default.
    else:
        assert kwargs["api_base"] == url


@pytest.mark.parametrize(
    "provider_id,international",
    [
        ("moonshot", "https://api.moonshot.ai/v1"),
        ("minimax", "https://api.minimax.io/v1"),
        ("zai", "https://api.z.ai/api/paas/v4"),
    ],
)
def test_new_regional_presets_do_not_migrate_existing_accounts(
    provider_id, international
):
    domestic = PRESETS[provider_id][-1]
    provider = get_provider(provider_id)
    assert provider["default_base_url"] == ""
    assert provider["endpoint_options"] == [
        {"label": "中国大陆", "url": domestic},
        {"label": "国际", "url": international},
    ]
    for url in ("", international, domestic):
        config = {
            "llm": {
                "provider": provider_id,
                "base_url": url,
                "model": "old-model",
                "api_key": "fixture",
            }
        }
        Config._normalize_llm_config(config)
        assert config["llm"]["base_url"] == url
        assert config["llm"]["model"] == f"{provider_id}/old-model"
        assert config["llm"]["api_key"] == "fixture"
        assert should_pass_base_url(provider_id, url) is bool(url)
    assert infer_provider({"base_url": domestic, "model": "custom-model"}) == "custom"


@pytest.mark.parametrize("provider_id", ["minimax", "moonshot"])
def test_newly_configurable_providers_do_not_forward_keys_to_legacy_leftover_urls(
    provider_id,
):
    assert not should_pass_base_url(provider_id, "https://legacy.invalid/v1")


def test_mimo_offers_metered_and_plan_sites_without_rewriting_old_accounts():
    provider = get_provider("mimo")
    assert [site["url"] for site in provider["endpoint_options"]] == [
        "https://api.xiaomimimo.com/v1",
        "https://token-plan-cn.xiaomimimo.com/v1",
        "https://token-plan-sgp.xiaomimimo.com/v1",
    ]
    assert {m["id"] for m in list_provider_models("mimo")} >= {
        "openai/mimo-v2.6-flash",
        "openai/mimo-v2.6-pro",
        "openai/mimo-v2.5-pro",
    }
    config = {
        "llm": {"provider": "mimo", "base_url": "", "model": "openai/mimo-v2.5-pro"}
    }
    Config._normalize_llm_config(config)
    assert config["llm"]["base_url"] == "https://token-plan-sgp.xiaomimimo.com/v1"
    assert config["llm"]["model"] == "openai/mimo-v2.5-pro"


def test_sync_does_not_use_a_legacy_url_ignored_by_the_completion_adapter():
    with pytest.raises(ProviderModelSyncError) as error:
        refresh_provider_models(
            "moonshot",
            {"api_key": "fixture", "base_url": "https://legacy.invalid/v1"},
            request_get=lambda *args, **kwargs: pytest.fail("must not send a key"),
        )
    assert error.value.status_code == 400


@pytest.mark.parametrize("provider_id", PRESETS)
def test_featured_choices_are_separate_from_long_sdk_catalogs(provider_id):
    models = list_provider_models(provider_id)
    featured = [item for item in models if item.get("recommended")]
    assert 2 <= len(featured) <= 3
    assert PRESETS[provider_id][2] in {item["id"] for item in featured}
    assert all("/" not in item["label"] for item in featured)


def test_recommended_models_are_human_readable_even_if_litellm_backup_is_missing():
    for provider_id, (_, _, recommended, _) in PRESETS.items():
        preset = get_provider(provider_id, {})
        assert preset["recommended_model"] == recommended
        models = {item["id"]: item for item in list_provider_models(provider_id, {})}
        assert models[recommended]["label"] and "/" not in models[recommended]["label"]


@pytest.mark.parametrize(
    "provider_id,model_id",
    [
        ("moonshot", "moonshot/kimi-k3.1-pro"),
        ("minimax", "minimax/MiniMax-M4"),
        ("minimax", "minimax/MiniMax-M3.1-Flash"),
        ("deepseek", "deepseek/deepseek-flash"),
    ],
)
def test_official_alternatives_merge_with_sdk_catalog(provider_id, model_id):
    models = list_provider_models(provider_id)
    ids = [item["id"] for item in models]
    assert ids.count(model_id) == 1
    assert ids.index(model_id) in (1, 2)
    assert ids[0] == PRESETS[provider_id][2]


@pytest.mark.parametrize(
    "provider_id,models_url",
    [
        ("openai", "https://api.openai.com/v1/models"),
        ("anthropic", "https://api.anthropic.com/v1/models"),
        ("moonshot", "https://api.moonshot.cn/v1/models"),
        ("deepseek", "https://api.deepseek.com/models"),
    ],
)
def test_account_discovery_stays_on_selected_site(provider_id, models_url):
    calls = []
    model = PRESETS[provider_id][2]
    response = SimpleNamespace(
        status_code=200,
        json=lambda: {"data": [{"id": model.split("/", 1)[1]}, {"id": "gpt-image-1"}]},
    )
    result = refresh_provider_models(
        provider_id,
        {"api_key": "fixture", "base_url": PRESETS[provider_id][-1]},
        request_get=lambda url, **kwargs: calls.append((url, kwargs)) or response,
    )
    assert len(calls) == 1
    url, kwargs = calls[0]
    assert url == models_url
    assert kwargs["allow_redirects"] is False
    if provider_id == "anthropic":
        assert kwargs["headers"]["x-api-key"] == "fixture"
        assert kwargs["headers"]["anthropic-version"] == "2023-06-01"
    else:
        assert kwargs["headers"]["Authorization"] == "Bearer fixture"
    assert [m["id"] for m in result["models"] if "account" in m["sources"]] == [model]


@pytest.mark.parametrize("provider_id", ["openai", "anthropic", "moonshot", "mimo"])
def test_sync_does_not_guess_an_existing_accounts_site(provider_id):
    with pytest.raises(ProviderModelSyncError) as error:
        refresh_provider_models(
            provider_id,
            {"api_key": "fixture", "base_url": ""},
            request_get=lambda *args, **kwargs: pytest.fail("must not send a key"),
        )
    assert error.value.status_code == 400
    assert "Base URL" in error.value.public_message


def test_cleared_mimo_site_does_not_fall_back_to_a_stale_api_url():
    with pytest.raises(ProviderModelSyncError) as error:
        refresh_provider_models(
            "mimo",
            {
                "api_key": "fixture",
                "base_url": "",
                "api_url": "https://legacy.invalid/v1",
            },
            request_get=lambda *args, **kwargs: pytest.fail("must not send a key"),
        )
    assert error.value.status_code == 400


def test_sync_rejects_redirect_even_with_valid_model_payload():
    calls = []
    response = SimpleNamespace(
        status_code=302, json=lambda: {"data": [{"id": "model"}]}
    )
    with pytest.raises(ProviderModelSyncError) as error:
        refresh_provider_models(
            "custom",
            {
                "base_url": "https://fixture.invalid",
                "protocol": "anthropic",
                "api_key": "fixture",
            },
            request_get=lambda url, **kwargs: calls.append(kwargs) or response,
        )
    assert error.value.status_code == 502
    assert len(calls) == 1 and calls[0]["allow_redirects"] is False


@pytest.mark.parametrize(
    "suffix",
    ["", "/", "/v1", "/v1/", "/v1/messages", "/v1/models"],
)
def test_anthropic_discovery_uses_v1_under_a_gateway_prefix(suffix):
    calls = []
    response = SimpleNamespace(
        status_code=200, json=lambda: {"data": [{"id": "claude-example"}]}
    )
    refresh_provider_models(
        "custom",
        {
            "protocol": "anthropic",
            "base_url": f"https://fixture.invalid/anthropic{suffix}",
            "api_key": "fixture",
        },
        request_get=lambda url, **kwargs: calls.append(url) or response,
    )
    assert calls == ["https://fixture.invalid/anthropic/v1/models"]


@pytest.mark.parametrize(
    "protocol,raw_id",
    [("openai", "anthropic/claude-example"), ("anthropic", "openai/gpt-example")],
)
def test_gateway_namespaces_cannot_select_a_different_litellm_adapter(protocol, raw_id):
    response = SimpleNamespace(
        status_code=200,
        json=lambda: {"data": [
            {"id": raw_id}, {"id": "local-model"}, {"id": f"{protocol}/local-model"},
        ]},
    )
    result = refresh_provider_models(
        "custom",
        {
            "protocol": protocol,
            "base_url": "https://fixture.invalid",
            "api_key": "fixture",
        },
        request_get=lambda *args, **kwargs: response,
    )
    assert {item["id"] for item in result["models"]} == {
        f"{protocol}/{raw_id}",
        f"{protocol}/local-model",
        f"{protocol}/{protocol}/local-model",
    }


def test_discovery_drops_credential_echoes_and_non_text_models():
    marker = "fixture-secret-echo"
    response = SimpleNamespace(
        status_code=200,
        json=lambda: {
            "data": [
                {"id": f"Bearer {marker}"},
                {"id": "private-model", "display_name": f"key={marker}"},
                {"id": {"authorization": marker}},
                {"id": "gpt-4o-realtime"},
                {"id": "seedream-latest"},
                {"id": "sora-current"},
                {"id": "whisper-current"},
            ]
        },
    )
    result = refresh_provider_models(
        "custom",
        {"base_url": "https://fixture.invalid", "api_key": marker},
        request_get=lambda *args, **kwargs: response,
    )
    assert marker not in str(result)
    assert result["models"] == [
        {
            "id": "openai/private-model",
            "label": "private-model",
            "sources": ["account"],
        },
    ]


def test_mixed_gateway_filters_by_output_modality_not_input():
    response = SimpleNamespace(status_code=200, json=lambda: {"data": [
        {"id": "acme/draw-v2", "output_modalities": ["image"]},
        {"id": "third-model", "architecture": {"output_modalities": ["image"]}},
        {"id": "model-v1", "mode": "video_generation"},
        {"id": "video", "outputModalities": ["VIDEO"]},
        {"id": "voice", "modalities": {"output_modalities": ["audio"]}},
        {"id": "draw-v3", "architecture": {"modality": "text->image"}},
        {"id": "draw-v4", "domain": "ImageGeneration"},
        {"id": "draw-v5", "capabilities": ["IG"]},
        {"id": "retired-text", "status": "Retired", "output_modalities": ["text"]},
        {"id": "disabled-text", "enabled": False},
        {"id": "veo-3.1"}, {"id": "doubao-seedance-2-1"}, {"id": "nano-banana-pro"},
        {"id": "captioner", "input_modalities": ["image"], "output_modalities": ["text"]},
        {"id": "mixed", "architecture": {"output_modalities": ["text", "image"]}},
    ]})
    result = refresh_provider_models(
        "custom",
        {"base_url": "https://fixture.invalid", "api_key": "fixture"},
        request_get=lambda *args, **kwargs: response,
    )
    assert {model["id"] for model in result["models"]} == {"openai/captioner", "openai/mixed"}
