# Krikbuzz Live - System Architecture
## Technology Stack
- Frontend: HTML, CSS, JavaScript, PWA
- Backend: Python FastAPI
- Database: SQLite WAL
- Real-time: WebSockets
- Scaling: Redis Pub/Sub
- AI: Gemini integration
- Deployment: Railway
## Data Model
| Table | Purpose |
|---|---|
| users | Authentication and roles |
| balls | Sequenced deliveries and score snapshots |
| predictions | Over predictions and points |
| chat | Fan messages |
| chat_attempts | Rate limiting |
| event_log | Durable event delivery |
| ai_jobs | Background AI processing |
| ai_style_cache | Cached AI selections |
| push_subscriptions | Browser notifications |
| push_test_attempts | Test alert rate limiting |
| settings | Persistent application settings |
## Deployment Trade-offs
Railway uses a single application instance.
SQLite simplifies deployment but limits distributed writes.
Docker Compose supports two API processes with Redis.
PostgreSQL is the planned upgrade for multi-host scaling.
## Architecture

```text
    Fan browsers / mobile PWA
              │ HTTP + WebSockets
         Nginx gateway
         ┌────┴────┐
      API A      API B ── Redis Pub/Sub wake signals
         │        │           │
         └────┬───┴───────────┘
   Shared SQLite WAL (one host)
   users | balls | predictions | chat | event_log
                 │
      leased background AI jobs
           ├─ LLM selects verified commentary/summary
           └─ wicket Web Push (asynchronous)
```

### Why missed balls cannot disappear

A delivery is committed with a monotonically increasing sequence, score snapshot, prediction scoring and outbox event in one transaction. Each gateway tails the durable outbox in event-ID order. Redis is a wake-up signal; if Pub/Sub loses a message, a periodic 150 ms poll repairs the gap. The WebSocket reads the persisted sequence snapshot and registers its live queue under the same local lock. The sender only forwards sequence numbers greater than last sent, so replay precedes live balls without duplicates. Slow clients are disconnected and rejoin with `since`.

### Why there are no double predictions or duplicate simulator balls

Every read/check/write is inside a SQLite BEGIN IMMEDIATE transaction, serializing across replicas. A unique composite key ensures one prediction per user/innings/over. The first delivery including extras locks the over. Each simulator checks the last committed timestamp under the same writer lock, so only one process wins the next automatic ball. The next over's runs determine 10/3/0 points. An incomplete final over is scored on its actual runs and unstarted predictions are cancelled.

### How we ground AI

The model receives actual ball data and verified candidate sentences. It can choose a valid key or refuse; it cannot supply a fabricated statistic. In free mode, a leased background batch learns missing styles from a bounded recent history and caches the validated selection in SQLite; subsequent balls render that style without a provider request. In per_ball mode, a durable job is leased by one of the workers. Both operate outside the network-critical feed path. Ball and summary patches use their original sequence; no fake ball is emitted. Q&A is backed by exact persisted scorecard facts and rejects unsupported questions. It uses whole-question intent templates (not substring keywords) for supported current-innings questions; other fixtures, dates, named-player statistics and unrelated questions are refused rather than silently substituting the live score. The LLM moderates user messages when available. In an outage, the narrow local safety allowlist permits only clearly harmless sporting phrases; unknown content fails closed with 503, and known abuse is rejected with 422. If quota is exhausted, normal ball delivery is unaffected, with cached AI styles or deterministic commentary.

### What happens at 100,000 fans

Open sockets, memory for per-fan queues, outbound bandwidth and single-host database contention are the likely bottlenecks. Replace SQLite with shared PostgreSQL, place multiple horizontally scaled WebSocket gateways behind a load balancer, elect one writer, use Redis Streams or a distributed durable event log, and apply backpressure/sharding. Measure p95/p99 fan-out and reconnect latency, backlog, database lock time, provider quota, and moderation errors. Do not claim the local 50-client result proves 100,000 concurrent fans.

