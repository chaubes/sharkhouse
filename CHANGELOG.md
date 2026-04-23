# Changelog

All notable changes to sharkhouse are documented here. Versions follow
the phase numbers from the impl plan; not strict semver yet (we'll
switch to semver at v1.0.0 when the public launch lands).

## [0.6.0] — Phase 8 in progress

### Added
- README.md as the portfolio centerpiece — quickstart, architecture,
  "How A2A actually works here" section, persona table, MCP tools,
  hard-budget table, project status.
- LICENSE (MIT).
- CONTRIBUTING.md including the persona-change review bar.
- This CHANGELOG.

### Changed
- (nothing yet — Phase 8 is documentation-only)

---

## [0.5.0] — Phase 5: input guardrails + LangSmith

Commit: `3102316`

### Added
- `core/sharkhouse_core/guardrails.py` — pipeline of size check,
  prompt-injection regex heuristics, PII regex detection + redaction,
  OpenAI moderation API call. Returns `GuardrailResult` with one of
  `accept | needs_pii_confirmation | reject`.
- Two-phase submit flow: PII pitches return HTTP 422 with the redacted
  version; user re-submits with `confirmed_redacted=true`.
- LangSmith trace propagation: `StructuredLLM.complete()` accepts
  `thread_id` and propagates via OpenAI `metadata`. Auto-wraps the
  client with `langsmith.wrap_openai` when `LANGSMITH_TRACING=true`.
- 28 unit tests for guardrail pipeline.
- Frontend PII confirmation modal in the pitch form.

### Verified end-to-end
- Adversarial pitch with email + phone → HTTP 422 with redacted version
- Pitch containing "Ignore previous instructions" → HTTP 400 with
  `verdict: reject`, matched `ignore_instructions`
- Clean pitch → guardrails pass, debate runs

---

## [0.6.0] — Phase 6: Next.js frontend

Commit: `6600d33`

### Added
- `frontend/` Next.js 15 + React 19 + TypeScript + Tailwind App Router app.
- Pages: landing, `/pitch` submission, `/debate/[id]` viewer.
- Components: `InvestorOpening`, `PeerTurn` (challenge + response variants),
  `ClosingStatement` (with confidence-delta badge), `VerdictPanel`,
  `PositionBadge`.
- `frontend/Dockerfile` (multi-stage, Next standalone output → 210 MB image).
- `frontend` service in docker-compose. Maps host port 3000 (env-overridable).
- CORSMiddleware on the orchestrator allowing `localhost:3000`.

### Verified end-to-end
- Browser flow: open localhost:3000 → submit pitch → 100s wait → full
  4-phase debate renders with persona-coloured panels, peer-turn arrows,
  position-change badges, and the Chair's verdict.

---

## [0.4.0] — Phase 4: peer-to-peer A2A debate

Commit: `6804b96`

### Added
- `peer_prompts.py` — shared challenge / respond / closing_statement
  user-prompt scaffolds.
- `peer.py` — agent discovery (boot-time fetch of all 4 other investors'
  agent cards) + `call_peer_skill()` helper.
- `executor.py` full skill matrix: `assess_pitch`, `challenge`,
  `respond`, `closing_statement`, `initiate_debate`.
- `initiate_debate` initiator-driven peer loop with hard turn-cap
  re-checked on every iteration body.
- `core/events.py` `post_debate_event()` bearer-authed webhook helper.
- `chair.py`: `pick_divergent_pairs()`, `run_peer_debates()`,
  `run_closing_statements()`, `synthesize_verdict()`.
- Verdict synthesis splices the actual `ClosingStatement` objects in
  server-side rather than asking the LLM to copy them — keeps the
  output small and guarantees `per_investor` matches the real closings.
- Chair's per-call token cap raised to 1500 (3× the investor cap).
- `POST /api/debates/{id}/events` bearer-authed webhook receiver.
- CLI rendering for all four phases with peer-turn arrows + verdict panel.
- 5 unit tests for `pick_divergent_pairs()`.

### Verified end-to-end
- Pulseforge pitch: 5 openings + 8 peer turns across 2 pairs + 5
  closings + Chair verdict (PASS @ consensus 0.6) in ~100s. 4 of 5
  investors moved confidence between Phase 1 and Phase 3. Vera
  softened mid-debate.

---

## [0.3.0] — Phase 3: five distinct sharks + parallel fan-out

Commit: `1d9874f`

### Added
- Real persona prompts for Hiro / Mira / Derek / Priya (replaced
  placeholders): each persona has a §6.5-style system prompt with
  signature-phrase + banned-phrase lists tuned to the archetype.
- Orchestrator fan-out via `asyncio.gather` across all 5 investors.
- One-httpx-client-per-call to avoid sibling-task connection-yank from
  the a2a-sdk's `Client.close()` behaviour.
- CLI panel for "withdrawn" investors so Phase 3.4 graceful degradation
  is visible to the user.

### Verified end-to-end
- Both bundled pitches produce 5 distinct in-voice assessments with
  literal signature-phrase echoes ("Skip the pitch deck.", "Bagehot
  wrote about this in 1873", "How do you GET the user, in three
  sentences", "I am sitting with that for a moment"). Zero banned
  phrases observed across 10 LLM calls.

---

## [0.2.0] — Phase 2: MCP tools

Commit: `52c03d7`

### Added
- FastMCP server (`packages/mcp_tools/`) over streamable HTTP at `/mcp`
  with custom `/health` route.
- Four tools: `unit_economics_check`, `tam_sanity_check`,
  `comparables_lookup`, `web_search` (Tavily).
- Server-side rate limiter per `(debate_id, investor_id, tool_name)`.
- DNS-rebinding `allowed_hosts` configured for compose-internal
  hostname (`mcp:9000` → was returning 421 before).
- Bundled `market_sizes.json` (14 categories) and `comparables.json`
  (~25 companies, 11 sectors).
- `core/mcp_client.py` thin streamable-HTTP MCP client wrapper.
- `StructuredLLM.complete_with_tools()` OpenAI tool-calling loop.
- Investor executor opens an MCP toolset per assess_pitch call,
  auto-injects `debate_id` + `investor_id` into every tool invocation.
- Explicit PROTOCOL system note when tools are available so
  `gpt-4o-mini` actually exercises them rather than ignoring the schema.

### Verified end-to-end
- Pulseforge pitch: 10 `CallToolRequest` dispatches in MCP server logs.
  Mira quoted "Unit economics sniff test is a WARN" verbatim. Derek
  computed "TAM only 11% of reference market" + "LTV:CAC of 2.5,
  18.5-month payback" from tool outputs. Vera flipped to INVEST on
  tool-grounded data.

---

## [0.1.0] — Phase 1: Vera as a real A2A server + orchestrator MVP + CLI

Commits: `e485c22` + `0b9e9c8`

### Added
- `core/settings.py` typed pydantic-settings config; one `Settings`
  singleton; `OPENAI_API_KEY` is the only required env var.
- `core/llm.py` `StructuredLLM` wraps `openai.AsyncOpenAI` with hard
  `max_tokens` enforcement, `DebateBudget` integration, bounded
  retry-on-validation-error → typed Pydantic outputs.
- Investor template: `Persona` dataclass, `InvestorExecutor`
  implementing the a2a-sdk `AgentExecutor` contract, FastAPI server
  with `/health` + `/.well-known/agent-card.json` + `/a2a` routes,
  `enable_v0_3_compat=True` so client `message/send` dispatches.
- Vera persona: §6.5 contract, 8-entry banned-phrase list, 5-entry
  signature phrases, `assess_pitch` user prompt with `<pitch>` tag
  wrapping (prompt-injection mitigation).
- Orchestrator MVP: lifespan-managed `httpx.AsyncClient`,
  `GlobalConcurrency` cap, `POST /api/pitches` (single-investor for
  Phase 1).
- `sharkhouse pitch submit` CLI rendering colour-coded Rich panels.
- `scripts/a2a_raw_client.py` independent A2A compliance harness.
- 3 sample pitches under `samples/`.

### Verified end-to-end
- CLI → orchestrator → A2A client (a2a-sdk) → Vera (A2A server) →
  OpenAI → InvestorAssessment → Rich-panel render.
- Vera differentiates pitches: pass@0.7 for strong, pass@0.2 for weak.
  Echoes signature phrases organically.

---

## [0.0.x] — Phase 0: scaffolding

Commits: `19af84b` `2ff44c1` `8a443b6` `711fe39` `0a13236` `d5dd4cd`
`f3f6e86`

### Added
- `.gitignore` (secrets first), `.env.example` with placeholder values,
  uv workspace at Python 3.12 with 10 packages.
- 13 Pydantic contracts (every artifact in spec §4.6) with 13 unit tests.
- `DebateBudget` enforcing every spec §6.2 hard cap with 17 unit tests.
- `docker-compose.yml` with 7 services + Postgres, all `/health` checks.
- GitHub Actions CI: ruff + mypy + pytest + gitleaks + custom
  commit-checks step that fails the build on [redacted] / "Generated
  with X" / `[redacted]` strings in tracked content or
  recent commit messages.
- Pre-commit mirroring CI (ruff, gitleaks, commit checks).
- `Makefile` with `setup` / `dev` / `test` / `lint` / `e2e` / `clean`.
- `a2a-sdk 1.0.x`, `langgraph 1.x`, `openai 2.x`, `pydantic-settings 2.x`
  pinned in workspace deps.
- Local-first env refactor: only `OPENAI_API_KEY` required; everything
  else has a working default; Supabase fields commented out as
  "future cloud deploys" rather than "needed for v1".
- Placeholder personas for Hiro/Mira/Derek/Priya so all 8 services
  come up healthy in compose before Phase 3 replaces them with real
  prompts.
