"""
图片生成模块
使用项目选择的生图连接生成并保存图片
"""

from collections import deque
from dataclasses import replace
from io import BytesIO
import logging
import re
import threading
import time
import uuid
from pathlib import Path

import requests

from src.api.task_runtime import TaskCancelled
from src.config import Config, ConfigConflict
from src.image_connections import select_connection
from src.media.image_protocols import image_request, image_source
from src.utils.media_validation import validate_image
from src.api.error_model import (
    ClassifiedError,
    ErrorCode,
    classify_exception,
    make_safe_error,
)

logger = logging.getLogger(__name__)
_RATE_LIMIT_LOCK = threading.Lock()
_IMAGE_REQUEST_TIMESTAMPS: dict[int, deque[float]] = {}
_IMAGE_RATE_LIMIT = 20
_IMAGE_RATE_WINDOW_SECONDS = 60.0

# 风格预设（附加到 prompt 末尾）
STYLE_PRESETS = {
    "写实风格":   "photorealistic, cinematic lighting, 4k, high detail",
    "电影质感":   "cinematic lighting, film still, dramatic composition, high detail",
    "电影胶片":   "film grain, cinematic, anamorphic lens, vintage color grading, 35mm film",
    "吉卜力":     "soft pastel colors, warm sunlight, peaceful, dreamy, Studio Ghibli inspired",
    "治愈系":     "soft pastel colors, warm sunlight, peaceful, dreamy, Studio Ghibli inspired",
    "3D动画":     "3D animated film style, stylized characters, soft lighting, detailed environment",
    "赛博朋克":   "cyberpunk, neon lights, rainy night, futuristic city, blade runner aesthetic",
    "国风":       "Chinese ink painting, traditional brush strokes, misty mountains, elegant, minimalist",
    "水墨国风":   "Chinese ink painting, traditional brush strokes, misty mountains, elegant, minimalist",
    "油彩画":     "oil painting, visible brush strokes, rich colors, painterly texture, gallery quality",
    "毛毡风":     "felt craft art style, handmade felt texture, wool fabric, cute flat illustration, soft tactile surface, warm pastel tones, cozy miniature diorama look",
}


class GeneratedImagePath(str):
    """String-compatible path carrying the prompt actually accepted upstream."""

    def __new__(
        cls,
        path: str,
        *,
        requested_prompt: str,
        submitted_prompt: str,
        fallback_used: bool,
    ):
        value = super().__new__(cls, path)
        value.requested_prompt = requested_prompt
        value.submitted_prompt = submitted_prompt
        value.fallback_used = bool(fallback_used)
        return value


class ImageGenerator:
    """图片生成器 - Images 和 Gemini generateContent"""

    def __init__(self, output_dir: str = "output/images", generation_config: dict = None):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        generation_config = generation_config or Config.generation_config()
        self.image_snapshot = generation_config.get("image_connection")
        self.provider = (self.image_snapshot.get("provider")
                         if isinstance(self.image_snapshot, dict) else None) or "image"
        self.single_attempt = generation_config.get("single_attempt") is True
        self.trial_revision = generation_config.get("trial_revision") if self.single_attempt else None
        retry_count = 0 if self.single_attempt else generation_config.get("retry_count", 2)
        self.max_attempts = max(1, min(6, int(retry_count) + 1))
        self.retry_interval_seconds = max(
            1,
            min(60, int(generation_config.get("retry_interval_seconds", 5))),
        )

    def generate(
        self,
        prompt: str,
        index: int = 0,
        width: int = 1920,
        height: int = 1080,
        style: str = "写实风格",
        style_suffix: str = None,
        filename: str = None,
    ) -> str:
        """
        生成 AI 图像，返回本地路径。

        Args:
            prompt: 英文图像描述
            index: 片段序号（用于文件命名）
            width: 图片宽度
            height: 图片高度
            style: 风格预设
            style_suffix: 自定义风格 prompt 后缀，优先级高于 style 预设
            filename: 自定义文件名（不含扩展名），如果为 None 则使用 segment_{index:03d}
        """
        output_stem = filename or f"segment_{index:03d}_{uuid.uuid4().hex}"

        # 组合 prompt + 风格
        suffix = (style_suffix or "").strip() or STYLE_PRESETS.get(style, STYLE_PRESETS["写实风格"])
        full_prompt = f"{prompt}, {suffix}"

        result, submitted, failure = self._generate_image(prompt, suffix, full_prompt, width, height)
        # Keep provider responses and authenticated requests out of exception chains.
        if failure:
            if failure.code is ErrorCode.CANCELLED:
                raise TaskCancelled(failure.safe_message) from None
            raise ClassifiedError(failure) from None

        image_bytes, extension = result
        output_path = self.output_dir / f"{output_stem}{extension}"
        output_path.write_bytes(image_bytes)
        logger.debug("图像已保存，大小 %s 字节", len(image_bytes))
        return GeneratedImagePath(
            str(output_path),
            requested_prompt=full_prompt,
            submitted_prompt=submitted,
            fallback_used=submitted != full_prompt,
        )

    def _generate_image(self, prompt, suffix, full_prompt, width, height):
        provider = self.provider
        try:
            if self.trial_revision is not None:
                config = Config.image_config(self.image_snapshot, expected_revision=self.trial_revision)
            elif self.image_snapshot is None:
                config = Config.image_config()
            else:
                config = Config.image_config(self.image_snapshot)
            if not isinstance(config, dict):
                raise ValueError("Missing image configuration")
            if not config.get("provider"):
                config = select_connection(config)
            provider = config["provider"]
            if not all(config.get(field) for field in ("api_key", "api_url", "model")):
                raise ValueError("Missing image configuration")
        except ConfigConflict:
            return None, None, make_safe_error(ErrorCode.CONFLICT, provider=provider)
        except (KeyError, TypeError, ValueError):
            return None, None, make_safe_error(ErrorCode.CONFIG_MISSING, provider=provider)

        # This is the only boundary with access to credentials. Never propagate
        # transport or decoder exceptions carrying private frame locals.
        try:
            return self._request_image(config, prompt, suffix, full_prompt, width, height)
        except TaskCancelled:
            return None, None, make_safe_error(ErrorCode.CANCELLED, provider=provider)
        except ClassifiedError as error:
            return None, None, error.safe_error
        except Exception:
            return None, None, make_safe_error(ErrorCode.PROVIDER_ERROR, provider=provider)

    def _request_image(self, config, prompt, suffix, full_prompt, width, height):
        provider = config["provider"]
        submitted = full_prompt
        fallback_prompts = iter(self._content_policy_fallbacks(prompt, suffix))
        attempt = 0
        while True:
            if provider == "agnes":
                self._wait_for_rate_limit(hash(config["api_key"]))
            response = None
            try:
                url, headers, payload = image_request(config, submitted, width, height)
                response = requests.post(
                    url, headers=headers, json=payload, timeout=90, allow_redirects=False
                )
                response.raise_for_status()
                if 300 <= response.status_code < 400:
                    return None, None, make_safe_error(
                        ErrorCode.PROVIDER_ERROR, provider=provider, http_status=response.status_code
                    )
                break
            except (requests.RequestException, OSError) as error:
                safe = self._provider_error(error, config)
            except (TypeError, ValueError, ZeroDivisionError):
                return None, None, make_safe_error(ErrorCode.CONFIG_MISSING, provider=provider)

            if self._is_content_policy_rejection(response):
                submitted = None if self.single_attempt else next(fallback_prompts, None)
                if submitted is None:
                    return None, None, make_safe_error(
                        ErrorCode.CONTENT_POLICY, provider=provider,
                        http_status=safe.http_status, request_id=safe.request_id,
                    )
                logger.warning("图片提示词未通过内容检查，已改用安全表达重试")
                continue
            if not safe.retryable or attempt >= self.max_attempts - 1:
                return None, None, safe
            self._pause(self._retry_delay(safe, attempt))
            attempt += 1

        # Malformed successful responses must not cause a second billable POST.
        source = image_source(response.json(), provider)

        if isinstance(source, str):
            for attempt in range(self.max_attempts):
                try:
                    download = requests.get(source, timeout=90)
                    download.raise_for_status()
                    source = download.content
                    break
                except (requests.RequestException, OSError) as error:
                    safe = self._provider_error(error, config)
                if not safe.retryable or attempt >= self.max_attempts - 1:
                    return None, None, safe
                self._pause(self._retry_delay(safe, attempt))
        image = validate_image(BytesIO(source))
        extension = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}[image["format"]]
        return (source, extension), submitted, None

    @staticmethod
    def _provider_error(error, config):
        safe = classify_exception(error, provider=config["provider"])
        # Some gateways echo values from the incoming headers as a request ID.
        if safe.request_id and config["api_key"] in safe.request_id:
            safe = replace(safe, request_id=None)
        return safe

    @staticmethod
    def _is_content_policy_rejection(resp) -> bool:
        if getattr(resp, "status_code", None) != 400:
            return False
        try:
            body = resp.json()
        except Exception:
            return False
        error = body.get("error") if isinstance(body, dict) else None
        if not isinstance(error, dict):
            return False
        code = str(error.get("code") or "").strip().lower()
        error_type = str(error.get("type") or "").strip().lower()
        return code in {
            "content_policy_violation",
            "content_filter",
            "prompt_rejected",
        } or error_type in {"content_policy_violation", "content_filter"}

    @staticmethod
    def _content_policy_fallbacks(prompt: str, suffix: str):
        """Return deterministic, model-free fallbacks for a rejected image prompt."""
        replacements = (
            (r"\bbroken\s+chains?\b", "a winding open path"),
            (r"\bchains?\b", "flowing ribbons"),
            (r"\btrauma(?:tic)?\b", "personal growth"),
            (r"\bblood(?:y)?\b", "deep crimson tones"),
            (r"\b(?:guns?|rifles?|pistols?|firearms?)\b", "everyday objects"),
            (r"\b(?:knives?|blades?|swords?)\b", "crafted objects"),
            (r"\b(?:dead|death|corpse|wound(?:ed)?|injur(?:y|ed))\b", "stillness"),
            (r"\b(?:violent|violence|attack|fighting|warfare)\b", "challenge"),
        )
        softened = str(prompt or "")
        for pattern, replacement in replacements:
            softened = re.sub(pattern, replacement, softened, flags=re.IGNORECASE)
        softened = re.sub(r"\s+", " ", softened).strip(" ,")
        first = (
            f"{softened}, calm positive educational scene, clear subject, warm natural light, {suffix}"
            if softened
            else ""
        )
        generic = (
            "A calm hopeful person moving forward through warm sunlight and blooming "
            "natural surroundings, symbolic personal growth and emotional resilience, "
            f"clear educational composition, {suffix}"
        )
        original = f"{prompt}, {suffix}".strip(" ,")
        seen = {original}
        for candidate in (first, generic):
            normalized = re.sub(r"\s+", " ", candidate).strip(" ,")
            if normalized and normalized not in seen:
                seen.add(normalized)
                yield normalized

    def _pause(self, seconds):
        wait = getattr(self, 'on_provider_wait', None)
        token = getattr(self, 'cancellation', None)
        if wait: wait(True)
        try:
            if token:
                if token._cancelled.wait(seconds): token.raise_if_cancelled()
            else: time.sleep(seconds)
        finally:
            if wait: wait(False)

    def _wait_for_rate_limit(self, key_hash: int) -> None:
        # Quota follows an Agnes key, including when multiple connections share it.
        while True:
            with _RATE_LIMIT_LOCK:
                now = time.monotonic()
                for key, timestamps in list(_IMAGE_REQUEST_TIMESTAMPS.items()):
                    while timestamps and now - timestamps[0] >= _IMAGE_RATE_WINDOW_SECONDS:
                        timestamps.popleft()
                    if not timestamps:
                        del _IMAGE_REQUEST_TIMESTAMPS[key]
                timestamps = _IMAGE_REQUEST_TIMESTAMPS.setdefault(key_hash, deque())
                if len(timestamps) < _IMAGE_RATE_LIMIT:
                    timestamps.append(now)
                    return
                wait_seconds = max(0.01, _IMAGE_RATE_WINDOW_SECONDS - (now - timestamps[0]))
            self._pause(wait_seconds)

    def _retry_delay(self, failure, attempt: int = 0) -> float:
        if failure and failure.code is ErrorCode.RATE_LIMIT:
            return failure.retry_after_seconds if failure.retry_after_seconds is not None else 60.0
        return float(self.retry_interval_seconds * (attempt + 1))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    gen = ImageGenerator()
    path = gen.generate(
        prompt="A futuristic city with flying cars, golden hour, wide angle",
        index=0,
        style="电影胶片",
    )
    print(f"图片保存到: {path}")
