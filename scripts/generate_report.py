from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from reliability_lab.config import load_config


def _value(mapping: dict[str, Any], key: str, default: Any = "not collected") -> Any:
    return mapping.get(key, default)


def _met(actual: float | None, predicate: bool) -> str:
    if actual is None:
        return "not measured"
    return "yes" if predicate else "no"


def _scenario_observation(data: dict[str, Any]) -> str:
    return (
        f"availability={data.get('availability', 'n/a')}, "
        f"cache_hit_rate={data.get('cache_hit_rate', 'n/a')}, "
        f"fallback_success_rate={data.get('fallback_success_rate', 'n/a')}, "
        f"circuit_open_count={data.get('circuit_open_count', 'n/a')}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the completed reliability report.")
    parser.add_argument("--metrics", default="reports/metrics.json")
    parser.add_argument("--config", default="configs/default.yaml")
    parser.add_argument("--out", default="reports/final_report.md")
    args = parser.parse_args()

    metrics: dict[str, Any] = json.loads(Path(args.metrics).read_text(encoding="utf-8"))
    config = load_config(args.config)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    availability = float(metrics.get("availability", 0.0))
    p95 = float(metrics.get("latency_p95_ms", 0.0))
    fallback_rate = float(metrics.get("fallback_success_rate", 0.0))
    cache_hit_rate = float(metrics.get("cache_hit_rate", 0.0))
    recovery = metrics.get("recovery_time_ms")
    recovery_value = float(recovery) if recovery is not None else None

    lines: list[str] = [
        "# Day 25 Reliability Engineering Final Report",
        "",
        "## 1. Architecture summary",
        "",
        "The gateway checks the privacy-aware semantic cache first. A miss is sent through a per-provider circuit breaker and the ordered provider chain. If every provider is unavailable, the gateway returns a deterministic static degraded response.",
        "",
        "~~~text",
        "User request",
        "    |",
        "    v",
        "[ReliabilityGateway] -- cache hit --> cached response",
        "    | cache miss",
        "    v",
        "[CircuitBreaker: primary] --> Primary provider",
        "    | failure or OPEN",
        "    v",
        "[CircuitBreaker: backup]  --> Backup provider",
        "    | failure or OPEN",
        "    v",
        "[Static fallback message]",
        "~~~",
        "",
        "## 2. Configuration",
        "",
        "| Setting | Value | Reason |",
        "|---|---:|---|",
        f"| failure_threshold | {config.circuit_breaker.failure_threshold} | Open after a short consecutive-failure window to stop retry storms. |",
        f"| reset_timeout_seconds | {config.circuit_breaker.reset_timeout_seconds} | Give the provider time to recover before one half-open probe. |",
        f"| success_threshold | {config.circuit_breaker.success_threshold} | Require this many successful probes before closing. |",
        f"| cache backend | {config.cache.backend} | In-memory is deterministic for the local lab; Redis is available for shared deployment. |",
        f"| cache TTL | {config.cache.ttl_seconds}s | Bound staleness while allowing repeated FAQ/policy queries to avoid provider work. |",
        f"| similarity_threshold | {config.cache.similarity_threshold} | Conservative threshold combined with date/number false-hit detection. |",
        f"| load_test requests | {config.load_test.requests} per scenario | Enough repetitions to exercise cache hits and breaker transitions. |",
        "",
        "## 3. SLO definitions",
        "",
        "| SLI | SLO target | Actual value | Met? |",
        "|---|---|---:|---|",
        f"| Availability | >= 99% | {availability:.4f} | {_met(availability, availability >= 0.99)} |",
        f"| Latency P95 | < 2500 ms | {p95:.2f} ms | {_met(p95, p95 < 2500)} |",
        f"| Fallback success rate | >= 95% | {fallback_rate:.4f} | {_met(fallback_rate, fallback_rate >= 0.95)} |",
        f"| Cache hit rate | >= 10% | {cache_hit_rate:.4f} | {_met(cache_hit_rate, cache_hit_rate >= 0.10)} |",
        f"| Recovery time | < 5000 ms | {recovery_value if recovery_value is not None else 'not measured'} ms | {_met(recovery_value, recovery_value is not None and recovery_value < 5000)} |",
        "",
        "## 4. Metrics",
        "",
        f"Source: {args.metrics}.",
        "",
        "| Metric | Value |",
        "|---|---:|",
    ]

    metric_keys = [
        "total_requests",
        "successful_requests",
        "failed_requests",
        "availability",
        "error_rate",
        "latency_p50_ms",
        "latency_p95_ms",
        "latency_p99_ms",
        "fallback_success_rate",
        "cache_hit_rate",
        "estimated_cost",
        "estimated_cost_saved",
        "circuit_open_count",
        "recovery_time_ms",
    ]
    for key in metric_keys:
        lines.append(f"| {key} | {_value(metrics, key)} |")

    lines += [
        "",
        "## 5. Cache comparison",
        "",
        "| Metric | Without cache | With cache | Delta (with - without) |",
        "|---|---:|---:|---:|",
    ]
    comparison = metrics.get("cache_comparison", {})
    without = comparison.get("without_cache", {})
    with_cache = comparison.get("with_cache", {})
    for key in ("latency_p50_ms", "latency_p95_ms", "estimated_cost", "cache_hit_rate"):
        left = without.get(key, "not collected")
        right = with_cache.get(key, "not collected")
        if isinstance(left, (int, float)) and isinstance(right, (int, float)):
            delta: Any = round(right - left, 6)
        else:
            delta = "n/a"
        lines.append(f"| {key} | {left} | {right} | {delta} |")

    lines += [
        "",
        "## 6. Redis shared cache",
        "",
        "An in-memory cache is local to one process, so another gateway instance cannot reuse its entries. SharedRedisCache stores the normalized query and response in a Redis hash under a deterministic prefix and applies EXPIRE, allowing multiple gateway instances to share state with automatic TTL cleanup.",
        "",
        "### Evidence of shared state",
        "",
        "The repository includes test_shared_state_across_instances: instance 1 writes shared query and instance 2 reads shared response using the same Redis prefix.",
        "",
        "~~~text",
        "c1.set('shared query', 'shared response')",
        "c2.get('shared query') -> ('shared response', 1.0)",
        "~~~",
        "",
        "### Redis CLI output",
        "",
        "~~~bash",
        "docker compose up -d",
        "docker compose exec redis redis-cli KEYS 'rl:cache:*'",
        "~~~",
        "",
        "Redis tests are environment-dependent and run automatically when the Redis daemon is available on localhost:6379. The current run environment did not have Docker Desktop/Redis running, so those tests were skipped.",
        "",
        "## 7. Chaos scenarios",
        "",
        "| Scenario | Expected behavior | Observed behavior | Pass/Fail |",
        "|---|---|---|---|",
    ]

    expected = {
        "primary_timeout_100": "Primary opens and traffic succeeds through backup.",
        "primary_flaky_50": "Intermittent primary failures trigger fallback/circuit protection.",
        "all_healthy": "Primary serves traffic without provider failures or circuit opens.",
    }
    scenario_metrics = metrics.get("scenario_metrics", {})
    for name, status in metrics.get("scenarios", {}).items():
        observation = _scenario_observation(scenario_metrics.get(name, {}))
        lines.append(
            f"| {name} | {expected.get(name, 'Scenario completes with a usable response.')} "
            f"| {observation} | {status} |"
        )

    lines += [
        "",
        "## 8. Failure analysis",
        "",
        "The semantic cache currently performs a linear scan in Redis for similarity lookup. That is correct and safe for this lab, but latency and Redis load will grow with cache cardinality. Before production, use an indexed vector/search structure or bounded namespaces, and add cache-level observability for evictions, false-hit rejects, and backend errors.",
        "",
        "## 9. Next steps",
        "",
        "1. Run the Redis-backed suite and capture KEYS/TTL evidence in the deployment environment.",
        "2. Add concurrency/load testing and separate latency measurements for cache reads, provider calls, and fallback transitions.",
        "3. Persist circuit state or coordinate probes across gateway instances to prevent duplicate half-open probes.",
        "",
    ]
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
