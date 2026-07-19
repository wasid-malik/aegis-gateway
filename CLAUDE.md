# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project status

**Phase 1 (MCP Tool Services) is complete** — all 4 tool services built, tested, and verified
end-to-end via Docker Compose:
- `services/github_tool` — the reference implementation every tool service's shape follows (see
  "Repository layout & conventions" below).
- `services/sql_tool` — demonstrates defense-in-depth for a tool that executes arbitrary
  caller-supplied input (app-level `sqlparse` validation + a separate least-privilege Postgres
  role, `sql_tool_readonly`, that only has `SELECT` granted — verified live that Postgres itself
  refuses a `DELETE` from that role even bypassing app validation).
- `services/search_tool` — demonstrates distinguishing upstream rate-limiting from generic upstream
  failure: HTTP 429 from the Tavily search API maps to `grpc.StatusCode.RESOURCE_EXHAUSTED` (not
  `UNAVAILABLE`), with a `google.rpc.RetryInfo` detail alongside the `ErrorInfo` pattern every tool
  uses.
- `services/slack_tool` — the only side-effecting (write) tool; demonstrates a race-safe
  idempotency mechanism (`idempotency_record` table, keyed by a caller-supplied
  `idempotency_key`, claimed via a DB unique-constraint INSERT) so a retried `PostMessage` call
  never double-posts. Verified live: retrying with the same key returns the identical Slack
  message `ts` with `deduplicated=true` and no second message is posted; a genuine failure
  correctly releases its claim so the same key is safely retryable afterward (confirmed via the
  real `tool_call_log`/`idempotency_record` rows after a real `missing_scope` failure during
  setup, not just in mocked tests).

Phases 2-7 are not started.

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

## Repository layout & conventions

```
proto/                   # shared .proto contracts (source of truth)
scripts/gen_proto.sh      # regenerates gRPC stubs into each service's src/<name>/generated/ (gitignored, never committed)
services/<name>/          # one MCP tool service, uv-managed, own pyproject.toml/uv.lock/Dockerfile
docker-compose.yml        # root-level; build context is the repo root so services can COPY proto/
```

Established by `services/github_tool` — replicate this shape for every new MCP tool service rather
than re-deriving it:

- `uv init --package` per service; deps via `uv add` (grpcio, grpcio-tools, grpcio-status,
  sqlalchemy[asyncio], asyncpg, aiosqlite, alembic, httpx, pydantic-settings; dev: pytest,
  pytest-asyncio, respx).
- `src/<name>/__init__.py` inserts `generated/` onto `sys.path` — required because protoc's
  generated code does `from common import common_pb2` (a top-level import), so `generated/` itself
  must be importable, not `<name>.generated`.
- Layered internal structure: `config.py` (env-driven settings) → `db.py` (async engine/session
  factory) → `models.py` (this service's own Postgres schema, e.g. `ToolCallLog`) →
  `exceptions.py` (typed error hierarchy, gRPC-agnostic) → `<name>_client.py` (the only code that
  talks to the external dependency) → `service.py` (the gRPC servicer: validation, orchestration,
  structured errors, logging every call) → `server.py` (composition root, wires it all together).
- `grpc.aio.ServicerContext` has no `abort_with_status` (only the sync API does) — rich
  `google.rpc.Status` + `ErrorInfo` errors require manually building the `Status` proto and passing
  it as `trailing_metadata=(("grpc-status-details-bin", serialized),)` to `context.abort()`. Copy
  `service.py`'s `_abort()` helper as-is rather than re-deriving this.
- Alembic migrations: use `server_default=func.now()`, not `sa.text('(CURRENT_TIMESTAMP)')` — the
  latter is SQLite-specific DDL text that autogenerate silently captures if the migration is
  generated against a SQLite DB; it breaks on Postgres.
- Tests require no Docker: mock the external dependency (`respx` for HTTP), use an in-memory
  SQLite engine with `poolclass=StaticPool` (required — without it, every new connection sees an
  empty DB) instead of Postgres. `asyncio_mode = "auto"` is set in each service's `pyproject.toml`.
- Docker build context is the **repo root**, not the service directory, specifically so each
  service's Dockerfile can `COPY proto/` and regenerate stubs at build time the same way
  `scripts/gen_proto.sh` does locally.

## Commands

All commands below run from `services/<name>/` unless noted, using that service's own uv-managed venv.

- Install deps / sync venv: `uv sync`
- Run tests (no Docker needed): `uv run pytest` (`-v` for verbose, `-k <name>` to filter)
- Regenerate gRPC stubs from `proto/` (run from repo root): `./scripts/gen_proto.sh <service_name>`
  (e.g. `./scripts/gen_proto.sh github_tool`) — never hand-edit or commit `generated/`
- Create a new Alembic migration: `uv run alembic revision --autogenerate -m "<message>"` — check
  the generated `server_default`/type mapping before committing (see conventions above)
- Apply migrations directly: `uv run alembic upgrade head` (the container's `entrypoint.sh` already
  does this automatically on startup)
- Run the full stack (from repo root): `docker compose up --build`
- Run one service's stack: `docker compose up --build <service_name> <service_name>_db`
- Tail a service's logs: `docker compose logs <service_name> --tail 40`
- Query a service's own Postgres: `docker compose exec <service_name>_db psql -U <service_name> -d <service_name>`

Each service needs its own `.env` (copy from `.env.example`) with real credentials for its external
dependency before `docker compose up` will work end-to-end — check that service's `.env.example`
for which vars are required. Load testing (Locust) isn't set up yet — add real commands here once
it is.