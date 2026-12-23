"""Translate one storyboard frame into each supported synchronous image protocol."""

import base64
from urllib.parse import quote, urlsplit

from src.api.error_model import ClassifiedError, ErrorCode, make_safe_error


def _landscape_size(width, height, square, standard, wide):
    ratio = max(width, height) / min(width, height)
    size = wide if ratio >= 1.6 else standard if ratio >= 1.15 else square
    return size if width >= height else "x".join(reversed(size.split("x")))


def _size(config, width, height):
    provider = config["provider"]
    model = config["model"].lower()
    size = config.get("size") or "auto"
    if provider == "gemini":
        if ":" in size:
            return size
        if size != "auto":
            width, height = map(int, size.split("x"))
        return _landscape_size(width, height, "1x1", "4x3", "16x9").replace("x", ":")
    if size != "auto":
        return size
    if provider == "agnes":
        return _landscape_size(width, height, "1024x1024", "1024x1024", "1024x576")
    if provider == "qwen":
        return _landscape_size(width, height, "1328x1328", "1472x1104", "1664x928")
    if provider == "seedream":
        if "seedream-4" in model:
            return _landscape_size(width, height, "2048x2048", "2304x1728", "2848x1600")
        return _landscape_size(width, height, "2048x2048", "2368x1776", "2816x1584")
    wide = "1792x1024" if "dall-e-3" in model or "dalle-3" in model else "1536x1024"
    return _landscape_size(width, height, "1024x1024", wide, wide)


def image_request(config, prompt, width, height):
    """Only Agnes accepts extra_body. Gemini uses native generateContent."""
    url = config["api_url"]
    model = config["model"]
    provider = config["provider"]
    key = config["api_key"]
    headers = {"Content-Type": "application/json"}
    size = _size(config, width, height)
    if provider == "gemini":
        url = url.replace("{model}", quote(model.removeprefix("models/"), safe=""))
        headers["x-goog-api-key"] = key
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseModalities": ["TEXT", "IMAGE"],
                "imageConfig": {"aspectRatio": size},
            },
        }
    else:
        headers["Authorization"] = f"Bearer {key}"
        payload = {"model": model, "prompt": prompt, "size": size}
        if provider != "seedream":
            payload["n"] = 1
        if provider == "agnes":
            payload["extra_body"] = {"response_format": "url"}
    return url, headers, payload


def _gemini_image(body):
    if (body.get("promptFeedback") or {}).get("blockReason"):
        raise ClassifiedError(make_safe_error(ErrorCode.CONTENT_POLICY, provider="gemini"))
    for candidate in body.get("candidates") or []:
        if candidate.get("finishReason") in {"SAFETY", "IMAGE_SAFETY", "PROHIBITED_CONTENT", "IMAGE_PROHIBITED_CONTENT"}:
            raise ClassifiedError(make_safe_error(ErrorCode.CONTENT_POLICY, provider="gemini"))
        for part in (candidate.get("content") or {}).get("parts") or []:
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and not part.get("thought"):
                return base64.b64decode(inline["data"], validate=True)
    raise ValueError("Missing image part")


def image_source(body, provider) -> bytes | str:
    """Return decoded bytes or an HTTP URL for a separate anonymous download."""
    if provider == "gemini":
        return _gemini_image(body)
    item = body["data"][0]
    encoded = item.get("b64_json") or item.get("base64")
    if encoded:
        return base64.b64decode(encoded, validate=True)
    url = item["url"]
    if url.startswith("data:image/") and ";base64," in url:
        return base64.b64decode(url.split(";base64,", 1)[1], validate=True)
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None:
        raise ValueError("Invalid image URL")
    return url
