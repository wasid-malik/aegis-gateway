# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project status

This repository is currently empty — no code has been written yet. The only artifact is the
Business Requirements Document (BRD) this file is derived from
(`~/Downloads/MCP-Gateway-Multi-Agent-Orchestration-BRD_1.md`). This CLAUDE.md exists to capture
the intended architecture and constraints *before* implementation starts, so the first services
built are consistent with the overall design. Update this file as real code, build tooling, and
tests land — replace the "Commands" section below with actual verified commands as soon as they exist.

## What this project is

Aegis Gateway is an **MCP (Model Context Protocol) gateway and multi-agent orchestration platform**:
a system that lets AI agents securely, reliably, and observably call external tools at scale.

Explicitly stated in the BRD: this is a **portfolio/learning project for FAANG SDE2-level system
design**, not a product. It is deliberately over-engineered relative to what the AI use case alone
would need — the AI/agent scenario is the concrete vehicle for practicing distributed-systems
patterns (rate limiting, async processing, fault tolerance, microservice boundaries, observability).
When making design or implementation decisions, prefer the choice that best demonstrates/teaches the
underlying pattern over the choice that's fastest to ship — this is a stated project goal, not scope
creep to push back on.

Non-goals (also explicit in the BRD): no billing, no multi-tenancy hardening, no GA-level SLAs, no
mobile/web frontend polish, no infra-cost optimization.

## Architecture

### Service topology

Traffic flow: `Client → API Gateway (FastAPI, REST) → Orchestrator → Worker Pool → MCP Tool Services`,
with `Kafka` fanning task/tool events out to independent observability and audit consumers, and a
`Saga Coordinator` handling multi-step compensation.

| Service | Role | Owns (own Postgres schema unless noted) |
|---|---|---|
| API Gateway (FastAPI) | Edge service: JWT auth, Redis-backed rate limiting, REST↔gRPC translation | Rate limit counters, JWT session state (Redis) |
| Orchestrator (LangGraph) | Agent planning/execution, stateful multi-step workflows, checkpointing | Agent conversation state, task plans (`AgentTask`) |
| Worker Pool | Executes dispatched tasks, retries, idempotency | Task execution records, retry counts (`TaskExecution`) |
| MCP Tool Services (GitHub, web search, SQL, Slack, ...) | One independent service per tool, each with its own gRPC contract | Tool-specific data/cache (`ToolCallLog`) — each tool gets its own schema |
| Saga Coordinator | Orchestration-based Saga: compensating transactions across multi-step workflows | Saga state log (`SagaLog`) |

### Hard architectural constraint

**No service ever reads another service's database directly.** All cross-service access goes
through explicit gRPC contracts (`.proto` files), even when it would be more convenient to query
another service's Postgres schema directly. This is a deliberate discipline constraint from the BRD,
not an oversight — do not "optimize" it away.

### Communication patterns — two different queues, not redundant

- **gRPC**: all synchronous internal service-to-service calls (Gateway → Orchestrator → Worker Pool
  → MCP Tool Services). The client-facing edge API stays REST/JSON via FastAPI.
- **RabbitMQ**: task *dispatch* only (Orchestrator → Worker Pool). One consumer processes one message;
  this is where per-message ack/nack, retry, and dead-lettering live.
- **Kafka**: the *event bus* for facts that already happened (`task.created`, `task.completed`,
  `task.failed`, `tool.invoked`), consumed independently by observability and audit/analytics
  consumers who can each replay at their own pace without coupling to the producer.

Do not collapse RabbitMQ and Kafka into "just use one queue" — the distinction between a broker
(command/dispatch) and a distributed log (event/fan-out) is a deliberate teaching point.

### Resilience patterns (build custom first)

- **Circuit breaker**: implement the closed → open → half-open state machine by hand before
  considering a library (`pybreaker` is an optional later swap, not the starting point).
- **Distributed locking**: Redis Redlock, including deliberately testing its known failure modes
  (clock drift, crash-while-holding-lock per Kleppmann's critique).
- **Retries**: backoff + dead-letter after N attempts, using RabbitMQ's native dead-letter exchange
  mechanism.
- Failure in any one downstream/dependency must not cascade to unrelated services — this is a
  correctness requirement to test for, not just an aspiration.

### Observability

- Metrics: Prometheus + Grafana, golden signals (latency/traffic/errors/saturation) per service, not
  just at the gateway.
- Tracing: OpenTelemetry + Jaeger, with a correlation ID propagated end-to-end across every service
  a request touches (FR9 — every request must be traceable this way).

## Technology stack

| Layer | Choice |
|---|---|
| Language | Python 3.12, all services |
| API Gateway framework | FastAPI |
| Inter-service sync RPC | gRPC (`grpcio` + Protocol Buffers) |
| Task dispatch | RabbitMQ |
| Event bus | Kafka |
| Agent orchestration | LangGraph + LangChain |
| Primary datastore | PostgreSQL, one schema per owning service |
| Cache / rate limiting / locks | Redis (token bucket counters, Redlock) |
| Service discovery | Consul |
| Auth | JWT (`python-jose`), refresh + revocation list in Redis |
| Metrics | Prometheus + Grafana |
| Tracing | OpenTelemetry + Jaeger |
| Containerization | Docker + Docker Compose (Kubernetes is an optional stretch goal only) |
| Load testing | Locust |

## Build order (phased delivery)

Build in this order — later phases assume earlier ones exist and are demoable independently:

1. **MCP Tool Services** — 3-4 independent tool services (GitHub, web search, SQL query, Slack),
   each with its own gRPC contract and datastore, schema validation, upstream timeout handling,
   structured errors, versioned contracts.
2. **API Gateway** — FastAPI + JWT auth + Redis rate limiting forwarding via gRPC. Compare
   token bucket vs sliding window vs fixed window; rate-limit counting must be atomic across
   multiple gateway instances (Redis Lua scripts).
3. **Agent Orchestrator** — LangGraph with Postgres checkpointing; must survive kill/restart
   mid-task and resume without re-running side effects.
4. **Async Task Queue** — RabbitMQ task dispatch (Orchestrator → Worker Pool) with per-message
   ack/nack; at-least-once delivery with idempotency (dedup table); must survive a worker crash
   mid-task with no loss and no silent duplication; includes dead-letter exchange + replay. Kafka
   event bus (`task.created`, `task.completed`, `task.failed`, `tool.invoked`) fans out independently
   to observability/audit consumers — build alongside, not as a substitute for RabbitMQ.
5. **Resilience Patterns** — custom circuit breaker + Redlock; explicit fallback strategy per
   dependency type; must demonstrate one dependency failing without cascading.
6. **Observability** — Prometheus/Grafana + OpenTelemetry/Jaeger across all services.
7. **Microservices Discipline** — Consul service discovery, Saga Coordinator, gRPC contract
   versioning across independently deployed services.

Each phase has a "depth checklist" in the source BRD — treat a phase as incomplete until every
checklist item can be explained from memory, not just implemented.

## Testing & validation approach

| Test type | Tool | Validates |
|---|---|---|
| Load test | Locust | Gateway throughput ceiling, p50/p99 latency (target: sub-50ms gateway overhead at 500 RPS) |
| Chaos test | Manual (`kill -9` on containers) | Worker crash recovery, zero task loss |
| Fault injection | Custom (force MCP tool to error/timeout) | Circuit breaker trip + fallback |
| Concurrency test | Custom (parallel agents on same task) | Distributed lock correctness |
| Trace validation | Jaeger UI | End-to-end correlation ID propagation |
| Dual-broker fault test | Manual (kill RabbitMQ or Kafka independently) | Task dispatch and event publishing fail independently — a Kafka outage must not block task processing, and a RabbitMQ outage must not silently drop completion events already in flight |

## Commands

No build, lint, or test tooling exists yet. Once services are scaffolded, replace this section with
verified commands (e.g., how to run `docker compose up`, run a single service's tests, regenerate
gRPC stubs from `.proto` files, run Locust load tests). Do not guess at commands — confirm they work
before documenting them here.