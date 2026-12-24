"""Local image connections, public summaries and immutable task selections."""

import hashlib
import re
from urllib.parse import urlsplit


def _preset(key, name, url, models, sizes, hint):
    return {
        "id": key, "name": name, "api_url": url, "model": models[0],
        "models": models, "sizes": ["auto", *sizes], "hint": hint,
    }


_STANDARD_SIZES = ["1024x1024", "1536x1024", "1024x1536"]
IMAGE_PROVIDERS = [
    _preset("agnes", "Agnes", "https://apihub.agnes-ai.com/v1/images/generations",
            ["agnes-image-2.1-flash"], ["1024x1024", "1024x576", "576x1024"],
            "沿用 Agnes 接口，自动按画幅选择尺寸。"),
    _preset("openai", "OpenAI Images", "https://api.openai.com/v1/images/generations",
            ["gpt-image-2.6-flare", "gpt-image-2.6-sunburst", "gpt-image-2.5-flare", "gpt-image-2.5-sunburst"],
            _STANDARD_SIZES, "也可填兼容服务的 /v1 地址或完整生图地址。"),
    _preset("qwen", "阿里云百炼 Qwen-Image",
            "https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/images/generations",
            ["qwen-image-2.1-turbo", "qwen-image-2.1-pro", "qwen-image-3.0", "qwen-image-3.0-pro"],
            ["1664x928", "928x1664", "1472x1104", "1104x1472", "1328x1328"],
            "将 {WorkspaceId} 换成工作空间 ID，或粘贴对应地域的百炼 Images 兼容地址。"),
    _preset("seedream", "豆包 Seedream", "https://ark.cn-beijing.volces.com/api/v3/images/generations",
            ["doubao-seedream-5-5-261028", "doubao-seedream-5-0-pro-260628", "doubao-seedream-5-0-flash-260915"],
            ["2048x2048", "2816x1584", "1584x2816", "2368x1776", "1776x2368"],
            "使用火山方舟 API Key，模型可填写已开通的模型 ID 或推理接入点 ID。"),
    _preset("gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            ["gemini-3.1-flash-image", "gemini-3-pro-image"],
            ["1:1", "16:9", "9:16", "4:3", "3:4"],
            "使用 Gemini API Key。地址中的 {model} 会自动替换，尺寸按画面比例提交。"),
    _preset("custom", "自定义（OpenAI 兼容）", "", [""], _STANDARD_SIZES,
            "填写完整生图地址或 /v1 根地址，模型名按服务商要求填写。"),
]
_PROVIDERS = {item["id"]: item for item in IMAGE_PROVIDERS}
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


class ImageConfigError(ValueError):
    """Safe to show to local users. Never include user inputs in messages."""


def _infer(url):
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return "custom"
    return {
        "apihub.agnes-ai.com": "agnes", "api.openai.com": "openai",
        "ark.cn-beijing.volces.com": "seedream",
        "generativelanguage.googleapis.com": "gemini",
    }.get(host, "custom")


def _endpoint(value, provider):
    try:
        parsed = urlsplit(value)
        valid = parsed.hostname and parsed.port != 0 and parsed.scheme in {"http", "https"}
    except ValueError:
        valid = False
    if not valid or parsed.username is not None or re.search(r"[?#\\\s\x00-\x1f]", value):
        raise ImageConfigError("请填写不含密钥、用户信息或查询参数的 HTTP(S) 生图地址")
    if "{WorkspaceId}" in value:
        raise ImageConfigError("请在百炼地址中填入自己的工作空间 ID")
    if "{" in parsed.netloc or "}" in parsed.netloc:
        raise ImageConfigError("请填写完整的生图域名")
    # Keep explicitly supplied paths verbatim. Redirects on authenticated POSTs are blocked.
    url = value
    path = parsed.path.rstrip("/")
    if provider == "gemini":
        if not path or re.search(r"/v\d+(?:beta\d*|alpha\d*)?$", path):
            url = value.rstrip("/") + ("" if path else "/v1beta") + "/models/{model}:generateContent"
        if not url.rstrip("/").endswith("/models/{model}:generateContent") or url.count("{model}") != 1:
            raise ImageConfigError("Gemini 地址应以 /v1beta 或 /models/{model}:generateContent 结尾")
    elif not path or re.search(r"/v\d+$", path):
        url = value.rstrip("/") + ("" if path else "/v1") + "/images/generations"
    if re.search(r"[{}]", url.replace("{model}", "") if provider == "gemini" else url):
        raise ImageConfigError("请替换生图地址中的占位符")
    return url


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _connection(raw, previous=None, *, strict):
    if not isinstance(raw, dict) or not _ID.fullmatch(_text(raw.get("id"))):
        raise ImageConfigError("生图连接 ID 无效")
    url = _text(raw.get("api_url"))
    provider = _text(raw.get("provider")) or _infer(url)
    if provider not in _PROVIDERS:
        raise ImageConfigError("不支持的生图服务商")
    name = _text(raw.get("name", _PROVIDERS[provider]["name"]))
    model = _text(raw.get("model"))
    size = _text(raw.get("size")) or "auto"
    if strict and not (0 < len(name) <= 64 and model):
        raise ImageConfigError("请填写连接名称（最多 64 字）和模型名称")
    if strict and size not in _PROVIDERS[provider]["sizes"] and not re.fullmatch(r"[1-9]\d{0,4}x[1-9]\d{0,4}", size):
        raise ImageConfigError("请选择有效的图片尺寸或填写宽x高")
    try:
        url = _endpoint(url, provider)
    except ImageConfigError:
        if strict:
            raise
        # Do not expose any inline credentials from an obsolete URL to the browser.
        url = ""
    key = _text(raw.get("api_key"))
    if raw.get("clear_api_key") is True:
        key = ""
    elif not key and previous and previous["api_key"]:
        if (url, provider) != (previous["api_url"], previous["provider"]):
            raise ImageConfigError("更改生图服务商或地址后，请重新输入 API Key 或明确清除旧密钥")
        key = previous["api_key"]
    return {"id": _text(raw["id"]), "name": name, "provider": provider,
            "api_url": url, "model": model, "size": size, "api_key": key}


def image_catalog_credentials(draft, saved_image=None):
    """Resolve only the fields needed to list models, without creating a connection."""
    provider = _text(draft.get("provider"))
    if provider not in _PROVIDERS:
        raise ImageConfigError("请选择生图服务商")
    url = _endpoint(_text(draft.get("api_url")), provider)
    key = _text(draft.get("api_key"))
    if draft.get("clear_api_key") or not isinstance(draft.get("api_key", ""), str):
        raise ImageConfigError("请先填写生图 API Key")
    if not key:
        identifier = _text(draft.get("connection_id"))
        if not saved_image or not _ID.fullmatch(identifier):
            raise ImageConfigError("请先填写生图 API Key")
        connection = select_connection(saved_image, identifier)
        if (provider, url) != (connection["provider"], connection["api_url"]):
            raise ImageConfigError("服务商或地址已更改，请重新输入 API Key")
        key = connection["api_key"]
    if not key:
        raise ImageConfigError("请先填写生图 API Key")
    return provider, url, key


def normalize_image(image, previous=None):
    """Migrate flat configs in memory. Merge secrets by ID only on explicit save."""
    old = {c["id"]: c for c in previous["connections"]} if previous else {}
    if "connections" in image:
        raw = image["connections"]
        if not isinstance(raw, list) or not raw:
            raise ImageConfigError("请至少保留一条生图连接")
        default = image.get("default_connection_id")
    elif previous:
        # An older client can change one selected connection without losing others.
        default = image.get("default_connection_id", previous["default_connection_id"])
        raw = []
        for item in old.values():
            if item["id"] == default:
                item = {**item, **image, "id": default, "api_key": image.get("api_key")}
                if "api_url" in image and "provider" not in image and image["api_url"] != old[default]["api_url"]:
                    item["provider"] = _infer(_text(image["api_url"]))
            raw.append(item)
    else:
        default = "legacy"
        raw = [{**image, "id": default}]
    connections = {}
    for item in raw:
        identifier = _text(item.get("id")) if isinstance(item, dict) else ""
        if identifier in connections:
            raise ImageConfigError("生图连接 ID 重复")
        connections[identifier] = _connection(item, old.get(identifier), strict=previous is not None)
    if not isinstance(default, str) or default not in connections:
        raise ImageConfigError("请选择有效的默认生图连接")
    summary = {k: v for k, v in connections[default].items() if k != "api_key"}
    return {**summary, "default_connection_id": default, "connections": list(connections.values())}


def load_image(defaults, stored):
    """Never inherit an environment key for a different service in an old flat file."""
    if "connections" in stored:
        return normalize_image(stored)
    source = normalize_image(defaults)
    raw = {**defaults, **{k: v for k, v in stored.items() if v is not None}}
    image = normalize_image(raw)
    if stored.get("api_key") is None and (
        image["provider"] != source["provider"] or image["api_url"] != source["api_url"]
    ):
        image["connections"][0]["api_key"] = ""
    return image


def public_config(config):
    image = normalize_image(config["image"])
    visible = [{**item, "api_key": "", "has_api_key": bool(item["api_key"])}
               for item in image["connections"]]
    selected = next(c for c in visible if c["id"] == image["default_connection_id"])
    return {**config, "image": {**image, **selected, "connections": visible},
            "image_providers": IMAGE_PROVIDERS}


def _endpoint_id(connection):
    return hashlib.sha256(connection["api_url"].encode("utf-8")).hexdigest()


def select_connection(image, identifier=None):
    if "connections" not in image:
        image = normalize_image(image)
    selected = identifier if identifier is not None else image["default_connection_id"]
    for item in image["connections"]:
        if item["id"] == selected:
            return dict(item)
    raise ImageConfigError("生图连接已删除，请在项目设置中重新选择")


def image_snapshot(image, identifier=None):
    item = select_connection(image, identifier)
    return {**{field: item[field] for field in ("id", "provider", "name", "model", "size")},
            "endpoint_id": _endpoint_id(item)}


def resolve_image(image, snapshot=None):
    if snapshot is None:
        return select_connection(image)
    if not isinstance(snapshot, dict) or not snapshot.get("id"):
        raise ImageConfigError("生图连接无效，请在项目设置中重新选择")
    item = select_connection(image, snapshot["id"])
    if item["provider"] != snapshot.get("provider") or _endpoint_id(item) != snapshot.get("endpoint_id"):
        raise ImageConfigError("生图连接的服务商或地址已变化，请在项目设置中重新选择")
    return {**item, "model": snapshot["model"], "size": snapshot["size"]}
