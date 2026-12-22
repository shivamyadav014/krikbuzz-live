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
- [x] Configure LLM API key/model; verify live commentary and supported Q&A. Normal chat accepted.
- [ ] Reverify unsupported-question refusal after deploying this guardrail patch; verify abusive chat rejection and sustained AI quota on live host.
- [x] Set VAPID_SUBJECT, verified enabled public push key endpoint.
- [ ] Receive a background wicket notification while the tab is closed.
- [x] Redis-backed two-instance tests configured and previous revision passed GitHub Actions.
- [ ] Demonstrate Docker Compose Redis-connected diagnostics if desired; live Railway topology is single instance.
- [x] Push Git bundle history to your owned GitHub repository (never commit secrets).
- [x] Deploy backend to Railway with HTTPS and WebSocket support.
- [ ] Confirm hosting trial and storage/volume remain active through evaluation.
- [x] Public health, live match, fan signup, prediction, leaderboard and normal chat observed.
- [ ] Verify live admin credentials and fan/admin enforcement; already covered by automated tests.
- [x] Run scripts/check_live.py with deployed HTTPS origin and 50 fans.
- [x] Disconnect and reconnect, confirming missed sequence numbers are delivered before live events.
- [ ] Prepare walkthrough: order, grounding, 100k-fan bottlenecks.
- [ ] Submit the public API/server URL and repo before the stated deadline.

The ChatGPT-hosted UI preview is not the server URL evaluated by contract tests.
