# Round 2 acceptance checklist

## Implemented in source
- [x] M1: authentication, server roles, JWT and secure password hashing
- [x] M2: demo simulator, persistent sequenced balls, cricket scorecard
- [x] M3: WebSocket fan-out, durable replay, gap repair
- [x] M4: over locking, unique predictions, live leaderboard
- [x] M5: chat, shared rate limit, AI/provider moderation boundary
- [x] M6 implementation: grounded AI commentary, Q&A and refusal; free mode uses transparently labeled cached styles, not guaranteed fresh LLM calls for every ball
- [x] M7: mobile UI, basic states, keyboard/ARIA, error handling
- [x] G1: two instances + Redis wake-up + shared durable log (one host)
- [x] G2: AI-selected three fact-checked innings highlights
- [x] Bonus code: Web Push wickets + test alert, installable PWA + timestamped offline scorecard, voice Ask + permission/listening states
- [x] Local tests, docs, meaningful Git history and deployment files

## Must verify before actual submission
- [x] Earlier live LLM commentary and Q&A worked; later audit found rules-only commentary and normal chat rejected during provider failure.
- [ ] Deploy quota-aware patch; verify `aiStatus`, cache warming, chat success, abusive chat rejection, and sustained AI provider availability (free-mode limits apply).
- [x] Live unsupported historical-question refusal verified after grounding revision.
- [x] Set VAPID_SUBJECT, verified enabled public push key endpoint.
- [ ] Deploy bonus patch; confirm Test alert and receive a real background wicket notification while the tab is closed.
- [ ] Install/reload PWA offline, verify SAVED scorecard and reconnect.
- [ ] Allow microphone, ask a match question aloud and verify the grounded answer.
- [x] Automated mock UI/service-worker and push contract checks.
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
