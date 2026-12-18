"""Initialize configured online AI providers with automatic routing/fallback."""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import aiohttp

from core.ai_gateway_provider import AIGatewayProvider

logger = logging.getLogger(__name__)


class AIProvider:
    """Base online AI provider interface."""

    def __init__(self, name: str, model: str) -> None:
        self.name = name
        self.model = model

    async def generate(self, prompt: str, **kwargs: Any) -> str:
        raise NotImplementedError

    async def shutdown(self) -> None:
        return None


class OpenAIDirectProvider(AIProvider):
    """Direct OpenAI Chat Completions provider without hardcoded deprecated models."""

    endpoint = "https://api.openai.com/v1/chat/completions"

    def __init__(self, api_key: str, models: list[str] | None = None) -> None:
        model_list = models or self._discover_models()
        super().__init__("openai", model_list[0])
        self.api_key = api_key
        self.models = model_list

    @staticmethod
    def _discover_models() -> list[str]:
        raw = os.getenv("OPENAI_MODELS", os.getenv("OPENAI_MODEL", "")).strip()
        if raw:
            parsed = [m.strip() for m in raw.split(",") if m.strip()]
            if parsed:
                return parsed
        return ["gpt-4o-mini", "gpt-4.1-mini", "gpt-4o"]

    async def generate(self, prompt: str, **kwargs: Any) -> str:
        timeout = aiohttp.ClientTimeout(total=60)
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        temperature = float(kwargs.get("temperature", 0.2))
        max_tokens = int(kwargs.get("max_tokens", 1024))
        errors: list[str] = []

        async with aiohttp.ClientSession(timeout=timeout) as session:
            for model_name in self.models:
                payload = {
                    "model": model_name,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                }
                try:
                    async with session.post(
                        self.endpoint, json=payload, headers=headers
                    ) as resp:
                        body = await resp.text()
                        if resp.status >= 400:
                            errors.append(f"{model_name} ({resp.status}): {body}")
                            continue
                        data = json.loads(body)
                        self.model = model_name
                        return data["choices"][0]["message"].get("content") or ""
                except Exception as exc:
                    errors.append(f"{model_name}: {exc}")
                    continue

        raise RuntimeError("All OpenAI models failed -> " + " | ".join(errors))


class GeminiDirectProvider(AIProvider):
    """Direct Gemini generateContent provider with dynamic model candidates."""

    def __init__(self, api_key: str, models: list[str] | None = None) -> None:
        model_list = models or self._discover_models()
        super().__init__("gemini", model_list[0])
        self.api_key = api_key
        self.models = model_list

    @staticmethod
    def _discover_models() -> list[str]:
        raw = os.getenv("GEMINI_MODELS", os.getenv("GEMINI_MODEL", "")).strip()
        if raw:
            parsed = [m.strip().removeprefix("models/") for m in raw.split(",") if m.strip()]
            if parsed:
                return parsed
        return ["gemini-flash-latest", "gemini-2.5-flash", "gemini-2.5-pro"]

    async def generate(self, prompt: str, **kwargs: Any) -> str:
        timeout = aiohttp.ClientTimeout(total=60)
        errors: list[str] = []

        async with aiohttp.ClientSession(timeout=timeout) as session:
            for model_name in self.models:
                clean_model = model_name.removeprefix("models/")
                url = (
                    f"https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{clean_model}:generateContent?key={self.api_key}"
                )
                payload = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "temperature": float(kwargs.get("temperature", 0.2)),
                        "maxOutputTokens": int(kwargs.get("max_tokens", 1024)),
                    },
                }
                try:
                    async with session.post(url, json=payload) as resp:
                        body = await resp.text()
                        if resp.status >= 400:
                            errors.append(f"{clean_model} ({resp.status}): {body}")
                            continue
                        data = json.loads(body)
                        candidates = data.get("candidates") or []
                        parts = (
                            candidates[0]
                            .get("content", {})
                            .get("parts", [])
                            if candidates
                            else []
                        )
                        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
                        if text:
                            self.model = clean_model
                            return text
                        errors.append(f"{clean_model}: empty response")
                except Exception as exc:
                    errors.append(f"{clean_model}: {exc}")
                    continue

        raise RuntimeError("All Gemini models failed -> " + " | ".join(errors))


class OnlineRouterProvider(AIProvider):
    """Routes prompts across all configured online providers without fixing one model."""

    def __init__(self, providers: list[Any]) -> None:
        super().__init__("online-router", "auto")
        self.providers = providers
        self.last_provider: str | None = None
        self.last_model: str | None = None

    async def generate(self, prompt: str, **kwargs: Any) -> str:
        errors: list[str] = []
        for provider in self.providers:
            try:
                result = await provider.generate(prompt, **kwargs)
                self.last_provider = getattr(provider, "name", provider.__class__.__name__)
                self.last_model = getattr(provider, "model", "auto")
                return result
            except Exception as exc:
                errors.append(f"{provider.__class__.__name__}: {exc}")
                continue
        raise RuntimeError("All online providers failed -> " + " | ".join(errors))

    async def shutdown(self) -> None:
        for provider in self.providers:
            shutdown_fn = getattr(provider, "shutdown", None)
            if callable(shutdown_fn):
                await shutdown_fn()


class ProvidersBootstrap:
    """Bootstrap online providers only (offline LocalProvider removed)."""

    def __init__(self) -> None:
        self.providers: list[Any] = []
        self.active_provider: Any = None

    @staticmethod
    def _parse_models_env(var_name: str) -> list[str]:
        raw = os.getenv(var_name, "").strip()
        if not raw:
            return []
        return [m.strip() for m in raw.split(",") if m.strip()]

    async def initialize(self) -> "ProvidersBootstrap":
        configured: list[Any] = []

        openai_key = os.getenv("OPENAI_API_KEY", "").strip()
        if openai_key:
            openai_models = self._parse_models_env("OPENAI_MODELS") or None
            configured.append(OpenAIDirectProvider(api_key=openai_key, models=openai_models))

        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        if gemini_key:
            gemini_models = self._parse_models_env("GEMINI_MODELS") or None
            configured.append(GeminiDirectProvider(api_key=gemini_key, models=gemini_models))

        gateway_enabled = os.getenv("ENABLE_AI_GATEWAY", "false").strip().lower() in (
            "1",
            "true",
            "yes",
            "on",
        )
        gateway_key = os.getenv("AI_GATEWAY_API_KEY", "").strip()
        if gateway_enabled and gateway_key:
            gateway_models = self._parse_models_env("AI_GATEWAY_MODELS")
            gateway_model = os.getenv("AI_GATEWAY_MODEL", "").strip()
            model_target = gateway_models[0] if gateway_models else (gateway_model or "auto")
            provider = AIGatewayProvider(api_key=gateway_key, model=model_target)
            configured.append(provider)

        if not configured:
            raise RuntimeError(
                "No online AI API key found. Set OPENAI_API_KEY, GEMINI_API_KEY, or ENABLE_AI_GATEWAY=true with AI_GATEWAY_API_KEY."
            )

        router = OnlineRouterProvider(configured)
        self.providers = configured
        self.active_provider = router
        logger.info(
            "Initialized online router with %d provider(s): %s",
            len(configured),
            ", ".join(getattr(p, "name", p.__class__.__name__) for p in configured),
        )
        return self

    async def shutdown(self) -> None:
        if isinstance(self.active_provider, OnlineRouterProvider):
            await self.active_provider.shutdown()
            return
        for provider in self.providers:
            shutdown_fn = getattr(provider, "shutdown", None)
            if callable(shutdown_fn):
                await shutdown_fn()
