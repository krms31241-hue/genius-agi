"""
Provider Manager
Genius AGI

Central AI provider orchestration layer for online providers.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

from .provider_base import (
    ProviderBase,
    ProviderError,
    ProviderResponse,
)

logger = logging.getLogger(__name__)


@dataclass
class ProviderStatus:
    """Runtime provider status."""

    name: str
    priority: int = 100
    healthy: bool = True
    failures: int = 0
    successes: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


class ProviderManager:
    """Main provider orchestrator."""

    def __init__(self) -> None:
        self.providers: dict[str, ProviderBase] = {}
        self.priority: list[str] = []
        self.status: dict[str, ProviderStatus] = {}
        self.lock = asyncio.Lock()

    def _rebuild_priority(self) -> None:
        ordered = sorted(
            self.providers.keys(),
            key=lambda n: (
                self.status[n].priority if n in self.status else 100,
                n,
            ),
        )
        self.priority = ordered

    async def register(
        self,
        name: str,
        provider: ProviderBase,
        priority: int = 100,
    ) -> None:
        """Register provider with proper priority ordering."""
        async with self.lock:
            self.providers[name] = provider
            self.status[name] = ProviderStatus(
                name=name,
                priority=priority,
            )
            self._rebuild_priority()

    def get(self, name: str) -> ProviderBase:
        """Get provider by name."""
        return self.providers[name]

    async def unregister(self, name: str) -> None:
        """Remove provider safely."""
        async with self.lock:
            provider = self.providers.pop(name, None)
            if provider is not None:
                await provider.close()
            self.status.pop(name, None)
            self._rebuild_priority()

    async def shutdown(self) -> None:
        """Close all providers."""
        for name, provider in list(self.providers.items()):
            try:
                await provider.close()
            except Exception:
                logger.exception("Provider shutdown failed for %s", name)

    async def generate(
        self,
        prompt: str,
        *,
        provider: str | None = None,
        **kwargs: Any,
    ) -> ProviderResponse:
        """Generate with automatic fallback across online providers."""
        errors: list[str] = []

        if provider:
            target = self.providers.get(provider)
            if target is not None:
                try:
                    result = await target.generate(prompt, **kwargs)
                    st = self.status.get(provider)
                    if st:
                        st.successes += 1
                        st.healthy = True
                    return result
                except Exception as exc:
                    st = self.status.get(provider)
                    if st:
                        st.failures += 1
                        st.healthy = False
                    errors.append(f"{provider}: {exc}")
                    logger.warning("Selected provider %s failed: %s", provider, exc)

        # First pass: healthy providers; second pass: retry unhealthy ones if all skipped
        candidates = [n for n in self.priority if n != provider]
        healthy_candidates = [
            n for n in candidates if self.status.get(n, ProviderStatus(n)).healthy
        ]
        ordered_candidates = healthy_candidates or candidates

        for name in ordered_candidates:
            target = self.providers.get(name)
            if target is None:
                continue
            st = self.status.get(name)
            try:
                result = await target.generate(prompt, **kwargs)
                if st:
                    st.successes += 1
                    st.healthy = True
                return result
            except Exception as exc:
                if st:
                    st.failures += 1
                    st.healthy = False
                errors.append(f"{name}: {exc}")
                logger.warning("Provider %s failed: %s", name, exc)

        raise ProviderError("All providers failed: " + " | ".join(errors))

    async def generate_stream(
        self,
        prompt: str,
        *,
        provider: str | None = None,
        **kwargs: Any,
    ):
        """Streaming generation with fallback across online providers."""
        errors: list[str] = []

        if provider:
            target = self.providers.get(provider)
            if target is not None:
                try:
                    async for chunk in target.generate_stream(prompt, **kwargs):
                        yield chunk
                    st = self.status.get(provider)
                    if st:
                        st.successes += 1
                        st.healthy = True
                    return
                except Exception as exc:
                    st = self.status.get(provider)
                    if st:
                        st.failures += 1
                        st.healthy = False
                    errors.append(f"{provider}: {exc}")
                    logger.warning("Streaming provider %s failed: %s", provider, exc)

        candidates = [n for n in self.priority if n != provider]
        healthy_candidates = [
            n for n in candidates if self.status.get(n, ProviderStatus(n)).healthy
        ]
        ordered_candidates = healthy_candidates or candidates

        for name in ordered_candidates:
            target = self.providers.get(name)
            if target is None:
                continue
            st = self.status.get(name)
            try:
                async for chunk in target.generate_stream(prompt, **kwargs):
                    yield chunk
                if st:
                    st.successes += 1
                    st.healthy = True
                return
            except Exception as exc:
                if st:
                    st.failures += 1
                    st.healthy = False
                errors.append(f"{name}: {exc}")
                logger.warning("Streaming provider %s failed: %s", name, exc)

        raise ProviderError("All streaming providers failed: " + " | ".join(errors))

    async def health(self) -> dict[str, bool]:
        """Check providers health."""
        result: dict[str, bool] = {}
        for name, provider in self.providers.items():
            try:
                await provider.get_model_info()
                result[name] = True
                if name in self.status:
                    self.status[name].healthy = True
            except Exception:
                result[name] = False
                if name in self.status:
                    self.status[name].healthy = False
        return result

    def provider_count(self) -> int:
        """Return number of providers."""
        return len(self.providers)

    def list_providers(self) -> list[str]:
        """Return providers names."""
        return list(self.providers.keys())


__all__ = [
    "ProviderManager",
    "ProviderStatus",
]
