# Krikbuzz Live

An original, mobile-first real-time cricket match centre built for India AI Open Round 2. The always-live simulation uses match ID `demo`, two teams, configurable innings length, and one delivery every 2.7 seconds by default. It is synthetic cricket, not a real match feed.

## 1. Run on Windows (PowerShell)

Install Python 3.12 or 3.11. Extract the ZIP, open the extracted **krikbuzz-live** folder in VS Code, then open Terminal > New Terminal.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1
```

Open http://127.0.0.1:8000 in Chrome. The match begins immediately. API documentation: http://127.0.0.1:8000/docs. A browser does not need an account to watch or ask the match. Sign up with any valid unique email and an 8+ character password to predict or post chat.

Linux/macOS: run `python3 -m venv .venv`, `source .venv/bin/activate`, `pip install -r requirements.txt`, `cp .env.example .env`, then `uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1`.

## 2. Enable the actual LLM and admin

Edit **.env** (never commit this file).

- Set `LLM_API_KEY`, `LLM_BASE_URL`, and `LLM_MODEL` to your OpenAI-compatible provider's actual key, endpoint and available model. The example intends Groq; use the correct model from your provider. No key is included.
- Set `ADMIN_EMAIL` and `ADMIN_PASSWORD` (8+ characters; preferably a unique long password). Restart. Admin is provisioned on first startup; normal signup can never create an admin.
- Generate a strong production secret: `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Put the generated value in `JWT_SECRET` (at least 32 characters). Without an explicit key the local app generates and persists a random secret in the database.
- Set `OVERS_PER_INNINGS=20` **before creating a fresh database** for a T20-length simulation, or leave the shorter T5 demo. Keep `BALL_INTERVAL` at or below 3.

The app works without a provider key in explicit **rules mode**: deterministic factual commentary, exact match-stat answers, basic regex moderation. With a valid key, the model selects a factual ball-commentary line asynchronously, verifies the supported Q&A answer category, and moderates chat. LLM input is constrained to the supplied ball data / verified answer candidates. No model-generated numeric value is trusted. Configured moderation fails closed on invalid or unavailable AI output.

## 3. Test the contract

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests start a separate real Uvicorn server with a temporary SQLite database and isolated admin credentials. They check HTTP auth and role enforcement, chat limits and moderation, Q&A refusal, prediction duplicates and locking, legal balls and extras, ordered WebSocket replay, and broadcast to 50 simultaneously connected clients. No provider key is used in these tests.

Latest local run: 8 tests passed. Maximum measured latency across 50 local clients, from the admin HTTP request to receipt of the same delivery: **22.3 ms**. This is a local benchmark, not a guarantee for Internet clients or evidence of 100,000-fan capacity.

## 4. Deploy a public backend (needed for competition tests)

The frontend is served by the same FastAPI app, so only one service needs deploying. The included Dockerfile runs the API and simulator continuously. On a Linux container hosting service (e.g. a service with a Docker deployment and persistent volume):

1. Push the extracted project to a **new** Git repository. Do not commit the .env or data directory.
2. Create a web service from the repository's Dockerfile. Configure the platform's PORT variable if required (default 8000).
3. Add JWT_SECRET, ADMIN_EMAIL, ADMIN_PASSWORD, LLM_BASE_URL, LLM_API_KEY, LLM_MODEL, BALL_INTERVAL and OVERS_PER_INNINGS as protected environment variables.
4. Attach a persistent volume at `/data` and set `DB_PATH=/data/krikbuzz.sqlite`. Use one process / one replica until a shared database and distributed fan-out are implemented. Disable any service sleep/idle timeout so the demo stays running.
5. Visit the service's HTTPS URL and confirm `/api/health` returns `{"status":"ok"}`. Verify the browser WebSocket shows connected, and repeat the 50-client test against your public deployment (adjust URLs and credentials in the test harness).
6. Submit the actual **server URL**, not the browser-only UI preview.

Example Docker commands for a local run:
```bash
docker build -t krikbuzz-live .
docker run --rm -p 8000:8000 --env-file .env -e DB_PATH=/data/krikbuzz.sqlite -v krikbuzz-data:/data krikbuzz-live
```

## 5. Architecture

```text
Browser ───── REST (FastAPI) ───────── SQLite (WAL, durable)
   │                    │                     ▲
   │                    ├─ auth/predictions/chat/ask
   │                    │                     │
   └────── WebSocket hub ◀──── commit ◀──── simulator (2.7s)
                 │
                 └── background LLM commentary enrichment
```

- `main.py`: REST, auth, schema, simulator, cricket rules, prediction scoring, replay and WebSocket hub.
- `ai.py`: bounded LLM categorical selection, grounding and moderation; deterministic fallback.
- `frontend/`: responsive vanilla JavaScript dashboard, service worker, web manifest, offline score snapshot, browser voice Ask, on-page wicket notifications when permission is granted.
- `tests/`: unit and live contract/load tests.
- `Dockerfile`: single-worker runnable image.

SQLite was chosen over PostgreSQL for easy local setup and durable single-process operation. Vanilla JS avoids a frontend package build and is straightforward to explain.

## 6. Contract

All write endpoints for predictions/chat/simulation require Bearer token; simulation additionally requires admin. Ask, public replay, matches, leaderboard and WebSocket are readable by fans without logging in.

| Method | Path | Request |
| --- | --- | --- |
| GET | /api/health | |
| POST | /api/auth/signup | email, password, name |
| POST | /api/auth/login | email, password |
| GET | /api/matches | |
| GET | /api/matches/demo/balls?since=0 | all deliveries after seq |
| WS | /ws?matchId=demo&since=0 | ordered replay then live events |
| POST | /api/matches/demo/predictions | innings, over, bucket |
| GET | /api/matches/demo/leaderboard | |
| GET | /api/matches/demo/chat | latest messages |
| POST | /api/matches/demo/chat | text |
| POST | /api/matches/demo/ask | question |
| POST | /api/matches/demo/simulate | optional runs (0–6), wicket, extra (wide/no-ball) |

Over numbers in API are zero-based; UI displays one-based over number. Innings are monotonically increasing across demo cycles to avoid prediction collisions. Legal-ball count (not delivery seq) determines over position. The bowling team alternates, and the second innings has a chase target. An innings ends after the selected legal overs, ten wickets, or a successful chase; the next tick begins the next innings. A partial final over scores its actual runs; unstarted predictions for an ended innings are cancelled.

## 7. Walkthrough answers

**How does a reconnecting fan catch up?** Each committed ball has an increasing integer sequence. The client retains the last received seq. On reconnect, it sends that seq. The server holds a single match lock while reading every persisted ball after that seq and registering a client queue. A concurrent delivery must commit either before the snapshot (included in replay) or after registration (queued for live delivery). The sender sends replay first, then drains the queue, avoiding a replay/live gap. A slow client whose bounded queue fills disconnects and replays rather than silently dropping a ball.

**How do you stop AI inventing stats?** Stored deliveries update server-owned score snapshots. Server computes stats deterministically. For supported questions it builds a verified answer string; an optional model can choose a known category or refuse, but cannot introduce a number. Unsupported prompts return a refusal. Ball commentary uses factual templates derived only from the stored ball; the model selects a valid alternative asynchronously. Background commentary cannot hold up scoreboard fan-out.

**What breaks first at 100,000 fans?** A single process's WebSocket sockets, per-client queues, outbound bandwidth and memory will hit limits, then SQLite write contention or replay pressure. At 100,000 users, move match state to PostgreSQL, use a single elected match writer and monotonic per-match sequence, a durable event log/outbox, Redis Streams or Pub/Sub notifications, horizontally scaled WebSocket gateways, backpressure and reconnect jitter. Each gateway must repair Pub/Sub gaps from durable storage. Add metrics, load tests, CDN/static hosting, connection throttling and TLS. Do not just start multiple Uvicorn workers now: in-memory locks/hubs and the simulator would be duplicated.

## 8. Scope and known limitations

- Core REST server, websocket, prediction/chat logic and local tests are present. Public full-stack deployment and third-party LLM calls have not been verified; use your hosting account and API key before submission.
- Redis multi-instance scaling (G1) is an architectural extension, not implemented. Innings summary has three factual highlights, generated deterministically rather than by an LLM. The local browser-only preview uses its own simulator and local data, never shares the server's database or WebSocket. It is not a competition endpoint.
- Offline cached scorecard and browser speech input are provided. Wicket alerts are notifications while the app is open, not closed-app Web Push. Browser support and permissions vary.
- SQLite stores every ball indefinitely as required for replay; in production, plan archive/partitioning, authentication hardening and moderation monitoring. The simulation is a simplified cricket model (wides/no-balls are one extra, no free-hit/bowler rotation restrictions).
- Every real user's chat and prediction is server stored. Browser preview data stays local. The model can select only constrained commentary/answer candidates, so conversational coverage is intentionally limited.
