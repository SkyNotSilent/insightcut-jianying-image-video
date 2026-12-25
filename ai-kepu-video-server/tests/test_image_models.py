"""Local-only integration tests for image model discovery. Never call an external service."""

import asyncio
import json
from io import BytesIO
from threading import current_thread

import pytest
import requests
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from src.api import routes
from src.config import Config

KEY = "dummy-discovery-key"
URL = "https://gateway.invalid/private/v1"
DRAFT = {"connection_id": "draft", "provider": "custom", "api_url": URL, "api_key": KEY}


def response(body, status=200):
    result = requests.Response()
    result.status_code = status
    result.raw = BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())
    return result


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(Config, "LEGACY_CONFIG_FILE", tmp_path / "legacy.json")
    monkeypatch.setattr(Config, "SEEDREAM_API_KEY", "never-use-the-environment")

    def no_network(*args, **kwargs):
        pytest.fail("Unexpected provider call")

    monkeypatch.setattr(requests.Session, "request", no_network)


@pytest.fixture
def feed(monkeypatch):
    calls = []
    replies = []

    def get(url, **kwargs):
        calls.append((url, kwargs, current_thread().name))
        if not replies:
            pytest.fail("Unexpected extra catalog request")
        value = replies.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(requests, "get", get)
    return calls, replies


def discover(**params):
    return asyncio.run(routes.fetch_image_models({**DRAFT, **params}))


def ids(result, name="models"):
    return [item["id"] for item in result[name]]


def test_api_discovers_unsaved_gateway_without_model_or_generation(feed):
    calls, replies = feed
    replies.append(response({"data": [
        {"id": "acme/high-res", "architecture": {"output_modalities": ["image", "text"]},
         "display_name": "Acme Art"},
        "gpt-image-2", "acme/high-res", "vendor/FLUX.1-schnell", "DALL-E-3", "opaque-alias",
        "gpt-4o", "claude-sonnet", "qwen-vl", "image-embedding", "image-to-video", "whisper-1",
        {"id": "vision-only", "architecture": {"input_modalities": ["image"], "output_modalities": ["text"]}},
    ]}))
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app) as client:
        result = client.post(routes.router.prefix + "/config/image-models", json=DRAFT)
    assert result.status_code == 200
    assert result.json() == {
        "models": [{"id": name, "label": "Acme Art" if name == "acme/high-res" else name}
                   for name in ("acme/high-res", "gpt-image-2", "vendor/FLUX.1-schnell", "DALL-E-3")],
        "unverified_models": [{"id": "opaque-alias", "label": "opaque-alias"}],
        "truncated": False,
    }
    (url, request, thread), = calls
    assert url == URL + "/models" and request["headers"]["Authorization"] == "Bearer " + KEY
    assert request["allow_redirects"] is False and request["stream"] is True and request["timeout"]
    assert thread.startswith("media-io") and not Config.CONFIG_FILE.exists()
    assert KEY not in result.text and URL not in result.text


@pytest.mark.parametrize(("provider", "address", "target", "model"), [
    ("agnes", "https://agnes.invalid/v1/images/generations", "https://agnes.invalid/v1/models", "agnes-image-2.1-flash"),
    ("openai", "https://openai.invalid/", "https://openai.invalid/v1/models", "gpt-image-1"),
    ("qwen", URL + "/images/generations/", URL + "/models", "qwen-image-2.1-pro"),
    ("seedream", "https://proxy.invalid/ark/api/v3/", "https://proxy.invalid/ark/api/v3/models", "proxy/seedream-5.5"),
    ("custom", URL, URL + "/models", "nano-banana-pro"),
])
def test_urls_keep_the_same_gateway_and_prefix(feed, provider, address, target, model):
    calls, replies = feed
    replies.append(response([model]))
    assert ids(discover(provider=provider, api_url=address)) == [model]
    assert calls[0][0] == target


def saved_connections():
    connections = [
        {"id": name, "name": name, "model": "old", "provider": "custom", "api_url": URL, "api_key": secret}
        for name, secret in [("first", "unrelated"), ("second", "saved-fixture")]
    ]
    saved = Config.save_model_config({"image": {"default_connection_id": "first", "connections": connections}})
    return {"connection_id": "second", "revision": saved["revision"], "api_key": ""}


def test_saved_and_typed_keys_do_not_cross_accounts_or_mutate_config(feed):
    calls, replies = feed
    args = saved_connections()
    before = Config.CONFIG_FILE.read_bytes()
    replies.extend([response({"data": []}), response({"models": []})])
    assert ids(discover(**args, api_url=URL + "/images/generations")) == []
    assert ids(discover(**{**args, "api_key": "new-value", "api_url": "https://new.invalid/v1"})) == []
    assert [kw["headers"]["Authorization"] for _, kw, _ in calls] == ["Bearer saved-fixture", "Bearer new-value"]
    assert Config.CONFIG_FILE.read_bytes() == before


@pytest.mark.parametrize(("change", "code"), [
    ({"api_url": "https://other.invalid/v1"}, 400),
    ({"api_url": URL + "/other/v1"}, 400),
    ({"provider": "openai"}, 400),
    ({"connection_id": "unknown"}, 400),
    ({"connection_id": None}, 400),
    ({"revision": "old"}, 409),
    ({"revision": ""}, 400),
    ({"clear_api_key": True}, 400),
    ({"api_key": ["invalid"]}, 400),
])
def test_saved_key_requires_current_matching_connection(feed, change, code):
    args = {**saved_connections(), **change}
    with pytest.raises(HTTPException) as failure:
        discover(**args)
    assert failure.value.status_code == code
    assert not feed[0]


def test_revision_checked_inside_io_worker(feed, monkeypatch):
    args = saved_connections()

    async def rotate_then_call(fn, *args, **kwargs):
        Config.save_model_config({"generation": {"retry_count": 1}})
        return fn(*args)

    monkeypatch.setattr(routes, "run_io", rotate_then_call)
    with pytest.raises(HTTPException) as failure:
        discover(**args)
    assert failure.value.status_code == 409 and not feed[0]


@pytest.mark.parametrize(("change", "code"), [
    ({"api_url": "file:///tmp/demo"}, 400),
    ({"api_url": URL + "?key=" + KEY}, 400),
    ({"api_url": "https://user:password@gateway.invalid"}, 400),
    ({"api_url": "https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"}, 400),
    ({"api_url": "https://gateway.invalid/special/render/"}, 404),
    ({"provider": "unknown"}, 400),
    ({"api_key": ""}, 400),
])
def test_invalid_draft_never_sends_a_request(feed, change, code):
    with pytest.raises(HTTPException) as failure:
        discover(**change)
    assert failure.value.status_code == code
    assert not feed[0] and KEY not in str(failure.value)


def test_gemini_pages_only_include_generate_content_images(feed):
    calls, replies = feed
    replies.extend([
        response({"models": [
            {"name": "models/gemini-3-pro-image", "displayName": "Gemini Image",
             "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/imagen-4.0", "supportedGenerationMethods": ["predict"]},
            {"name": "models/gemini-image-embedding", "supportedGenerationMethods": ["embedContent"]},
        ], "nextPageToken": "second-page"}),
        response({"models": [
            {"name": "models/gemini-3-pro-image"},
            {"name": "models/gemini-nano-banana-3"},
            {"name": "models/gemini-new", "outputModalities": ["TEXT", "IMAGE"]},
        ]}),
    ])
    result = discover(provider="gemini", api_url="https://google.invalid/gateway/v1beta")
    assert ids(result) == ["gemini-3-pro-image", "gemini-nano-banana-3", "gemini-new"]
    assert result["models"][0]["label"] == "Gemini Image"
    assert result["unverified_models"] == [] and not result["truncated"]
    assert len(calls) == 2 and calls[1][1]["params"]["pageToken"] == "second-page"
    for url, kwargs, _ in calls:
        assert url == "https://google.invalid/gateway/v1beta/models"
        assert kwargs["headers"]["x-goog-api-key"] == KEY and "Authorization" not in kwargs["headers"]
        assert kwargs["allow_redirects"] is False and KEY not in url


def test_dashscope_official_catalog_filters_compatible_ids_and_paginates(feed):
    calls, replies = feed
    base = "https://workspace.cn-beijing.maas.aliyuncs.com"
    replies.extend([
        response({"success": True, "output": {"total": 3, "page_no": 1, "models": [
            {"model": "qwen-image-2.1-pro", "name": "千问", "capabilities": ["IG"]},
            {"model": "wan2.6-t2i", "capabilities": ["IG"]},
        ]}}),
        response({"success": True, "output": {"total": 3, "page_no": 2, "models": [
            {"model": "qwen-image-3.0", "capabilities": ["IG"]},
        ]}}),
    ])
    result = discover(provider="qwen", api_url=base + "/compatible-mode/v1/images/generations")
    assert ids(result) == ["qwen-image-2.1-pro", "qwen-image-3.0"]
    assert not result["unverified_models"] and result["models"][0]["label"] == "千问"
    assert len(calls) == 2
    for page, (url, kwargs, _) in enumerate(calls, 1):
        assert url == base + "/api/v1/models"
        assert kwargs["params"]["capabilities"] == "IG" and kwargs["params"]["page_no"] == page


def test_ark_official_catalog_excludes_input_only_video_and_retired_models(feed):
    _, replies = feed
    replies.append(response({"data": [
        {"id": "doubao-seedream-5-5-261028", "domain": "ImageGeneration", "status": "Published"},
        {"id": "doubao-seedream-5-0", "modalities": {"output_modalities": ["image"]}},
        {"id": "doubao-seedream-old", "domain": "ImageGeneration", "status": "Retired"},
        {"id": "seededit", "domain": "ImageGeneration"},
        {"id": "doubao-seed-2-1-pro", "domain": "VLM", "modalities": {"input_modalities": ["image"],
                                                               "output_modalities": ["text"]}},
        {"id": "seedance", "domain": "VideoGeneration"},
    ]}))
    result = discover(provider="seedream", api_url="https://ark.cn-beijing.volces.com/api/v3/images/generations")
    assert ids(result) == ["doubao-seedream-5-5-261028", "doubao-seedream-5-0"]
    assert not result["unverified_models"]


def test_authoritative_capability_beats_name_and_unknown_is_separate(feed):
    _, replies = feed
    replies.append(response({"data": [
        {"id": "future-art", "capabilities": {"image_generation": True}},
        {"id": "t2i-2", "task_type": ["TextToImage"]},
        {"id": "proxy/model", "mode": "image_generation"},
        {"id": "gpt-image-denied", "output_modalities": ["text"]},
        {"id": "gpt-image-disabled", "capabilities": {"image_generation": False}},
        {"id": "qwen-image-vu", "capabilities": ["VU", "TG"]},
        {"id": "just-vision", "mode": "chat", "input_modalities": ["text", "image"]},
        {"id": "large-video", "type": "video_generation"},
        {"id": "acme-a", "mode": "embedding"},
        {"id": "private-deployment-32"}, "gpt-image-1", "unknown-abc",
        "gpt-4o-mini-tts", "seedance-2", "video-gen", "flux-video", "embed-v3",
        "rerank-lite", "text-embedding-3-small", "qwen-vl-2", "gpt-image-caption", "deepseek-chat",
    ]}))
    result = discover()
    assert ids(result) == ["future-art", "t2i-2", "proxy/model", "gpt-image-1"]
    assert ids(result, "unverified_models") == ["private-deployment-32", "unknown-abc"]


@pytest.mark.parametrize("path", ["/api/v1", "/api/v1/images", "/api/v1/images/generations"])
def test_openrouter_uses_typed_image_directory_and_excludes_edit_only_models(feed, path):
    calls, replies = feed
    image = {"output_modalities": [{"type": "image"}]}
    replies.append(response({"data": [
        {"id": "vendor/art", **image, "input_modalities": [{"type": "text"}]},
        {"id": "vendor/optional", **image, "supported_parameters": {"input_references": {"min": 0, "max": 8}}},
        {"id": "recraft/remove-background", **image, "input_modalities": [{"type": "image"}]},
        {"id": "vendor/required", **image, "input_modalities": [{"type": "text"}, {"type": "image"}],
         "supported_parameters": {"input_references": {"min": 1, "max": 8}}},
        {"id": "vendor/edited", **image,
         "input_modalities": [{"type": "text"}, {"type": "image", "supported_inputs": {"references": {"min": 1}}}]},
        {"id": "gpt-image-only-vision", "output_modalities": [{"type": "text"}]},
    ]}))
    result = discover(api_url="https://openrouter.ai" + path)
    assert calls[0][0] == "https://openrouter.ai/api/v1/images/models"
    assert not calls[0][1]["params"]
    assert ids(result) == ["vendor/art", "vendor/optional"]
    assert not result["unverified_models"]


def test_image_directory_rejects_only_explicitly_incompatible_output_formats(feed):
    _, replies = feed
    def formats(*names):
        return {"supported_parameters": {"output_format": {"type": "enum", "values": list(names)}}}

    replies.append(response({"data": [
        {"id": "vendor/vector", "output_modalities": ["image"], **formats("svg")},
        {"id": "vendor/vector-only", "output_modalities": [{"type": "image", **formats("image/svg+xml")}]},
        {"id": "vendor/both", "output_modalities": ["image"], **formats("svg", "PNG")},
        {"id": "vendor/raster", "output_modalities": ["image"], **formats("image/jpeg")},
        {"id": "vendor/preview", "output_modalities": [{"type": "image", **formats("webp")}]},
        {"id": "vendor/unspecified", "output_modalities": ["image"], **formats()},
    ]}))
    result = discover(api_url="https://openrouter.ai/api/v1")
    assert ids(result) == ["vendor/both", "vendor/raster", "vendor/preview", "vendor/unspecified"]
    assert not result["unverified_models"]


def test_compatible_gateway_stays_on_its_own_api_and_respects_required_image_inputs(feed):
    calls, replies = feed
    replies.append(response({"data": [
        {"id": "vendor/deployment", "endpoints": ["/api/v1/images"]},
        {"id": "vendor/only-input", "architecture": {"input_modalities": ["image"], "output_modalities": ["image"]}},
        {"id": "vendor/required", "output_modalities": ["image"], "supported_parameters": {"input_references": {"min": 1}}},
        {"id": "vendor/generate", "output_modalities": ["image"], "supported_parameters": ["input_references"]},
    ]}))
    result = discover(api_url="https://openrouter.ai.invalid/api/v1")
    assert ids(result) == ["vendor/deployment", "vendor/generate"]
    assert calls[0][0] == "https://openrouter.ai.invalid/api/v1/models"
    assert not calls[0][1]["params"]


def test_output_metadata_overrides_input_name_and_generic_endpoint(feed):
    _, replies = feed
    replies.append(response({"data": [
        {"id": "deploy-1", "inference_metadata": {"response_modality": ["Image"]}},
        {"id": "gpt-image-only-text", "inference_metadata": {"response_modality": ["Text"]}},
        {"id": "deploy-2", "endpoints": ["/v1/images/generations"], "output_modalities": ["text"]},
        {"id": "gpt-image-disabled", "endpoints": ["/v1/images/generations"],
         "capabilities": {"image_generation": False}},
    ]}))
    assert discover() == {"models": [{"id": "deploy-1", "label": "deploy-1"}],
                          "unverified_models": [], "truncated": False}


def test_mixed_gateway_discovery_distinguishes_image_output_from_input(feed):
    _, replies = feed
    replies.append(response({"data": [
        {"id": "deploy-1", "capabilities": {"output_modalities": ["image"]}},
        {"id": "deploy-2", "endpoints": ["/v1/images/generations"]},
        {"id": "deploy-3", "architecture": {"modality": "text+image->image+text"}},
        {"id": "deploy-4", "architecture": {"modality": "text+image->text"}},
        {"id": "deploy-5", "endpoints": ["/v1/chat/completions", "/v1/images/edits"]},
        {"id": "gpt-image-1", "enabled": False},
        {"id": "vision-model", "mode": "image", "type": "image_to_text"},
        "vendor/image-v2", "xai/grok-imagine-image", "image-01", "image-recognition",
        "image-to-text", "qwen-image-edit", "gpt-image-captioning", "gpt-image-translate",
        "image2video", "image-embeddings", "arbitrary-name",
    ]}))
    result = discover()
    assert ids(result) == ["deploy-1", "deploy-2", "deploy-3", "vendor/image-v2",
                           "xai/grok-imagine-image", "image-01"]
    assert ids(result, "unverified_models") == ["arbitrary-name"]


def test_malicious_provider_cannot_echo_secrets_or_raw_metadata(feed):
    _, replies = feed
    replies.append(response({"data": [
        {"id": "gpt-image-1", "display_name": "Bearer " + KEY, "secret": KEY, "description": URL},
        {"id": "gpt-image-" + KEY}, {"id": URL}, {"id": "fake\nline"},
        {"id": "over" * 300}, {"id": "sk-do-not-show-this"}, {"id": "gpt-image-2", "label": URL},
        {"id": "gpt-image-3", "label": "token=secret-data"},
        {"id": "gpt-image-4", "label": "Key " + KEY.upper()},
    ]}))
    result = discover()
    assert result["models"] == [{"id": name, "label": name} for name in (
        "gpt-image-1", "gpt-image-2", "gpt-image-3", "gpt-image-4",
    )]
    assert not result["unverified_models"]
    assert KEY not in repr(result) and URL not in repr(result)


@pytest.mark.parametrize(("upstream", "code"), [
    (401, 401), (403, 403), (404, 404), (405, 404), (429, 429), (500, 502), (307, 502),
    (b"bad-json", 502), ({"error": {"message": KEY}}, 502), ({"success": False, "data": []}, 502),
    (requests.Timeout(KEY), 502), (RuntimeError(KEY), 502),
])
def test_failure_does_not_leak_provider_state(feed, upstream, code, caplog):
    calls, replies = feed
    replies.append(response({"message": KEY}, upstream) if isinstance(upstream, int)
                   else upstream if isinstance(upstream, Exception) else response(upstream))
    with pytest.raises(HTTPException) as failure:
        discover()
    assert failure.value.status_code == code and len(calls) == 1
    assert failure.value.__context__ is None and failure.value.__cause__ is None
    assert KEY not in caplog.text + str(failure.value)
    for entry in failure.traceback:
        if "/src/" in str(entry.path):
            assert KEY not in repr(entry.frame.f_locals) and URL not in repr(entry.frame.f_locals)


def test_repeated_page_token_is_bounded_and_first_page_is_retained(feed):
    calls, replies = feed
    page = {"models": [{"name": "models/gemini-3.1-flash-image"}], "nextPageToken": "repeat"}
    replies.extend([response(page), response(page)])
    result = discover(provider="gemini", api_url="https://google.invalid/v1beta")
    assert len(calls) == 2 and ids(result) == ["gemini-3.1-flash-image"]
    assert result["truncated"] is True


def test_large_response_is_rejected_and_large_directory_is_bounded(feed):
    _, replies = feed
    replies.append(response(b"x" * (5 * 1024 * 1024)))
    with pytest.raises(HTTPException) as failure:
        discover()
    assert failure.value.status_code == 502
    replies.append(response({"data": [f"gpt-image-{n}" for n in range(2000)]}))
    result = discover()
    assert 0 < len(result["models"]) <= 500 and result["truncated"] is True
    replies.append(response({"data": ["gpt-4o"] * 10000 + ["gpt-image-late"]}))
    assert discover() == {"models": [], "unverified_models": [], "truncated": True}
