"""Local LiteLLM provider and model metadata registry."""

import json
from copy import deepcopy
from functools import lru_cache
from importlib.metadata import distribution
from pathlib import Path
from typing import Any, Mapping, Optional


TEXT_MODES = {"chat", "completion"}

# In display order. The first model is the new-connection recommendation.
# Retain all other text models and metadata from the installed SDK.
OFFICIAL_MODELS = {
    "zai": {
        "zai/glm-5.3-flash": "GLM-5.3 Flash",
        "zai/glm-5.3": "GLM-5.3",
    },
    "openai": {
        "openai/gpt-5.4-mini": "GPT-5.4 mini",
        "openai/gpt-5.4": "GPT-5.4",
        "openai/gpt-5.5": "GPT-5.5",
    },
    "anthropic": {
        "anthropic/claude-sonnet-5": "Claude Sonnet 5",
        "anthropic/claude-opus-5": "Claude Opus 5",
        "anthropic/claude-haiku-4-5": "Claude Haiku 4.5",
    },
    "moonshot": {
        "moonshot/kimi-k3": "Kimi K3",
        "moonshot/kimi-k3.1-pro": "Kimi K3.1 Pro",
        "moonshot/kimi-k2.6": "Kimi K2.6",
    },
    "mimo": {
        "openai/mimo-v2.6-pro": "MiMo V2.6 Pro",
        "openai/mimo-v2.6-flash": "MiMo V2.6 Flash",
        "openai/mimo-v2.5-pro": "MiMo V2.5 Pro",
    },
    "minimax": {
        "minimax/MiniMax-M3": "MiniMax M3",
        "minimax/MiniMax-M4": "MiniMax M4",
        "minimax/MiniMax-M3.1-Flash": "MiniMax M3.1 Flash",
    },
    "deepseek": {
        "deepseek/deepseek-v4-pro": "DeepSeek V4 Pro",
        "deepseek/deepseek-flash": "DeepSeek Flash",
    },
}
_OFFICIAL_ORDER = {key: rank for rank, key in enumerate(OFFICIAL_MODELS)}


def _regional_endpoints(domestic: str, international: str) -> dict:
    # Unlike default_base_url, these URLs must never be filled into old configs.
    return {
        "preset_base_url": domestic,
        "endpoint_options": [
            {"label": "中国大陆", "url": domestic},
            {"label": "国际", "url": international},
        ],
    }


_MIMO_METERED_URL = "https://api.xiaomimimo.com/v1"
_MIMO_LEGACY_URL = "https://token-plan-sgp.xiaomimimo.com/v1"

PROVIDER_OVERRIDES = {
    "custom": {
        "name": "自定义兼容接口",
        "group": "all",
        "litellm_provider": "openai",
        "connection_mode": "custom",
        "compatibility_protocol": "openai",
        "default_base_url": "",
        "recommended_model": "",
        "credential_fields": [
            {
                "id": "base_url",
                "label": "Base URL",
                "required": True,
                "secret": False,
            },
            {
                "id": "api_key",
                "label": "API Key",
                "required": True,
                "secret": True,
            },
            {
                "id": "model",
                "label": "Model",
                "required": True,
                "secret": False,
            },
        ],
        "supports_live_models": True,
        "live_models_adapter": "openai",
        "config_status": "ready",
    },
    "mimo": {
        "name": "小米 MiMo",
        "aliases": ["Xiaomi", "小米", "MiMo"],
        "group": "project",
        "litellm_provider": "openai",
        "connection_mode": "openai_compatible",
        "compatibility_protocol": "openai",
        "default_base_url": _MIMO_LEGACY_URL,
        "preset_base_url": _MIMO_METERED_URL,
        "endpoint_options": [
            {"label": "按量付费", "url": _MIMO_METERED_URL},
            {"label": "Token Plan 中国大陆", "url": "https://token-plan-cn.xiaomimimo.com/v1"},
            {"label": "Token Plan 新加坡", "url": _MIMO_LEGACY_URL},
        ],
        "credential_fields": [
            {
                "id": "api_key",
                "label": "API Key",
                "required": True,
                "secret": True,
            }
        ],
        "supports_live_models": True,
        "live_models_adapter": "openai",
        "config_status": "ready",
    },
    "openai": {
        "name": "OpenAI",
        "aliases": ["GPT", "ChatGPT"],
        "group": "recommended",
        "preset_base_url": "https://api.openai.com/v1",
        "supports_live_models": True,
        "live_models_adapter": "openai",
        "config_status": "ready",
    },
    "anthropic": {
        "name": "Anthropic",
        "aliases": ["Claude"],
        "group": "recommended",
        "compatibility_protocol": "anthropic",
        "preset_base_url": "https://api.anthropic.com",
        "supports_live_models": True,
        "live_models_adapter": "anthropic",
        "config_status": "ready",
    },
    "moonshot": {
        "name": "Kimi（月之暗面）",
        "aliases": ["Moonshot", "Kimi", "月之暗面"],
        "group": "recommended",
        **_regional_endpoints("https://api.moonshot.cn/v1", "https://api.moonshot.ai/v1"),
        "supports_live_models": True,
        "live_models_adapter": "openai",
        "config_status": "ready",
    },
    "minimax": {
        "name": "MiniMax",
        "aliases": ["海螺", "稀宇科技", "MiniMax"],
        "group": "recommended",
        **_regional_endpoints("https://api.minimax.cn/v1", "https://api.minimax.io/v1"),
        "config_status": "ready",
    },
    "deepseek": {
        "name": "DeepSeek",
        "aliases": ["深度求索", "DeepSeek"],
        "group": "recommended",
        "default_base_url": "https://api.deepseek.com",
        "supports_live_models": True,
        "live_models_adapter": "openai",
        "config_status": "ready",
    },
    "dashscope": {
        "name": "通义千问",
        "group": "recommended",
        "config_status": "ready",
    },
    "zai": {
        "name": "智谱 GLM",
        "aliases": ["智谱", "智谱清言", "Zhipu", "ZhipuAI", "Z.ai", "GLM", "BigModel"],
        "group": "recommended",
        **_regional_endpoints(
            "https://open.bigmodel.cn/api/paas/v4", "https://api.z.ai/api/paas/v4"
        ),
        "config_status": "ready",
    },
    "openrouter": {
        "name": "OpenRouter",
        "group": "recommended",
        "config_status": "ready",
    },
    "ollama": {
        "name": "Ollama",
        "group": "recommended",
        "default_base_url": "http://localhost:11434",
        "credential_fields": [],
        "supports_live_models": True,
        "live_models_adapter": "ollama",
        "config_status": "ready",
    },
    "azure": {
        "name": "Azure OpenAI",
        "credential_fields": [
            {
                "id": "api_key",
                "label": "API Key",
                "required": True,
                "secret": True,
            },
            {
                "id": "api_version",
                "label": "API Version",
                "required": True,
                "secret": False,
            },
        ],
        "allowed_provider_options": ["api_version"],
        "config_status": "advanced",
    },
    "bedrock": {
        "name": "Amazon Bedrock",
        "credential_fields": [
            {
                "id": "aws_access_key_id",
                "label": "Access Key ID",
                "required": True,
                "secret": True,
            },
            {
                "id": "aws_secret_access_key",
                "label": "Secret Access Key",
                "required": True,
                "secret": True,
            },
            {
                "id": "aws_region_name",
                "label": "Region",
                "required": True,
                "secret": False,
            },
        ],
        "allowed_provider_options": [
            "aws_access_key_id",
            "aws_secret_access_key",
            "aws_region_name",
        ],
        "config_status": "ready",
    },
}


_GENERIC_API_KEY_FIELD = {
    "id": "api_key",
    "label": "API Key",
    "required": True,
    "secret": True,
}
_GROUP_ORDER = {"recommended": 0, "project": 1, "all": 2}
_BASE_URL_PROVIDERS = {"custom", "mimo", "ollama"}


@lru_cache(maxsize=1)
def _load_litellm_model_cost() -> Mapping[str, Any]:
    """Load LiteLLM's bundled backup catalog without importing LiteLLM."""

    try:
        backup_path = distribution("litellm").locate_file(
            "litellm/model_prices_and_context_window_backup.json"
        )
        model_cost = json.loads(Path(backup_path).read_text(encoding="utf-8"))
        if isinstance(model_cost, Mapping):
            return model_cost
    except Exception:
        pass
    return {}


def canonical_model_id(provider_id: str, model_id: str) -> str:
    """Return the LiteLLM-prefixed ID unless the model already has a prefix."""

    if "/" in model_id:
        return model_id
    return f"{provider_id}/{model_id}"


def _humanize(identifier: str) -> str:
    words = identifier.replace("_", " ").replace("-", " ").split()
    return " ".join(word.capitalize() for word in words) or identifier


def _model_map(model_cost: Optional[Mapping] = None) -> Mapping:
    return _load_litellm_model_cost() if model_cost is None else model_cost


def get_model_mode(
    provider_id: str,
    model_id: str,
    model_cost: Optional[Mapping] = None,
) -> str:
    """Return LiteLLM's declared mode for a provider model when known."""

    provider_id = str(provider_id or "").strip().lower()
    model_id = str(model_id or "").strip()
    if not provider_id or not model_id:
        return ""

    target_id = canonical_model_id(provider_id, model_id)
    catalog = _model_map(model_cost)
    # An account can expose hundreds of models. Match canonical/bare keys in
    # the same precedence as _catalog_models, without a full scan per model.
    for raw_model_id in (target_id, target_id.removeprefix(f"{provider_id}/")):
        metadata = catalog.get(raw_model_id)
        if not isinstance(metadata, Mapping):
            continue
        catalog_provider = str(
            metadata.get("litellm_provider") or ""
        ).strip().lower()
        if catalog_provider != provider_id:
            continue
        if canonical_model_id(catalog_provider, raw_model_id) == target_id:
            return str(metadata.get("mode") or "").strip().lower()
    return ""


def _catalog_models(model_cost: Optional[Mapping] = None) -> dict[str, list[dict]]:
    models_by_provider: dict[str, dict[str, dict]] = {}
    for raw_model_id, metadata in _model_map(model_cost).items():
        if not isinstance(raw_model_id, str) or not isinstance(metadata, Mapping):
            continue
        mode = str(metadata.get("mode") or "").lower()
        provider_id = str(metadata.get("litellm_provider") or "").strip().lower()
        if mode not in TEXT_MODES or not provider_id:
            continue

        model_id = canonical_model_id(provider_id, raw_model_id)
        item = dict(metadata)
        item.update(
            {
                "id": model_id,
                "label": metadata.get("display_name") or raw_model_id,
                "sources": ["catalog"],
            }
        )
        provider_models = models_by_provider.setdefault(provider_id, {})
        existing = provider_models.get(model_id)
        if existing is None:
            provider_models[model_id] = item
        elif raw_model_id == model_id:
            provider_models[model_id] = {**existing, **item}
        else:
            provider_models[model_id] = {**item, **existing}
    return {
        provider_id: list(provider_models.values())
        for provider_id, provider_models in models_by_provider.items()
    }


def _models_by_provider(model_cost: Optional[Mapping] = None) -> dict[str, list[dict]]:
    models_by_provider = _catalog_models(model_cost)
    for provider_id, preferred in OFFICIAL_MODELS.items():
        models = models_by_provider.setdefault(provider_id, [])
        # Supplement the bundled catalog with official releases missing from
        # the SDK. An explicitly supplied model snapshot owns its provider lists.
        if model_cost is None or not models or provider_id == "mimo":
            available = {model["id"] for model in models}
            models.extend(
                {"id": model_id, "label": label, "sources": ["project"]}
                for model_id, label in preferred.items()
                if model_id not in available
            )
        for model in models:
            if model["id"] in preferred:
                model["label"] = preferred[model["id"]]
                model["recommended"] = True
    for provider_id, models in models_by_provider.items():
        # Keep the original project catalog order. New connections use
        # recommended_model separately from the order of the stored model list.
        preferred = {} if provider_id == "mimo" else OFFICIAL_MODELS.get(provider_id, {})
        positions = {key: rank for rank, key in enumerate(preferred)}
        models.sort(key=lambda item: (
            positions.get(item["id"], len(positions)),
            str(item.get("label", "")).casefold(),
            item["id"],
        ))
    return models_by_provider


def _provider_record(provider_id: str, models: list[dict]) -> dict:
    available = {model["id"] for model in models}
    recommendation = next(
        (key for key in OFFICIAL_MODELS.get(provider_id, {}) if key in available),
        models[0]["id"] if models else "",
    )
    provider = {
        "id": provider_id,
        "name": _humanize(provider_id),
        "aliases": [],
        "group": "all",
        "litellm_provider": provider_id,
        "connection_mode": "litellm",
        "compatibility_protocol": "",
        "default_base_url": "",
        "recommended_model": recommendation,
        "credential_fields": [deepcopy(_GENERIC_API_KEY_FIELD)],
        "supports_live_models": False,
        "live_models_adapter": None,
        "allowed_provider_options": [],
        "config_status": "advanced",
    }
    provider.update(deepcopy(PROVIDER_OVERRIDES.get(provider_id, {})))
    return provider


def list_llm_providers(model_cost: Optional[Mapping] = None) -> list[dict]:
    """List local overlays plus text providers discovered from LiteLLM metadata."""

    models_by_provider = _models_by_provider(model_cost)
    provider_ids = set(models_by_provider) | set(PROVIDER_OVERRIDES)
    providers = [
        _provider_record(provider_id, models_by_provider.get(provider_id, []))
        for provider_id in provider_ids
    ]
    providers.sort(
        key=lambda provider: (
            _OFFICIAL_ORDER.get(provider["id"], len(_OFFICIAL_ORDER)),
            _GROUP_ORDER.get(provider["group"], len(_GROUP_ORDER)),
            provider["name"].casefold(),
        )
    )
    return providers


def list_provider_models(
    provider_id: str, model_cost: Optional[Mapping] = None
) -> list[dict]:
    """List selectable text models for one registry provider."""

    return deepcopy(_models_by_provider(model_cost).get(provider_id, []))


def get_provider(
    provider_id: str, model_cost: Optional[Mapping] = None
) -> Optional[dict]:
    """Return one provider definition, or ``None`` when it is unknown."""

    for provider in list_llm_providers(model_cost):
        if provider["id"] == provider_id:
            return provider
    return None


def infer_provider(config: Mapping[str, Any]) -> str:
    """Infer a registry provider from an existing LLM configuration."""

    explicit_provider = str(config.get("provider") or "").strip().lower()
    if explicit_provider:
        return explicit_provider

    model_id = str(config.get("model") or "").strip()
    if "/" in model_id:
        provider_id = model_id.split("/", 1)[0].strip().lower()
        if provider_id:
            return provider_id

    base_url = str(config.get("base_url") or config.get("api_url") or "").strip()
    normalized_url = base_url.rstrip("/").lower()
    if normalized_url:
        for provider_id, override in PROVIDER_OVERRIDES.items():
            default_url = str(override.get("default_base_url") or "").rstrip("/").lower()
            if default_url and (
                normalized_url == default_url
                or normalized_url.startswith(f"{default_url}/")
            ):
                return provider_id
    return "custom"


def sanitize_provider_options(
    provider_id: str, options: Mapping[str, Any]
) -> dict:
    """Keep only provider-specific options declared safe by the registry."""

    allowed = set(
        PROVIDER_OVERRIDES.get(provider_id, {}).get("allowed_provider_options", [])
    )
    return {key: value for key, value in options.items() if key in allowed}


def should_pass_base_url(provider_id: str, base_url: str) -> bool:
    """Return whether a configured URL should be forwarded to LiteLLM."""

    if provider_id in _BASE_URL_PROVIDERS:
        return True
    if provider_id not in PROVIDER_OVERRIDES:
        return False

    configured_url = str(base_url or "").strip().rstrip("/")
    if not configured_url:
        return False
    if provider_id in {"moonshot", "minimax"}:
        # These previously read-only providers ignored leftover URLs. Forward
        # only a selected official site, never a stale URL from another provider.
        return any(
            endpoint["url"] == configured_url
            for endpoint in PROVIDER_OVERRIDES[provider_id]["endpoint_options"]
        )
    default_url = str(
        PROVIDER_OVERRIDES[provider_id].get("default_base_url") or ""
    ).strip().rstrip("/")
    return configured_url != default_url
