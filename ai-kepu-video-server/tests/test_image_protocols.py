"""Network-free contract tests for the image provider boundary."""

import base64
from pathlib import Path

import pytest
import requests

from src.api.error_model import ClassifiedError, ErrorCode
from src.config import Config
from src.media import image_generator as media
from src.media.image_generator import ImageGenerator
from src.media.image_protocols import image_request


B64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
PNG = base64.b64decode(B64)
SECRET = "test-credential-for-image-contract"
IMAGES = "https://gateway.example/v1/images/generations"
GEMINI = "https://gemini.example/v1beta/models/{model}:generateContent"


class Response:
    def __init__(self, body=None, status=200, headers=None):
        self.body = body
        self.status_code = status
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(SECRET, response=self)

    def json(self):
        return self.body


@pytest.fixture
def generate(tmp_path, monkeypatch):
    def unexpected_request(*args, **kwargs):
        pytest.fail("Unexpected network access")

    monkeypatch.setattr(requests, "get", unexpected_request)
    monkeypatch.setattr(requests, "post", unexpected_request)

    def make(provider, *, size="auto", model="example-model", key=SECRET, retries=0):
        config = {
            "id": "first",
            "provider": provider,
            "api_url": GEMINI if provider == "gemini" else IMAGES,
            "api_key": key,
            "model": model,
            "size": size,
        }
        monkeypatch.setattr(Config, "image_config", lambda: config)
        return ImageGenerator(str(tmp_path), {"retry_count": retries})

    return make


@pytest.mark.parametrize(("provider", "model", "canvas", "expected"), [
    ("agnes", "agnes-image-2.1-flash", (1920, 1080), "1024x576"),
    ("openai", "gpt-image-1", (1080, 1440), "1024x1536"),
    ("custom", "custom/image", (1920, 1080), "1536x1024"),
    ("qwen", "qwen-image-2.1-pro", (1920, 1080), "1664x928"),
    ("qwen", "qwen-image-3.0", (1080, 1920), "928x1664"),
    ("seedream", "doubao-seedream-5-5-261028", (1920, 1080), "2816x1584"),
    ("seedream", "doubao-seedream-4-0-260415", (1080, 1440), "1728x2304"),
])
def test_images_protocols(generate, monkeypatch, provider, model, canvas, expected):
    sent = []
    generator = generate(provider, model=model)

    def post(url, **kwargs):
        sent.append((url, kwargs))
        return Response({"data": [{"b64_json": B64}]})

    monkeypatch.setattr(requests, "post", post)
    path = generator.generate("题目", width=canvas[0], height=canvas[1], style_suffix="画风")
    assert Path(path).read_bytes() == PNG
    assert path.submitted_prompt == "题目, 画风"
    (url, request), = sent
    assert url == IMAGES
    assert request["allow_redirects"] is False
    assert request["headers"]["Authorization"] == f"Bearer {SECRET}"
    payload = request["json"]
    assert payload["model"] == model and payload["size"] == expected
    assert payload["prompt"] == path.submitted_prompt
    assert SECRET not in repr(payload)
    if provider == "agnes":
        assert payload["extra_body"] == {"response_format": "url"}
    else:
        assert "extra_body" not in payload
    if provider == "seedream":
        assert "n" not in payload
    else:
        assert payload["n"] == 1


@pytest.mark.parametrize(("canvas", "ratio"), [
    ((1920, 1080), "16:9"), ((1080, 1920), "9:16"), ((1080, 1080), "1:1"),
    ((1440, 1080), "4:3"), ((1080, 1440), "3:4"),
])
@pytest.mark.parametrize(("provider", "suffix"), [("openai", "/generations"), ("custom", "")])
def test_openrouter_auto_uses_aspect_ratio_for_text_to_image(provider, suffix, canvas, ratio):
    url = "https://openrouter.ai/api/v1/images" + suffix
    model = "black-forest-labs/flux-3.1-image"
    config = {"provider": provider, "api_url": url, "model": model, "api_key": SECRET, "size": "auto"}
    target, headers, data = image_request(config, "prompt", *canvas)
    assert target == url and headers["Authorization"] == f"Bearer {SECRET}"
    assert data.get("aspect_ratio") == ratio
    assert data["model"] == model and data["prompt"] == "prompt"
    assert "size" not in data
    panorama = image_request({**config, "model": "tencent/hy-world-2.1-panorama"}, "prompt", *canvas)[2]
    assert "size" not in panorama and "aspect_ratio" not in panorama
    fixed = image_request({**config, "size": "1024x1024"}, "prompt", *canvas)[2]
    assert fixed["size"] == "1024x1024" and "aspect_ratio" not in fixed


@pytest.mark.parametrize("url", [
    "https://openrouter.ai.invalid/api/v1/images/generations",
    "https://openrouter.ai/private/v1/images/generations",
])
def test_ordinary_image_gateway_keeps_its_pixel_size(url):
    config = {"provider": "custom", "api_url": url, "model": "any", "api_key": SECRET}
    data = image_request(config, "prompt", 1920, 1080)[2]
    assert data == {"model": "any", "prompt": "prompt", "size": "1536x1024", "n": 1}


@pytest.mark.parametrize(("size", "field", "ratio"), [
    ("auto", "inlineData", "3:4"),
    ("16:9", "inline_data", "16:9"),
    ("1024x1024", "inlineData", "1:1"),
])
def test_gemini_native_endpoint_parts_and_aspect_ratio(generate, monkeypatch, size, field, ratio):
    sent = []
    generator = generate("gemini", model="models/gemini-image", size=size)

    def post(url, **kwargs):
        sent.append((url, kwargs))
        return Response({"candidates": [{"content": {"parts": [
            {"text": "done"},
            {"thought": True, field: {"mimeType": "image/png", "data": "skip"}},
            {field: {"mimeType": "image/png", "data": B64}},
        ]}}]})

    monkeypatch.setattr(requests, "post", post)
    path = generator.generate("树", style_suffix="水彩", width=1080, height=1440)
    assert Path(path).read_bytes() == PNG
    (url, request), = sent
    assert url == "https://gemini.example/v1beta/models/gemini-image:generateContent"
    assert request["allow_redirects"] is False
    assert request["headers"]["x-goog-api-key"] == SECRET
    assert "Authorization" not in request["headers"]
    assert SECRET not in repr(request["json"])
    assert request["json"]["contents"][0]["parts"] == [{"text": "树, 水彩"}]
    options = request["json"]["generationConfig"]
    assert "IMAGE" in options["responseModalities"]
    assert options["imageConfig"]["aspectRatio"] == ratio


def test_single_connection_snapshot_used_for_retries_and_url_download(tmp_path, monkeypatch):
    snapshot = {"id": "pinned", "provider": "custom", "model": "pinned-model"}
    resolved, posts, downloads, sleeps = [], [], [], []

    def resolve(selected=None):
        resolved.append(selected)
        return {"provider": "custom", "api_url": IMAGES, "api_key": SECRET,
                "size": "1232x736", "model": "pinned-model"}

    def post(url, **kwargs):
        posts.append(kwargs)
        if len(posts) == 1:
            return Response(status=429, headers={"Retry-After": "9"})
        return Response({"data": [{"url": "https://files.example/image.png"}]})

    def get(url, **kwargs):
        downloads.append((url, kwargs))
        result = Response()
        result.content = PNG
        return result

    monkeypatch.setattr(Config, "image_config", resolve)
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(media.time, "sleep", sleeps.append)
    gen = ImageGenerator(str(tmp_path), {"image_connection": snapshot, "retry_count": 1})
    assert gen.provider == "custom"
    assert not resolved
    assert Path(gen.generate("tree")).read_bytes() == PNG
    assert resolved == [snapshot]
    assert sleeps == [9]
    assert len(posts) == 2
    assert posts[0] == posts[1]
    assert posts[0]["json"]["size"] == "1232x736"
    assert len(downloads) == 1 and SECRET not in repr(downloads)


@pytest.mark.parametrize(("provider", "response", "code"), [
    ("gemini", Response(status=307), ErrorCode.PROVIDER_ERROR),
    ("gemini", Response({"promptFeedback": {"blockReason": "SAFETY"}}), ErrorCode.CONTENT_POLICY),
    ("gemini", Response({"candidates": [{"content": {"parts": [{"text": "answer"}]}}]}),
     ErrorCode.PROVIDER_ERROR),
    ("seedream", Response(status=403, headers={"x-request-id": SECRET}), ErrorCode.AUTH),
    ("qwen", Response({"data": [{"b64_json": "###"}]}), ErrorCode.PROVIDER_ERROR),
    ("openai", Response({"data": [{"b64_json": "aGVsbG8="}]}), ErrorCode.PROVIDER_ERROR),
    ("custom", Response({"data": [None]}), ErrorCode.PROVIDER_ERROR),
])
def test_rejected_or_malformed_response_is_safe(generate, monkeypatch, tmp_path, caplog,
                                                provider, response, code):
    monkeypatch.setattr(requests, "post", lambda *args, **kwargs: response)
    with pytest.raises(ClassifiedError) as failure:
        generate(provider).generate("tree")
    safe = failure.value.safe_error
    assert safe.provider == provider and safe.code is code
    assert failure.value.__context__ is None and failure.value.__cause__ is None
    assert SECRET not in repr(safe.to_record()) + caplog.text
    assert not list(tmp_path.iterdir())


def test_missing_selected_key_never_uses_environment(generate, monkeypatch):
    monkeypatch.setattr(Config, "SEEDREAM_API_KEY", "unrelated-default")
    with pytest.raises(ClassifiedError) as failure:
        generate("qwen", key="").generate("tree")
    assert failure.value.safe_error.code is ErrorCode.CONFIG_MISSING


def test_removed_snapshot_does_not_block_pipeline_or_use_default(tmp_path, monkeypatch):
    def removed(snapshot):
        raise ValueError(SECRET)

    monkeypatch.setattr(Config, "image_config", removed)
    gen = ImageGenerator(str(tmp_path), {"image_connection": {"id": "removed"}})
    with pytest.raises(ClassifiedError) as failure:
        gen.generate("tree")
    assert failure.value.safe_error.code is ErrorCode.CONFIG_MISSING
    assert failure.value.__context__ is None
    assert SECRET not in str(failure.value)


def test_agnes_throttles_per_key_only_and_does_not_retain_keys(generate, monkeypatch):
    monkeypatch.setattr(media, "_IMAGE_REQUEST_TIMESTAMPS", {})
    monkeypatch.setattr(requests, "post", lambda *args, **kwargs: Response({"data": [{"base64": B64}]}))
    now = [100.0]
    monkeypatch.setattr(media.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(media.time, "sleep", lambda sec: now.__setitem__(0, now[0] + sec))
    first = generate("agnes")
    for _ in range(20):
        first.generate("sun")
    generate("agnes", key="second-key").generate("moon")
    generate("openai").generate("moon")
    assert now[0] == 100.0
    generate("agnes").generate("sun")
    assert now[0] == 160.0
    assert SECRET not in repr(media._IMAGE_REQUEST_TIMESTAMPS)


@pytest.mark.parametrize("invalid", [None, {}, {"api_key": "orphan"}])
def test_no_configuration_reports_missing_without_fallback(tmp_path, monkeypatch, invalid):
    monkeypatch.setattr(Config, "image_config", lambda: invalid)
    gen = ImageGenerator(str(tmp_path), {"retry_count": 0})
    assert gen.provider == "image"
    with pytest.raises(ClassifiedError) as failure:
        gen.generate("tree")
    assert failure.value.safe_error.code is ErrorCode.CONFIG_MISSING


@pytest.mark.parametrize("truncated", [PNG[:16], b"\xff\xd8\xffcorrupt", b"RIFF....WEBP"])
def test_truncated_image_does_not_overwrite_an_existing_asset(
    generate, tmp_path, monkeypatch, truncated
):
    target = tmp_path / "existing.png"
    target.write_bytes(PNG)
    response = Response({"data": [{"b64_json": base64.b64encode(truncated).decode()}]})
    monkeypatch.setattr(requests, "post", lambda *args, **kwargs: response)
    with pytest.raises(ClassifiedError) as failure:
        generate("qwen").generate("tree", filename="existing")
    assert failure.value.safe_error.code is ErrorCode.PROVIDER_ERROR
    assert target.read_bytes() == PNG
    assert list(tmp_path.iterdir()) == [target]


def test_transport_failures_keep_provider_details_out_of_traceback(generate, monkeypatch, caplog):
    def fail(*args, **kwargs):
        raise requests.ConnectionError("unredacted " + SECRET)
    monkeypatch.setattr(requests, "post", fail)
    with pytest.raises(ClassifiedError) as failure:
        generate("openai").generate("tree")
    assert failure.value.safe_error.code is ErrorCode.NETWORK
    assert failure.value.__cause__ is None and failure.value.__context__ is None
    assert SECRET not in caplog.text
    for entry in failure.traceback:
        if "src/media/" in str(entry.path):
            assert SECRET not in repr(entry.frame.f_locals)


def test_selected_provider_uses_live_key_but_saved_model(monkeypatch, tmp_path):
    monkeypatch.setattr(Config, "CONFIG_FILE", tmp_path / "image.json")
    monkeypatch.setattr(Config, "LEGACY_CONFIG_FILE", tmp_path / "previous.json")
    connections = [
        dict(id="first", name="first", provider="openai", model="original",
             api_url=IMAGES, api_key=SECRET),
        dict(id="second", name="second", provider="openai", model="other",
             api_url="https://other.example/v1", api_key="different"),
    ]
    Config.save_model_config({"image": {"default_connection_id": "first", "connections": connections}})
    selected = Config.image_snapshot()
    connections[0].update(model="new", api_key="rotated")
    Config.save_model_config({"image": {"default_connection_id": "second", "connections": connections}})
    sent = []
    def post(url, **kwargs):
        sent.append((url, kwargs))
        return Response({"data": [{"url": "data:image/png;base64," + B64}]})
    monkeypatch.setattr(requests, "post", post)
    generator = ImageGenerator(str(tmp_path), {"image_connection": selected, "retry_count": 0})
    assert Path(generator.generate("tree")).read_bytes() == PNG
    (url, request), = sent
    assert url == IMAGES and request["json"]["model"] == "original"
    assert request["headers"]["Authorization"] == "Bearer rotated"


@pytest.mark.parametrize(("status", "code"), [
    (400, ErrorCode.CONTENT_POLICY),
    (429, ErrorCode.RATE_LIMIT),
    (503, ErrorCode.PROVIDER_ERROR),
])
def test_single_attempt_never_resubmits_even_for_policy_rejections(
    tmp_path, monkeypatch, status, code
):
    monkeypatch.setattr(Config, "image_config", lambda: {
        "provider": "openai", "api_url": IMAGES, "api_key": SECRET, "model": "test",
    })
    calls = []
    pauses = []

    def post(url, **kwargs):
        calls.append(url)
        return Response({"error": {"code": "content_filter"}}, status=status)

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(media.time, "sleep", pauses.append)
    generator = ImageGenerator(str(tmp_path), {"single_attempt": True, "retry_count": 5})
    with pytest.raises(ClassifiedError) as failure:
        generator.generate("tree")
    assert failure.value.safe_error.code is code
    assert calls == [IMAGES]
    assert not pauses


def test_download_retries_without_second_paid_generation(generate, monkeypatch):
    posts, downloads, sleeps = [], [], []

    def post(url, **kwargs):
        posts.append(url)
        return Response({"data": [{"url": "https://files.example/item.png"}]})

    def get(url, **kwargs):
        downloads.append(kwargs)
        if len(downloads) == 1:
            return Response(status=429, headers={"retry-after": "3"})
        result = Response()
        result.content = PNG
        return result

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(media.time, "sleep", sleeps.append)
    assert Path(generate("seedream", retries=2).generate("tree")).read_bytes() == PNG
    assert len(posts) == 1 and len(downloads) == 2
    assert SECRET not in repr(downloads)
    assert sleeps == [3]


def test_cancelled_wait_propagates_without_request_locals(generate, monkeypatch):
    from src.api.task_runtime import TaskCancellation, TaskCancelled

    generator = generate("openai", retries=1)
    generator.cancellation = TaskCancellation()

    def post(url, **kwargs):
        generator.cancellation.cancel()
        return Response(status=429)

    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(TaskCancelled) as failure:
        generator.generate("tree")
    for entry in failure.traceback:
        if "src/media/" in str(entry.path):
            assert SECRET not in repr(entry.frame.f_locals)


@pytest.mark.parametrize("phase", ["transport", "json"])
def test_unexpected_adapter_failures_do_not_retain_provider_state(generate, monkeypatch, phase):
    class InvalidJSON(Response):
        def json(self):
            raise RecursionError(SECRET)

    def post(url, **kwargs):
        if phase == "transport":
            raise RuntimeError(SECRET)
        return InvalidJSON()

    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(ClassifiedError) as failure:
        generate("gemini").generate("tree")
    assert failure.value.safe_error.code is ErrorCode.PROVIDER_ERROR
    assert failure.value.safe_error.provider == "gemini"
    assert failure.value.__cause__ is None and failure.value.__context__ is None
    for entry in failure.traceback:
        if "src/media/" in str(entry.path):
            assert SECRET not in repr(entry.frame.f_locals)
