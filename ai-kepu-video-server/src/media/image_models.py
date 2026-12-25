"""Read-only image model discovery for the configured generation endpoint."""

import json
import re
import time
from urllib.parse import urlsplit

import requests

from src.api.error_model import sanitize_text
from src.config import Config
from src.image_connections import (
    IMAGE_PROVIDERS,
    ImageConfigError,
    image_catalog_credentials,
)
from src.media.image_protocols import is_openrouter_images

_MAX_BYTES = 2 * 1024 * 1024
_MAX_PAGES = 5
_MAX_ENTRIES = 5000
_MAX_MODELS = 500
_MAX_UNKNOWN = 50
_QWEN_IMAGES = next(item["models"] for item in IMAGE_PROVIDERS if item["id"] == "qwen")
_UNSUPPORTED = (404, "此渠道没有可用的模型目录，请选择预设或手动填写模型 ID")
_INVALID = (502, "未收到有效的模型目录，请检查 API 地址或手动填写模型 ID")
_STATUS_ERRORS = {
    401: (401, "模型目录认证失败，请检查 API Key"),
    403: (403, "此账号无权查看模型目录，仍可手动填写模型 ID"),
    404: _UNSUPPORTED,
    405: _UNSUPPORTED,
    429: (429, "模型目录请求过于频繁，请稍后重试"),
}


class _CatalogError(Exception):
    """Only contains a fixed, user-facing status and message."""


def _catalog(provider, endpoint):
    # Derive only a sibling on the configured host. Never follow a supplied next URL.
    parsed = urlsplit(endpoint)
    path = parsed.path.rstrip("/")
    if provider == "gemini":
        return "gemini", endpoint.rstrip("/").removesuffix("/{model}:generateContent")
    host = parsed.hostname
    if provider in {"openai", "custom"} and is_openrouter_images(endpoint):
        # The general catalog omits the minimum number of reference images.
        return "images", parsed._replace(path="/api/v1/images/models").geturl()
    if not path.endswith("/images/generations"):
        raise _CatalogError(_UNSUPPORTED)
    if (provider == "qwen" and path == "/compatible-mode/v1/images/generations"
            and (host.endswith(".maas.aliyuncs.com") or host in {
                "dashscope.aliyuncs.com", "dashscope-intl.aliyuncs.com", "dashscope-us.aliyuncs.com",
            })):
        return "bailian", parsed._replace(path="/api/v1/models").geturl()
    adapter = "images"
    if provider == "seedream" and host == "ark.cn-beijing.volces.com":
        adapter = "ark"
    return adapter, endpoint.rstrip("/").removesuffix("/images/generations") + "/models"


# Model listings often describe image *input* for vision models. Only image output
# or a generation capability is positive evidence. Bare IDs require a family match.
_IMAGE_FAMILY = re.compile(
    r"(?:^|[-_./:])(?:"
    r"(?:agnes|chatgpt|gpt|qwen|hunyuan|z)[-_]?image|gemini[-_.\w]*[-_]image|"
    r"nano[-_]?banana|dall[-_]?e|seedream|flux|imagen|cogview|ideogram|"
    r"sdxl|stable[-_]?diffusion|t2i|text[-_]?to[-_]?image|image[-_]?gen(?:eration)?|"
    r"grok[-_]imagine[-_]image|image[-_]v?\d+"
    r")(?:$|[-_./:]|\d)", re.I,
)
_OTHER_MEDIA = re.compile(
    r"(?:^|[-_./:])(?:video|seedance|veo|sora|audio|speech|tts|asr|voice|music|whisper|"
    r"caption(?:ing)?|transcription|embedd?ings?|embed|rerank(?:er)?|moderation|"
    r"understanding|vision|vl|vlm|ocr|i2v|t2v|edits?|recognition|translate|"
    r"image(?:[-_]to[-_]|2)(?:text|video))(?:$|[-_./:]|\d)", re.I,
)
_TEXT_FAMILY = re.compile(
    r"(?:^|[-_./:])(?:gpt|claude|llama|gemini|deepseek|kimi|glm|qwen|mistral|"
    r"mimo|minimax|chat|text|llm|o[134]|doubao|grok|command|code)(?:$|[-_./:]|\d)", re.I,
)
_IMAGE_MODES = {"imagegeneration", "texttoimage", "t2i", "ig", "imagegen", "generateimage", "generateimages"}
_OTHER_MODES = {
    "llm", "vlm", "chat", "completion", "text", "textgeneration", "vision", "visualquestionanswering",
    "videogeneration", "video", "audio", "speech", "embedding", "embeddings", "rerank", "moderation",
    "asr", "tts", "vu", "tg", "vg", "me", "tr", "imagetotext", "imagetovideo", "imageediting",
}


def _tags(value):
    values = value if isinstance(value, list) else [value]
    values = [tag.get("type") if isinstance(tag, dict) else tag for tag in values]
    return {re.sub(r"[-_\s]", "", tag.lower()) for tag in values if isinstance(tag, str)}


def _requires_references(parameters, key):
    rule = parameters.get(key) if isinstance(parameters, dict) else None
    minimum = rule.get("min") if isinstance(rule, dict) else None
    return isinstance(minimum, (int, float)) and minimum > 0


def _svg_only(metadata):
    # The asset pipeline accepts raster images only. Treat absent format
    # information and mixed raster/vector options as potentially compatible.
    params = metadata.get("supported_parameters")
    output = params.get("output_format") if isinstance(params, dict) else None
    values = _tags(output.get("values")) if isinstance(output, dict) else set()
    return bool(values) and values <= {"svg", "image/svg+xml", "image/svg"}


def _accepts_prompt(item):
    # Storyboards send a prompt alone. Image editors can also declare both
    # text input and image output while still requiring a source image.
    if _requires_references(item.get("supported_parameters"), "input_references"):
        return False
    for metadata in (item, item.get("architecture")):
        if not isinstance(metadata, dict):
            continue
        inputs = metadata.get("input_modalities") or metadata.get("inputModalities")
        modes = _tags(inputs)
        if "image" in modes and "text" not in modes:
            return False
        if isinstance(inputs, list) and any(
            isinstance(entry, dict) and _requires_references(entry.get("supported_inputs"), "references")
            for entry in inputs
        ):
            return False
    return True


def _classification(item, identifier, adapter):
    if item.get("enabled") is False or _tags(item.get("status")) & {
        "disabled", "retired", "offline", "unavailable", "deleted", "stopped",
    }:
        return None
    if adapter == "bailian" and identifier not in _QWEN_IMAGES:
        return None  # Other IG models require the separate DashScope protocol.
    if adapter == "ark" and not identifier.lower().startswith("doubao-seedream-"):
        return None
    if adapter == "gemini":
        methods = _tags(item.get("supportedGenerationMethods") or item.get("supported_generation_methods"))
        if (methods and "generatecontent" not in methods) or identifier.lower().startswith("imagen"):
            return None

    if not _accepts_prompt(item) or _svg_only(item):
        return None
    outputs = item.get("output_modalities") or item.get("outputModalities")
    if isinstance(outputs, list):
        images = [entry for entry in outputs if "image" in _tags(entry)]
        if images and all(isinstance(entry, dict) and _svg_only(entry) for entry in images):
            return None
    capabilities = item.get("capabilities")
    endpoints = item.get("endpoints")
    has_generation_endpoint = False
    if adapter != "gemini" and isinstance(endpoints, list) and any(
        isinstance(path, str) and path.startswith("/") for path in endpoints
    ):
        has_generation_endpoint = any(isinstance(path, str) and path.rstrip("/").endswith(
            ("/images/generations", "/api/v1/images")
        ) for path in endpoints)
        if not has_generation_endpoint:
            return None
    if isinstance(capabilities, dict) and any(
        enabled is False and _tags(name) & _IMAGE_MODES for name, enabled in capabilities.items()
    ):
        return None
    for metadata in (item, item.get("architecture"), item.get("modalities"), item.get("inference_metadata"), capabilities):
        if isinstance(metadata, dict):
            output = _tags(metadata.get("output_modalities") or metadata.get("outputModalities")
                           or metadata.get("response_modality"))
            modality = metadata.get("modality")
            if not output and isinstance(modality, str) and "->" in modality:
                output = _tags(modality.split("->", 1)[1].split("+"))
            if output:
                return "models" if "image" in output else None

    modes = set()
    for field in ("mode", "model_type", "type", "domain", "task_type", "task"):
        modes.update(_tags(item.get(field)))
    image_type = "image" in modes
    if isinstance(capabilities, dict):
        capabilities = [name for name, enabled in capabilities.items() if enabled is True]
    modes.update(_tags(capabilities))
    if has_generation_endpoint or modes & _IMAGE_MODES:
        return "models"
    if modes & _OTHER_MODES or _OTHER_MEDIA.search(identifier):
        return None
    if image_type or _IMAGE_FAMILY.search(identifier):
        return "models"
    if not _TEXT_FAMILY.search(identifier):
        return "unverified_models"
    return None


def _safe_field(value, key):
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if (not value or len(value) > 200 or not value.isprintable() or "://" in value
            or key.casefold() in value.casefold() or sanitize_text(value) != value):
        return ""
    return value


def _entry(raw, adapter, key):
    item = {"id": raw} if isinstance(raw, str) else raw
    if not isinstance(item, dict):
        return None
    identifier = _safe_field(item.get("id") or item.get("model") or item.get("name"), key)
    if adapter == "gemini":
        identifier = identifier.removeprefix("models/")
    if not re.fullmatch(r"[\w][\w+./:@~-]*", identifier) or ".." in identifier:
        return None
    group = _classification(item, identifier, adapter)
    if not group:
        return None
    label = _safe_field(item.get("display_name") or item.get("displayName") or item.get("label")
                        or item.get("name"), key)
    return group, {"id": identifier, "label": label.removeprefix("models/") or identifier}


def _read_page(url, headers, params, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise requests.Timeout()
    with requests.get(url, headers=headers, params=params, allow_redirects=False, stream=True,
                      timeout=(min(4, remaining / 2), min(8, remaining / 2))) as response:
        if response.status_code != 200:
            raise _CatalogError(_STATUS_ERRORS.get(response.status_code, _INVALID))
        data = bytearray()
        for chunk in response.iter_content(65536):
            if time.monotonic() >= deadline:
                raise requests.Timeout()
            if len(data) + len(chunk) > _MAX_BYTES:
                raise _CatalogError(_INVALID)
            data.extend(chunk)
        return json.loads(data)


def _list_models(provider, endpoint, key):
    adapter, url = _catalog(provider, endpoint)
    headers = {"Accept": "application/json"}
    if adapter == "gemini":
        headers["x-goog-api-key"] = key
    else:
        headers["Authorization"] = f"Bearer {key}"
    params = {}
    if adapter == "gemini":
        params = {"pageSize": 100}
    groups = {"models": {}, "unverified_models": {}}
    tokens = set()
    seen = 0
    deadline = time.monotonic() + 18
    truncated = False
    for page in range(1, _MAX_PAGES + 1):
        if adapter == "bailian":
            params = {"capabilities": "IG", "page_no": page, "page_size": 50}
        payload = _read_page(url, headers, params, deadline)
        if isinstance(payload, list):
            payload = {"data": payload}
        if not isinstance(payload, dict) or payload.get("error") or payload.get("success") is False:
            raise _CatalogError(_INVALID)
        source = payload.get("output") if adapter == "bailian" else payload
        items = source.get("data", source.get("models")) if isinstance(source, dict) else None
        if not isinstance(items, list):
            raise _CatalogError(_INVALID)
        if len(items) > _MAX_ENTRIES - seen:
            items = items[:_MAX_ENTRIES - seen]
            truncated = True
        seen += len(items)
        for raw in items:
            entry = _entry(raw, adapter, key)
            if not entry:
                continue
            group, model = entry
            identifier = model["id"]
            if group == "models":
                groups["unverified_models"].pop(identifier, None)
            elif identifier in groups["models"]:
                continue
            if identifier not in groups[group] and len(groups[group]) >= (
                _MAX_MODELS if group == "models" else _MAX_UNKNOWN
            ):
                truncated = True
                continue
            groups[group].setdefault(identifier, model)

        if seen == _MAX_ENTRIES and truncated:
            break
        if adapter == "bailian" and seen < source.get("total", seen):
            if not items:
                truncated = True
                break
            continue
        token = payload.get("nextPageToken") if adapter == "gemini" else None
        if not token:
            truncated |= bool(payload.get("has_more"))
            break
        if not isinstance(token, str) or len(token) > 2048 or token in tokens or key in token:
            truncated = True
            break
        tokens.add(token)
        params = {"pageSize": 100, "pageToken": token}
    else:
        truncated = True
    return {"models": list(groups["models"].values()),
            "unverified_models": list(groups["unverified_models"].values()), "truncated": truncated}


def discover_image_models(draft):
    """Return only safe values to the async handler, never request exceptions or frame locals."""
    try:
        saved_image = None
        if not draft.get("api_key") and draft.get("revision"):
            saved = Config.load_model_config()
            if draft["revision"] != saved["revision"]:
                return None, (409, "生图配置已更改，请重新加载设置")
            saved_image = saved["image"]
        return _list_models(*image_catalog_credentials(draft, saved_image)), None
    except ImageConfigError as error:
        return None, (400, str(error))
    except _CatalogError as error:
        return None, error.args[0]
    except requests.RequestException:
        return None, (502, "无法连接模型目录，请检查网络和 API 地址")
    except Exception:
        return None, _INVALID
