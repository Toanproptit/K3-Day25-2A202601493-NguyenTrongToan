from __future__ import annotations

import logging
from dataclasses import dataclass

from reliability_lab.cache import ResponseCache, SharedRedisCache
from reliability_lab.circuit_breaker import CircuitBreaker, CircuitOpenError
from reliability_lab.providers import FakeLLMProvider, ProviderError, ProviderResponse

LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class GatewayResponse:
    text: str
    route: str
    provider: str | None
    cache_hit: bool
    latency_ms: float
    estimated_cost: float
    error: str | None = None


class ReliabilityGateway:
    """Routes requests through cache, circuit breakers, and fallback providers."""

    def __init__(
        self,
        providers: list[FakeLLMProvider],
        breakers: dict[str, CircuitBreaker],
        cache: ResponseCache | SharedRedisCache | None = None,
    ):
        self.providers = providers
        self.breakers = breakers
        self.cache = cache

    def complete(self, prompt: str) -> GatewayResponse:
        """Return a reliable response or a static fallback."""
        if self.cache is not None:
            try:
                cached_text, score = self.cache.get(prompt)
            except Exception as exc:  # noqa: BLE001
                # Cache failure is fail-open: provider traffic can continue.
                LOGGER.debug("Cache read failed: %s", exc)
                cached_text, score = None, 0.0
            if cached_text is not None:
                return GatewayResponse(
                    text=cached_text,
                    route=f"cache_hit:{score:.2f}",
                    provider=None,
                    cache_hit=True,
                    latency_ms=0.0,
                    estimated_cost=0.0,
                )

        last_error: str | None = None
        for index, provider in enumerate(self.providers):
            breaker = self.breakers[provider.name]
            try:
                response: ProviderResponse = breaker.call(provider.complete, prompt)
            except (ProviderError, CircuitOpenError) as exc:
                last_error = str(exc) or exc.__class__.__name__
                continue

            if self.cache is not None:
                try:
                    self.cache.set(prompt, response.text, {"provider": provider.name})
                except Exception as exc:  # noqa: BLE001
                    # Do not discard a good provider response if persistence fails.
                    LOGGER.debug("Cache write failed: %s", exc)

            return GatewayResponse(
                text=response.text,
                route="primary" if index == 0 else "fallback",
                provider=response.provider,
                cache_hit=False,
                latency_ms=response.latency_ms,
                estimated_cost=response.estimated_cost,
            )

        return GatewayResponse(
            text="The service is temporarily degraded. Please try again soon.",
            route="static_fallback",
            provider=None,
            cache_hit=False,
            latency_ms=0.0,
            estimated_cost=0.0,
            error=last_error or "all providers unavailable",
        )
