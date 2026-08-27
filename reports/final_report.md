# Day 25 Reliability Engineering Final Report

## 1. Architecture summary

The gateway checks the privacy-aware semantic cache first. A miss is sent through a per-provider circuit breaker and the ordered provider chain. If every provider is unavailable, the gateway returns a deterministic static degraded response.

~~~text
User request
    |
    v
[ReliabilityGateway] -- cache hit --> cached response
    | cache miss
    v
[CircuitBreaker: primary] --> Primary provider
    | failure or OPEN
    v
[CircuitBreaker: backup]  --> Backup provider
    | failure or OPEN
    v
[Static fallback message]
~~~

## 2. Configuration

| Setting | Value | Reason |
|---|---:|---|
| failure_threshold | 3 | Open after a short consecutive-failure window to stop retry storms. |
| reset_timeout_seconds | 2.0 | Give the provider time to recover before one half-open probe. |
| success_threshold | 1 | Require this many successful probes before closing. |
| cache backend | memory | In-memory is deterministic for the local lab; Redis is available for shared deployment. |
| cache TTL | 300s | Bound staleness while allowing repeated FAQ/policy queries to avoid provider work. |
| similarity_threshold | 0.92 | Conservative threshold combined with date/number false-hit detection. |
| load_test requests | 100 per scenario | Enough repetitions to exercise cache hits and breaker transitions. |

## 3. SLO definitions

| SLI | SLO target | Actual value | Met? |
|---|---|---:|---|
| Availability | >= 99% | 0.9900 | yes |
| Latency P95 | < 2500 ms | 317.60 ms | yes |
| Fallback success rate | >= 95% | 0.9508 | yes |
| Cache hit rate | >= 10% | 0.5933 | yes |
| Recovery time | < 5000 ms | 2231.84 ms | yes |

## 4. Metrics

Source: reports/metrics.json.

| Metric | Value |
|---|---:|
| total_requests | 300 |
| successful_requests | 297 |
| failed_requests | 3 |
| availability | 0.99 |
| error_rate | 0.01 |
| latency_p50_ms | 240.33 |
| latency_p95_ms | 317.6 |
| latency_p99_ms | 320.05 |
| fallback_success_rate | 0.9508 |
| cache_hit_rate | 0.5933 |
| estimated_cost | 0.057436 |
| estimated_cost_saved | 0.178 |
| circuit_open_count | 7 |
| recovery_time_ms | 2231.84 |

## 5. Cache comparison

| Metric | Without cache | With cache | Delta (with - without) |
|---|---:|---:|---:|
| latency_p50_ms | 217.29 | 216.42 | -0.87 |
| latency_p95_ms | 237.31 | 238.56 | 1.25 |
| estimated_cost | 0.06184 | 0.02458 | -0.03726 |
| cache_hit_rate | 0.0 | 0.63 | 0.63 |

## 6. Redis shared cache

An in-memory cache is local to one process, so another gateway instance cannot reuse its entries. SharedRedisCache stores the normalized query and response in a Redis hash under a deterministic prefix and applies EXPIRE, allowing multiple gateway instances to share state with automatic TTL cleanup.

### Evidence of shared state

The repository includes test_shared_state_across_instances: instance 1 writes shared query and instance 2 reads shared response using the same Redis prefix.

~~~text
c1.set('shared query', 'shared response')
c2.get('shared query') -> ('shared response', 1.0)
~~~

### Redis CLI output

~~~bash
docker compose up -d
docker compose exec redis redis-cli KEYS 'rl:cache:*'
~~~

Redis tests are environment-dependent and run automatically when the Redis daemon is available on localhost:6379. The current run environment did not have Docker Desktop/Redis running, so those tests were skipped.

## 7. Chaos scenarios

| Scenario | Expected behavior | Observed behavior | Pass/Fail |
|---|---|---|---|
| primary_timeout_100 | Primary opens and traffic succeeds through backup. | availability=0.98, cache_hit_rate=0.65, fallback_success_rate=0.9429, circuit_open_count=5 | pass |
| primary_flaky_50 | Intermittent primary failures trigger fallback/circuit protection. | availability=0.99, cache_hit_rate=0.57, fallback_success_rate=0.9615, circuit_open_count=2 | pass |
| all_healthy | Primary serves traffic without provider failures or circuit opens. | availability=1.0, cache_hit_rate=0.56, fallback_success_rate=0.0, circuit_open_count=0 | pass |

## 8. Failure analysis

The semantic cache currently performs a linear scan in Redis for similarity lookup. That is correct and safe for this lab, but latency and Redis load will grow with cache cardinality. Before production, use an indexed vector/search structure or bounded namespaces, and add cache-level observability for evictions, false-hit rejects, and backend errors.

## 9. Next steps

1. Run the Redis-backed suite and capture KEYS/TTL evidence in the deployment environment.
2. Add concurrency/load testing and separate latency measurements for cache reads, provider calls, and fallback transitions.
3. Persist circuit state or coordinate probes across gateway instances to prevent duplicate half-open probes.
