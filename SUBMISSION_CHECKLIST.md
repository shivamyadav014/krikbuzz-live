# Round 2 acceptance checklist

## Implemented in source
- [x] M1: authentication, server roles, JWT and secure password hashing
- [x] M2: demo simulator, persistent sequenced balls, cricket scorecard
- [x] M3: WebSocket fan-out, durable replay, gap repair
- [x] M4: over locking, unique predictions, live leaderboard
- [x] M5: chat, shared rate limit, AI/provider moderation boundary
- [x] M6: LLM commentary, grounded Q&A, refusal and fallback
- [x] M7: mobile UI, basic states, keyboard/ARIA, error handling
- [x] G1: two instances + Redis wake-up + shared durable log (one host)
- [x] G2: AI-selected three fact-checked innings highlights
- [x] Bonus code: Web Push wickets, PWA offline scorecard, voice Ask
- [x] Local tests, docs, meaningful Git history and deployment files

## Must verify before actual submission
- [ ] Configure your LLM API key/model and verify live commentary, Q&A and AI moderation.
- [ ] Set VAPID_SUBJECT and receive a wicket notification while the tab is closed.
- [ ] Start Docker Compose, confirm Redis-connected diagnostics of both instances and run Redis-enabled tests.
- [ ] Push Git bundle history to your owned GitHub repository (never commit secrets).
- [ ] Deploy backend to a persistent, always-on HTTPS host with WebSocket support.
- [ ] Public GET /api/health, user signup, fan/admin roles, prediction and chat work.
- [ ] Run scripts/check_live.py with deployed HTTPS origin and 50 fans.
- [ ] Disconnect and reconnect, confirming missed sequence numbers are delivered before live events.
- [ ] Prepare walkthrough: order, grounding, 100k-fan bottlenecks.
- [ ] Submit the public API/server URL and repo before the stated deadline.

The ChatGPT-hosted UI preview is not the server URL evaluated by contract tests.
