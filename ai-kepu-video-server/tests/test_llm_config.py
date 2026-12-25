import json

import pytest

from src.config import Config


def test_old_mimo_config_is_inferred_without_losing_credentials():
    config = {
        "llm": {
            "base_url": "https://token-plan-sgp.xiaomimimo.com/v1",
            "api_key": "secret",
            "model": "mimo-v2.5-pro",
            "protocol": "openai",
        }
    }

    Config._normalize_llm_config(config)

    assert config["llm"]["provider"] == "mimo"
    assert config["llm"]["model"] == "openai/mimo-v2.5-pro"
    assert config["llm"]["api_key"] == "secret"


def test_unknown_legacy_endpoint_falls_back_to_custom():
    config = {
        "llm": {
            "base_url": "https://private.test/v1",
            "api_key": "key",
            "model": "private-model",
            "protocol": "anthropic",
        }
    }

    Config._normalize_llm_config(config)

    assert config["llm"]["provider"] == "custom"
    assert config["llm"]["model"] == "private-model"
    assert config["llm"]["protocol"] == "anthropic"


def test_provider_options_are_allowlisted():
    config = {
        "llm": {
            "provider": "bedrock",
            "model": "bedrock/anthropic.claude-test",
            "provider_options": {
                "aws_region_name": "us-east-1",
                "unsafe": "drop",
            },
        }
    }

    Config._normalize_llm_config(config)

    assert config["llm"]["provider_options"] == {
        "aws_region_name": "us-east-1"
    }


def test_invalid_explicit_provider_is_reinferred_from_model():
    config = {
        "llm": {
            "provider": "not-a-provider",
            "model": "deepseek/deepseek-chat",
        }
    }

    Config._normalize_llm_config(config)

    assert config["llm"]["provider"] == "deepseek"


def test_save_model_config_persists_normalized_llm_and_other_defaults(
    tmp_path, monkeypatch
):
    config_file = tmp_path / "config.json"
    monkeypatch.setattr(Config, "CONFIG_FILE", config_file)
    monkeypatch.setattr(Config, "LEGACY_CONFIG_FILE", tmp_path / "legacy.json")

    Config.save_model_config(
        {
            "llm": {
                "provider": "bedrock",
                "base_url": "",
                "model": "anthropic.claude-test",
                "provider_options": {
                    "aws_region_name": "us-west-2",
                    "unsafe": "drop",
                },
            }
        }
    )

    persisted = json.loads(config_file.read_text(encoding="utf-8"))
    assert persisted["llm"]["provider"] == "bedrock"
    assert persisted["llm"]["model"] == "bedrock/anthropic.claude-test"
    assert persisted["llm"]["provider_options"] == {
        "aws_region_name": "us-west-2"
    }
    assert persisted["tts"]["mimo"]["model"] == Config.MIMO_TTS_MODEL
    assert persisted["image"]["model"] == Config.SEEDREAM_MODEL
    assert persisted["generation"]["prompt_concurrency"] == 4
    assert persisted["generation"]["image_concurrency"] == 8
    assert persisted["generation"]["retry_count"] == 2
    assert persisted["generation"]["retry_interval_seconds"] == 5


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, 4), (0, 1), (1, 1), (6, 6), (9, 8), ("bad", 4)],
)
def test_prompt_concurrency_is_normalized(value, expected):
    config = {"generation": {"prompt_concurrency": value}}

    Config._normalize_generation_config(config)

    assert config["generation"]["prompt_concurrency"] == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, 2), (-1, 0), (0, 0), (3, 3), (8, 5), ("bad", 2)],
)
def test_generation_retry_count_is_normalized(value, expected):
    config = {"generation": {"retry_count": value}}

    Config._normalize_generation_config(config)

    assert config["generation"]["retry_count"] == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, 5), (0, 1), (1, 1), (12, 12), (90, 60), ("bad", 5)],
)
def test_generation_retry_interval_is_normalized(value, expected):
    config = {"generation": {"retry_interval_seconds": value}}

    Config._normalize_generation_config(config)

    assert config["generation"]["retry_interval_seconds"] == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, 8), (0, 1), (1, 1), (6, 6), (12, 8), ("bad", 8)],
)
def test_image_concurrency_defaults_to_measured_burst_limit(value, expected):
    config = {"generation": {"image_concurrency": value}}

    Config._normalize_generation_config(config)

    assert config["generation"]["image_concurrency"] == expected


def test_clean_install_selects_an_official_preset_without_rewriting_legacy_configs(monkeypatch, tmp_path):
    from src.text.provider_catalog import get_provider

    monkeypatch.setattr(Config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(Config, "LEGACY_CONFIG_FILE", tmp_path / "old.json")
    for field in ("LLM_API_KEY", "LLM_MODEL", "LLM_BASE_URL", "LLM_PROVIDER", "ANTHROPIC_API_KEY"):
        monkeypatch.setattr(Config, field, "")
    monkeypatch.setattr(Config, "LLM_PROTOCOL", "openai")
    monkeypatch.setattr(Config, "ANTHROPIC_BASE_URL", "https://api.anthropic.com")
    monkeypatch.setattr(Config, "ANTHROPIC_MODEL", "claude-sonnet-4-5")

    new = Config.load_model_config()["llm"]
    assert new["provider"] == "openai"
    assert new["model"] == get_provider("openai")["recommended_model"]
    assert new["base_url"] == "https://api.openai.com/v1"
    assert not new["api_key"]
    assert not Config.CONFIG_FILE.exists()

    monkeypatch.setattr(Config, "LLM_BASE_URL", "https://custom.test/v1")
    assert Config.load_model_config()["llm"]["base_url"] == "https://custom.test/v1"
    monkeypatch.setattr(Config, "LLM_BASE_URL", "")
    monkeypatch.setattr(Config, "ANTHROPIC_API_KEY", "test-legacy")
    assert Config.load_model_config()["llm"]["base_url"] == "https://api.anthropic.com"
    monkeypatch.setattr(Config, "ANTHROPIC_API_KEY", "")

    Config.LEGACY_CONFIG_FILE.write_text(json.dumps({"llm": {
        "model": "claude-sonnet-4-5", "base_url": "https://api.anthropic.com",
        "provider": "custom", "protocol": "openai"
    }}), encoding="utf-8")
    old = Config.load_model_config()["llm"]
    assert old["provider"] == "custom"
    assert old["protocol"] == "openai"
    assert old["base_url"] == "https://api.anthropic.com"
    assert old["model"] == "claude-sonnet-4-5"


@pytest.mark.parametrize("provider_id,base", [
    ("anthropic", "https://api.anthropic.com"),
    ("mimo", "https://api.xiaomimimo.com/v1"),
    ("moonshot", "https://api.moonshot.cn/v1"),
    ("zai", "https://open.bigmodel.cn/api/paas/v4"),
    ("deepseek", "https://api.deepseek.com"),
])
def test_partial_provider_switch_does_not_inherit_another_site(monkeypatch, tmp_path, provider_id, base):
    from src.text.provider_catalog import get_provider

    monkeypatch.setattr(Config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(Config, "LEGACY_CONFIG_FILE", tmp_path / "old.json")
    Config.save_model_config({"llm": {
        "provider": "openai", "api_key": "first", "base_url": "https://api.openai.com/v1",
        "model": "openai/first",
    }})
    switched = Config.save_model_config({"llm": {"provider": provider_id}})["llm"]
    assert switched["api_key"] == ""
    assert switched["base_url"] == base
    assert switched["model"] == get_provider(provider_id)["recommended_model"]
    assert switched["provider_options"] == {}
    same = Config.save_model_config({"llm": {"api_key": "second"}})["llm"]
    assert same["base_url"] == base
    assert Config.save_model_config({"llm": {"model": "next"}})["llm"]["api_key"] == "second"
    new_address = Config.save_model_config({"llm": {"base_url": "https://other.invalid"}})["llm"]
    assert not new_address["api_key"]


def test_partial_gateway_switch_does_not_carry_credentials_or_assume_a_site(monkeypatch, tmp_path):
    monkeypatch.setattr(Config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(Config, "LEGACY_CONFIG_FILE", tmp_path / "old.json")
    Config.save_model_config({"llm": {
        "provider": "openai", "base_url": "https://api.openai.com/v1", "api_key": "old",
    }})
    with pytest.raises(ValueError, match="自定义"):
        Config.save_model_config({"llm": {"provider": "custom", "api_key": "new"}})
    assert Config.load_model_config()["llm"]["api_key"] == "old"
    Config.save_model_config({"llm": {
        "provider": "custom", "protocol": "openai", "base_url": "https://gateway.invalid/v1",
        "api_key": "old", "model": "gateway-a",
    }})
    other = Config.save_model_config({"llm": {
        "protocol": "anthropic", "base_url": "https://gateway.invalid",
    }})["llm"]
    assert not other["api_key"]
    assert not other["model"]
    assert other["protocol"] == "anthropic"
