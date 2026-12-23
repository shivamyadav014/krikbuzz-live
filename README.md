# Krikbuzz Live · full-stack match centre

India AI Open Round 2 project. Original mobile-first simulated cricket demo, always-live match ID `demo`, ordered WebSocket delivery, JWT roles, over predictions, chat, grounded AI, PWA and wicket Web Push.

## Live submission

- Live application and API: [Krikbuzz Live](https://krikbuzz-live-production-38baaa3d.up.railway.app/)
- [Health endpoint](https://krikbuzz-live-production-38baaa3d.up.railway.app/api/health)
- [GitHub repository](https://github.com/shivamyadav014/krikbuzz-live) and [CI](https://github.com/shivamyadav014/krikbuzz-live/actions)

Public 50-client test on 23 December 2026 (IST): all 50 clients received ball #464; maximum timestamp-to-receipt 932.8 ms, receipt spread 2.3 ms; reconnect replay recovered 3 missed balls in order. The live endpoint is a single Railway service with SQLite storage; the multi-instance Redis topology is tested in CI, not claimed as the live topology. AI provider quota and hosting trial limits still apply.

## Start here (Windows)

1. Extract the latest ZIP. Open the **krikbuzz-live** folder in VS Code.
2. In PowerShell:

```powershell
Copy-Item .env.example .env
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --port 8000 --workers 1
```

Open **http://localhost:8000**. The simulator runs without a user session. API docs: http://localhost:8000/docs.

For full local scaling, if Docker Desktop is running:

```powershell
Copy-Item .env.example .env  # only if .env doesn't already exist
docker compose up --build -d
docker compose ps
```

Open http://localhost:8000 (Nginx). Two independent backends listen at http://localhost:8001 and http://localhost:8002, with shared durable storage, Redis Pub/Sub and a single logically sequenced simulator. Do not run a separate Uvicorn server on port 8000 at the same time.

## Configure secrets and AI

Edit the **.env** file locally. Never commit it or paste a key into chat.

| Variable | Purpose |
|---|---|
| JWT_SECRET | Generate a unique 32+ character secret; `python -c "import secrets;print(secrets.token_urlsafe(48))"` |
| ADMIN_EMAIL, ADMIN_PASSWORD | Optional reserved admin account; 8+ character strong password |
| LLM_BASE_URL | OpenAI-compatible endpoint (example: `https://api.groq.com/openai/v1`) |
| LLM_API_KEY | Your own provider key |
| LLM_MODEL | A model your chosen provider currently offers |
| LLM_QUOTA_MODE | `free` (default): batched reusable styles; `per_ball`: fresh AI selection for every delivery, requires sufficient quota |
| VAPID_SUBJECT | Your administrative contact (e.g. `mailto:your-admin-email@example.com`), used for Web Push |
| BALL_INTERVAL | 2.7 seconds default; capped at 2.85 for the simulator |
| OVERS_PER_INNINGS | 5 by default; choose 20 before starting a fresh database if desired |
| REDIS_URL | Optional for a single instance; Docker Compose supplies it automatically |

No key is bundled. With a key, the default free mode batches representative actual balls and completed innings, asking the model to choose only from grounded style options. These choices are persisted in SQLite and reused for identical ball outcome categories (or compatible innings summary categories), with fresh names and numbers rendered from the current stored facts. The feed does not wait for the model. Source labels distinguish `llm` (fresh selection), `llm-cache` (cached AI-selected style), and `rules` (no AI selection). This is AI-assisted templating, not a fresh model invocation for every ball. Accurate rules-only commentary and Q&A remain available during outages. For strict fresh per-delivery AI, set `LLM_QUOTA_MODE=per_ball` and provision adequate provider capacity.

At a 2.7-second interval the demo generates about 32,000 balls per day. Free provider quotas vary; batching and persistent style reuse reduce demand, but do not guarantee continuous AI service. HTTP 429 respects retry/backoff; authentication/model errors and network failures also back off. Check `aiStatus` in GET /api/matches or admin diagnostics (no key exposed). If the provider cannot moderate chat, obvious abuse returns 422, a narrow harmless cricket vocabulary remains accepted, and other messages return 503 until AI is available. All attempts count toward the existing 5 per 10 seconds cap. A no-key demo follows the same restricted safety fallback. Push is disabled unless a VAPID subject and pywebpush are available; VAPID keys persist in the database.

After editing .env restart the service: `docker compose up -d --force-recreate api-a api-b gateway` or restart the local Uvicorn command. Admin signup is blocked; the startup process provisions admin from env. A fan signs up using email/name/password.

## Web Push and PWA

On HTTPS (or localhost) in a compatible browser, sign in and press **Wicket alerts**. Grant permission. When the server is configured, it registers a persistent browser subscription and uses Web Push (not merely an on-page toast), even when the match tab is closed. Press the button again to unsubscribe. Platform support depends on browser, OS, notification permissions and the push service. If background push is not configured, the UI clearly labels in-app alerts instead.

PWA service worker atomically precaches the static application shell, while localStorage retains the last scorecard and recent deliveries. The **Install app** control uses the browser install prompt when available and otherwise explains Add to Home Screen. Offline, the scorecard is labeled SAVED with its actual last-delivery timestamp; prediction submission is disabled and chat/Ask explain that a live connection is required. Reconnection resumes the sequence cursor. API/auth responses are never cached by the service worker. Increment the shell cache version in sw.js when changing frontend assets.

### Bonus evaluator demo (HTTPS)

1. **Push wicket notification:** sign in, select Wicket alerts and allow notifications. Expect **Push alerts on** (not merely In-app alerts on). Select **Test alert** and confirm the OS notification. It is explicitly labeled as a test; it sends only to your registered browser, is rate-limited to one attempt per 30 seconds, and never emits a fake ball. Close the match tab and wait for the simulator's next real wicket. Confirm the background notification and click it to reopen the match.
2. **Offline PWA:** visit the site once until the scorecard and service worker load, then use Install app or the browser's Add to Home Screen. Note the current delivery sequence and score. Disconnect the network and reopen/reload the site. The same saved score and batting/bowling tables must remain visible, with the timestamp and SAVED state. Reconnect and verify that live ball delivery resumes.
3. **Voice Ask:** use a speech-recognition-capable browser (e.g. supported Chrome/Edge versions), allow microphone access, press the mic button, and say “Who is the top scorer?”. The recognized question appears in the input and is submitted to the normal grounded Ask endpoint. A second tap stops listening; unsupported browsers or denied permission can use typed questions. Speech recognition may rely on the browser vendor's service.

`node scripts/test_bonus_ui.cjs` runs deterministic tests for the actual client and service-worker code with browser API mocks. Python tests cover real API auth/ownership, rate limiting and mock push sending. These tests are not evidence of physical device notifications, microphone permission or an actual installed PWA; perform the HTTPS demo above before claiming verified bonus credit.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Docker Redis integration:
```powershell
docker compose exec -e TEST_REDIS_URL=redis://redis:6379/0 api-a python -m unittest discover -s tests -v
```

The two-instance test uses real Redis when TEST_REDIS_URL is set and requires both gateway diagnostics to report connected. It otherwise tests the durable polling fallback. The GitHub Actions workflow starts an actual Redis service and runs all tests (workflow is included, not yet executed on GitHub). AI tests use a local mock provider; notification tests use a mock sender.

Latest environment result: **15 tests passed**, 50-client local broadcast 23.9 ms max, two independent gateway processes on shared SQLite 54.5 ms max (durable fallback, no real Redis process). No provider credential, Docker or Redis daemon was available in the development environment.

To test the real deployed server with 50 simultaneous passive fans, no admin credentials required:
```powershell
.\.venv\Scripts\python.exe scripts/check_live.py https://YOUR-LIVE-BACKEND
```

This test checks same-ball fan-out and reconnect replay, using synchronized server/client clocks for latency.

## Public deployment

**The existing ChatGPT Site is a browser-only interactive UI preview, not the Python API server. Do not submit it as the live backend link.**

Pick a host that supports always-running Docker, HTTPS/WebSockets and persistent storage. Cloud service accounts, billing/plan approval if necessary, and a real LLM key must be supplied by the user. The repository includes a Dockerfile, Railway configuration and single-host two-instance Docker Compose topology.

### Option A — Railway or similar PaaS (single app instance)

1. Extract the ZIP; clone the bundled Git history if you want the included commits (see below). Create a new GitHub repository and push it. Choose visibility according to the contest's sharing requirements (this submission repository is public).
2. Create a Docker web service from the repository; health path `/api/health`, container port environment `PORT`. A Railway config is included.
3. Attach a persistent volume at `/data`; set `DB_PATH=/data/krikbuzz.sqlite`. Configure JWT_SECRET, ADMIN_EMAIL, ADMIN_PASSWORD, LLM_API_KEY, LLM_BASE_URL, LLM_MODEL and VAPID_SUBJECT in the host's secret manager.
4. Generate a public HTTPS URL. Ensure no sleeping/idle suspension. Use one replica with the attached SQLite volume.
5. Open the public site, sign up, inspect the live score, test a prediction, chat, ask and notifications. Run the public load/replay script. Submit that verified URL and Git repository.

### Option B — one always-on VM or server (two instances, recommended for demonstrating G1)

Clone source, configure .env, run `docker compose up --build -d`. Terminate HTTPS at a trusted reverse proxy or managed ingress forwarding WebSocket traffic to port 8000. Keep Redis and the database volume private. Do not put SQLite WAL on a remote filesystem or distribute across different hosts. Use the two direct local ports only for diagnostics/test. Check real Redis health with `docker compose exec redis redis-cli ping`. Verify both replicas with admin-authenticated `GET /api/diagnostics`.

At 100,000 fans, migrate to PostgreSQL or similar shared database, distributed writer/transaction coordination and a durable streaming event log across hosts. This implementation demonstrates two replicas sharing one disk on one VM, not a multi-region production deployment.

## Git history and submission

The outer ZIP includes `Krikbuzz_Live.git.bundle`, a normal Git bundle with meaningful commits of the actual project.

To preserve the history:
```powershell
cd <folder-containing-extracted-bundle>
git clone Krikbuzz_Live.git.bundle krikbuzz-submission
cd krikbuzz-submission
git log --oneline
git remote remove origin
git remote add origin https://github.com/YOUR-USERNAME/YOUR-REPO.git
git push -u origin main
```

Create your GitHub repo first. Do not commit .env, the database, private VAPID key or access tokens. If the host/network requires authentication, use its official secure login flow. The repository has been pushed to the account linked in Live submission above.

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

## Contract

The required endpoints and WebSocket path are unchanged. Extra endpoints:
- GET /api/matches/demo/summary
- GET /api/push/key, POST /api/push/subscribe and /api/push/unsubscribe
- GET /api/diagnostics (admin only)

Over index zero-based in API, one-based in UI; innings number increases across loops to avoid collisions. Cricket simulation simplifies wides/no-balls to one extra, legal deliveries determine overs and run rate, chase ends when target reached. Fan prediction/chat and admin simulate require Bearer JWT.

## Files

- main.py: FastAPI, schema, auth, simulator, match statistics, predictions, fan chat, WebSocket.
- realtime.py: Redis Pub/Sub and durable outbox dispatch.
- ai.py: grounded AI selection and moderation.
- notifications.py: Web Push subscription validation, VAPID, sending, cleanup.
- frontend/: responsive application, PWA, voice and push.
- tests/: HTTP/WebSocket, scoring, AI/push mocks and distributed tests.
- compose.yaml and deploy/nginx.conf: two replicas and Redis.
- scripts/check_live.py: real deployment load/reconnect acceptance check.
- SUBMISSION_CHECKLIST.md: what to verify before Round 2.

## Known limits / honest readiness

The Railway backend and GitHub repository are deployed; this quota-aware revision must be deployed and checked on the live host. Free-mode cached styles reduce quota use but do not guarantee strict fresh LLM generation for each ball. The prior live 50-fan test passed; GitHub CI verified real Redis in the two-instance test, but live Railway is single-instance. Actual push delivery, offline scorecard and microphone behavior should be demonstrated on the target browser before claiming bonus points. This is a competition demo, not a security-audited production sports platform.
## Test Login Instructions
Open the live application and select Sign in.
Choose Create an account and register with a unique email.
Use the registered credentials to test fan features.
Administrator credentials are configured separately through environment variables.
## Feature Status
| Feature | Status |
|---|---|
| Authentication and roles | Implemented |
| Live scoreboard | Implemented |
| WebSocket replay | Tested |
| Predictions and leaderboard | Implemented |
| Moderated fan chat | Implemented |
| AI commentary | Quota-aware fallback |
| Grounded match Q&A | Implemented |
| Redis scaling | Local multi-instance support |
| Innings highlights | Implemented |
| Push notifications | Device verification pending |
| Offline PWA | Implemented |
| Voice questions | Browser dependent |
## AI Usage Log
- ChatGPT assisted with architecture, implementation, debugging, testing and documentation.
- Gemini integration supports commentary selection, moderation, match questions and innings highlights.
- Match statistics are calculated from stored deliveries.
- AI output is restricted to verified facts and supported choices.
- Free API quota exhaustion can trigger deterministic fallback commentary.
- Automated tests use mocked AI responses for reproducibility.
## Architecture Documentation
See [ARCHITECTURE.md](ARCHITECTURE.md) for the system diagram, data model, reconnect strategy and scaling trade-offs.
