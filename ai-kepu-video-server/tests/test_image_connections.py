"""The task stores the image selection. Only the local config owns its key."""
import asyncio
import json
import os

import pytest
from fastapi import HTTPException

from src.api import routes
from src.config import Config
from src.api.models import CreateTaskRequest, CreateBatchRequest
from src.api.task_executor import _asset_snapshot_json, _task_generation_options


def test_project_listing_and_explicit_trial_are_separate_from_settings(config, monkeypatch):
    from src.media.image_generator import ImageGenerator
    from PIL import Image
    calls = []

    def fake_image(self, **kwargs):
        calls.append((self.image_snapshot, self.max_attempts))
        path = self.output_dir / "sample.png"
        Image.new("RGB", (4, 4)).save(path)
        return str(path)

    monkeypatch.setattr(ImageGenerator, "generate", fake_image)
    current = save(connection(), connection("example-two", "other"))
    summary = asyncio.run(routes.get_image_connections())
    assert len(summary["connections"]) == 2
    assert "example.invalid" not in json.dumps(summary)
    assert "demo-one" not in json.dumps(summary)
    args = {"connection_id": "other", "revision": current["revision"], "confirmed": True}
    for patch in [{"confirmed": False}, {"revision": "stale"}, {"connection_id": "gone"}]:
        with pytest.raises(HTTPException):
            asyncio.run(routes.test_image_config({**args, **patch}))
    assert not calls
    result = asyncio.run(routes.test_image_config(args))
    assert result.media_type == "image/png" and result.body.startswith(b"\x89PNG")
    assert calls == [(Config.image_snapshot("other"), 1)]


def test_legacy_pipeline_keeps_selection_when_default_changes(config, tmp_path, monkeypatch):
    from src.core.pipeline import VideoEditorPipeline
    monkeypatch.setenv("INSIGHTCUT_FAKE_PROVIDERS", "1")
    save(connection(), connection("second", "other"))
    pipeline = VideoEditorPipeline("test", output_dir=str(tmp_path / "untouched"))
    save(connection(), connection("second", "other"), default="other")
    assert Config.image_config(pipeline.image_generator.image_snapshot)["id"] == "home"


def test_trial_rechecks_revision_in_worker_before_charging(config, monkeypatch):
    from src.media.image_generator import ImageGenerator
    from src.media import image_generator
    old = save(connection())
    sent = []

    async def rotate_then_run(fn, *args, **kwargs):
        Config.save_model_config({"image": {"api_key": "rotated-key"}})
        return fn(*args)

    monkeypatch.setattr(routes, "run_io", rotate_then_run)
    monkeypatch.setattr(image_generator.requests, "post", lambda *a, **kw: sent.append(True))
    monkeypatch.setattr(ImageGenerator, "_wait_for_rate_limit", lambda *a: None)
    with pytest.raises(HTTPException) as error:
        asyncio.run(routes.test_image_config({"connection_id": "home", "confirmed": True,
                                               "revision": old["revision"]}))
    assert error.value.status_code == 409
    assert not sent


def test_task_selects_once_and_roundtrips_without_rebinding(config, monkeypatch):
    save(connection())
    lookups = []
    resolve = Config.image_snapshot
    monkeypatch.setattr(Config, "image_snapshot", lambda identifier: lookups.append(identifier) or resolve(identifier))
    options = routes._new_task_options({"image_connection_id": "home"})
    assert lookups == ["home"]
    save(connection(model="next-model"))
    restored = routes._stored_task_options({"generation_options_json": options})
    assert restored == options
    assert routes._updated_task_options(restored, dict(restored)) == restored
    assert lookups == ["home"]
    explicit = routes._updated_task_options(restored, {"image_connection_id": "home"})
    assert explicit["image_connection"]["model"] == "next-model"


def test_template_keeps_only_the_connection_id(config, monkeypatch):
    save(connection())
    monkeypatch.setattr(routes.mysql_client, "create_production_template", lambda values: values)
    payload = {"name": "test", "generation_options": routes._new_task_options({})}
    created = asyncio.run(routes.create_production_template(payload))
    assert created["generation_options"]["image_connection_id"] == "home"
    assert "image_connection" not in created["generation_options"]


def test_workspace_preserves_frozen_choice_until_explicit_rebind(config):
    save(connection(), connection("second", "other"))
    old = routes._new_task_options({"image_connection_id": "other"})
    row = {"generation_options_json": json.dumps(old)}
    save(connection(), connection("second", "other", model="new"))
    kept = routes._updated_task_options(routes._stored_task_options(row), {
        "retry_count": 4, "image_connection": {"api_key": "injected"},
    })
    assert kept["image_connection"]["model"] == "model/a"
    assert "injected" not in json.dumps(kept)
    rebound = routes._updated_task_options(kept, {"image_connection_id": "other"})
    assert rebound["image_connection"]["model"] == "new"
    assert rebound["retry_count"] == 4
    save(connection())
    assert routes._stored_task_options(row)["image_connection"]["id"] == "other"
    assert routes._updated_task_options(kept, {})["image_connection"]["id"] == "other"
    with pytest.raises(HTTPException):
        routes._updated_task_options(kept, {"image_connection_id": "other"})


@pytest.fixture
def config(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setattr(Config, "CONFIG_FILE", path)
    monkeypatch.setattr(Config, "LEGACY_CONFIG_FILE", tmp_path / "legacy.json")
    monkeypatch.setattr(Config, "SEEDREAM_API_KEY", "env-test-only")
    return path


def connection(key="demo-one", id="home", **fields):
    return dict({"id": id, "name": id, "provider": "openai", "api_key": key,
                 "api_url": "https://example.invalid/v1", "model": "model/a",
                 "size": "auto"}, **fields)


def save(*items, default="home", **extra):
    return asyncio.run(routes.update_config({
        "image": {"default_connection_id": default, "connections": list(items)}, **extra
    }))


@pytest.mark.parametrize("override", [
    {"api_url": "https://gateway.invalid/v1"},
    {"api_url": "https://gateway.invalid/v1", "api_key": None},
    {"provider": "custom"},
])
def test_flat_file_cannot_redirect_environment_credentials(config, override):
    config.write_text(json.dumps({"image": override}))
    assert not Config.image_config()["api_key"]


def test_partial_recovery_only_checks_missing_assets(config):
    save(connection())
    row = {"voice_type": "mimo:冰糖", "generation_options_json": json.dumps(routes._new_task_options({}))}
    missing_audio = {"missing_audio": 1, "missing_images": 0}
    missing_image = {"missing_audio": 0, "missing_images": 1}
    assert routes._asset_readiness(row, missing_image)["can_continue"]
    save(connection("new-key", "other"), default="other", tts={"mimo": {"api_key": "local-audio"}})
    ready = routes._asset_readiness(row, missing_audio)
    assert ready["can_continue"] and [item["key"] for item in ready["items"]] == ["tts"]
    assert not routes._asset_readiness(row, missing_image)["can_continue"]


def test_legacy_credential_survives_safe_api_roundtrip(config):
    original = {"image": {"api_url": Config.SEEDREAM_API_URL, "api_key": "demo-legacy",
                          "model": "old-image", "size": "1024x576"}}
    config.write_text(json.dumps(original))
    public = asyncio.run(routes.get_config())
    assert json.loads(config.read_text()) == original
    assert "demo-legacy" not in json.dumps(public)
    assert {p["id"] for p in public["image_providers"]} == {
        "agnes", "openai", "custom", "gemini", "seedream", "qwen"
    }
    assert public["image"]["default_connection_id"] == "legacy"
    assert public["image"]["connections"][0]["has_api_key"]
    loaded = asyncio.run(routes.update_config(public))
    assert "demo-legacy" not in json.dumps(loaded)
    assert Config.image_config()["api_key"] == "demo-legacy"
    assert Config.image_config()["provider"] == "agnes"
    assert Config.image_config()["model"] == "old-image"
    if os.name != "nt":
        assert config.stat().st_mode & 0o077 == 0
    Config.save_model_config({"image": {"api_key": "fixture-key"}})
    assert Config.image_config()["api_key"] == "fixture-key"


def test_independent_keys_snapshot_rotation_and_no_fallback(config):
    result = save(connection(), connection("demo-two", "work"))
    assert "demo-one" not in json.dumps(result)
    assert "demo-two" not in json.dumps(result)
    assert Config.image_config()["api_url"] == "https://example.invalid/v1/images/generations"
    snap = Config.image_snapshot()
    assert not {"api_key", "api_url", "connections"} & snap.keys()
    home, work = result["image"]["connections"]
    save(work, dict(home, model="new-model"), default="work")
    assert Config.image_config()["api_key"] == "demo-two"
    assert Config.image_config(snap)["api_key"] == "demo-one"
    assert Config.image_config(snap)["model"] == "model/a"
    assert Config.image_config(Config.image_snapshot("home"))["model"] == "new-model"
    save(dict(home, api_key="rotated"), work)
    assert Config.image_config(snap)["api_key"] == "rotated"
    save(dict(home, clear_api_key=True), work)
    assert Config.image_config()["api_key"] == ""
    assert not asyncio.run(routes.get_config())["image"]["has_api_key"]
    save(work, default="work")
    with pytest.raises(ValueError):
        Config.image_config(snap)
    assert routes._config_readiness(phase="assets", image_snapshot=snap)["items"][0]["status"] == "not_ready"


@pytest.mark.parametrize(("target", "expected"), [
    ("/images/generate/", "/images/generate/"),
    ("/proxy/v1/", "/proxy/v1/images/generations"),
    ("/", "/v1/images/generations"),
])
def test_custom_endpoint_preserves_explicit_path(config, target, expected):
    base = "https://gateway.invalid"
    saved = save(connection(provider="custom", api_url=base + target))
    assert saved["image"]["api_url"] == base + expected
    assert Config.image_config()["api_url"] == base + expected


def test_credentials_never_follow_changed_endpoint_or_provider(config):
    home = save(connection())["image"]["connections"][0]
    snap = Config.image_snapshot()
    for change in [{"api_url": "https://other.invalid/img"}, {"provider": "gemini"}]:
        with pytest.raises(HTTPException) as exc:
            save(dict(home, **change))
        assert exc.value.status_code == 400
        assert Config.image_config()["api_key"] == "demo-one"
    save(dict(home, api_url="https://other.invalid/endpoint", api_key="new-test"))
    with pytest.raises(ValueError):
        Config.image_config(snap)


@pytest.mark.parametrize("items", [
    [], [connection(id="other")], [connection(), connection()], [connection(provider="bogus")],
    [connection(api_url="file:///tmp/x")], [connection(api_url="https://name:pass@example.org")],
    [connection(api_url="https://foo.invalid/?key=secret")], [connection(name="")],
    [connection(provider="gemini", api_url="https://{model}.example.org/v1beta")],
    [connection(api_url="https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1")],
])
def test_reject_invalid_settings_atomically(config, items):
    save(connection())
    before = config.read_bytes()
    with pytest.raises(HTTPException) as exc:
        save(*items)
    assert exc.value.status_code == 400
    assert config.read_bytes() == before
    assert "secret" not in str(exc.value.detail)


def test_gemini_selected_at_single_and_batch_creation(config, monkeypatch):
    save(connection(), connection("demo-two", "g", provider="gemini", model="gemini-3.1-flash-image",
                                  api_url="https://google.invalid/v1beta"))
    snapshot = Config.image_snapshot("g")
    assert Config.image_config(snapshot)["api_url"].endswith("/models/{model}:generateContent")
    created = {}
    monkeypatch.setattr(routes, "_resolve_new_task_voice", lambda *a, **kw: "mimo:冰糖")
    monkeypatch.setattr(routes.task_manager, "create_task", lambda **kw: created.update(kw) or "tid")
    monkeypatch.setattr(routes.task_executor, "execute_task", lambda **kw: None)
    opts = {"image_connection_id": "g", "image_connection": {"api_key": "evil"}}
    asyncio.run(routes.create_task(CreateTaskRequest(theme="测试", generation_options=opts)))
    assert created["generation_options"]["image_connection"] == snapshot
    row = {"generation_options_json": json.dumps(created["generation_options"])}
    monkeypatch.setattr(routes.mysql_client, "create_batch", lambda bid, items, preset, c: preset)
    monkeypatch.setattr(routes.batch_scheduler, "wake", lambda: None)
    batch = asyncio.run(routes.create_batch(CreateBatchRequest(
        items=[{"theme": "甲"}, {"theme": "乙"}], generation_options=opts)))
    assert batch["generation_options"]["image_connection"] == snapshot
    assert _task_generation_options(row)["image_connection"] == snapshot
    asset = _asset_snapshot_json(row, {}, "image")
    assert "demo-two" not in asset and "evil" not in asset and "google.invalid" not in asset
    assert json.loads(asset)["generation_options"]["image_connection"] == snapshot
    with pytest.raises(HTTPException) as exc:
        asyncio.run(routes.create_task(CreateTaskRequest(theme="测试", generation_options={"image_connection_id": "gone"})))
    assert exc.value.status_code == 400
