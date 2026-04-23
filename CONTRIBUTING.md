# Contributing to sharkhouse

Thank you for considering a contribution. Sharkhouse is a small project
with a deliberately narrow scope; the bar for merging is "does this
sharpen the spectacle, the engineering story, or the safety net?" If
yes, open a PR.

---

## Development setup

```bash
git clone <this-repo> && cd sharkhouse
cp .env.example .env                # set OPENAI_API_KEY
uv sync --all-packages              # Python workspace
make setup                          # pre-commit hooks (gitleaks + ruff + commit checks)
docker compose up -d                # 9 services
```

Run the full test suite before opening a PR:

```bash
uv run pytest              # 76 tests, ~2 s
uv run ruff check .
./scripts/scan_internals.sh
```

Frontend changes:

```bash
cd frontend
npm install
npm run dev                # http://localhost:3000 with HMR
```

---

## What's in scope

- **Persona tuning** — sharper system prompts, better banned-phrase
  lists, more signature phrases. See [Persona changes](#persona-changes)
  below for the review bar.
- **New MCP tools** — anything that gives investors more grounded
  research surface (real Crunchbase API integration, sector-specific
  benchmarks, etc.). Must be deterministic OR rate-limited and
  fail-soft.
- **Phase 5b/6b/7 work** — persistence, streaming, OG image generation,
  automated persona-distinctness eval. See [the README's "What's not
  yet here"](./README.md#whats-not-yet-here) section for the deferred
  list.
- **Bug fixes, test coverage, docs.**
- **Architecture clarifications** — sequence diagrams, deeper
  walkthroughs, "why this trade-off" notes.

## What's NOT in scope

- **Adding more personas (a 6th shark).** Five is the design constraint
  per spec §2.3. Voice distinctness is hard at five; a sixth makes it
  harder without adding spectacle. v2 might revisit; v1 will not.
- **Replacing the local-first quickstart with a hosted-only dependency.**
  The OSS pitch is "git clone + docker compose up". Cloud-deploy code
  (HF Spaces, Vercel, Supabase) is welcome under `infra/` as opt-in
  extension paths but never as the primary install path.
- **Removing the cost/budget caps.** They are there because LLMs cost
  real money and users will run this against their own keys.

---

## Persona changes

The personas are the product. PRs that change persona prompt files
(`packages/investors/<X>/<X>/prompts.py` or `persona.py`) get extra
scrutiny.

The review bar is the contract from spec §6.5:

1. **Voice must remain distinct.** If you read the new opening
   assessment with the investor name removed, can you guess which
   shark wrote it? If not, the change is regression.
2. **No drift toward generic-LLM voice.** Watch for these red flags:
   - "That's an interesting perspective"
   - "I appreciate your point"
   - "Both sides have merit"
   - "Let me think about that carefully"
   - Em-dashes used for emotional softening
   - The phrase "I'd love to learn more"
3. **Banned-phrase list grows when new drift is observed.** If you
   submit 10 sample pitches and the persona ever uses one of the
   banned phrases, ADD it to the persona's `BANNED_PHRASES` tuple.
4. **Signature phrases stay in voice.** Don't dilute them. Vera says
   "Skip the pitch deck." not "I'd suggest moving past the slides."
5. **PR description must include before/after sample outputs** on at
   least 2 of the bundled samples (`samples/dentist_crm.txt` and
   `samples/saas_with_numbers.txt`). The reviewer reads them with
   names removed.

The future automated persona-distinctness eval (Phase 7) will catch
some of this, but human review is still the gate.

---

## Test discipline

- **Every new public API gets a unit test.** No exceptions.
- **Budget caps must have a test that triggers the cap.** Caps that
  never trigger in CI rot silently.
- **Don't mock what doesn't need mocking.** Pydantic validation is
  fast; let it run.
- **Use the existing fakes** in `packages/core/tests/test_llm.py` and
  `test_guardrails.py` for OpenAI mocking instead of inventing new
  ones. They already cover the surface.
- **Run the full suite before pushing.** `uv run pytest`, all 76
  tests, takes ~2 s. There's no excuse to skip.

---

## Secrets discipline

The `.gitignore` lists `.env` first. The pre-commit hook runs gitleaks.
The CI runs gitleaks again on every PR. The CI also greps for known
secret prefixes (`sk-proj-`, `lsv2_pt_`, `tvly-dev-`, etc.).

If you ever stage a `.env` file or paste a real key into a comment,
the pre-commit hook should catch it. If it slips past:

1. Do NOT amend the commit and force-push (the secret is in the
   reflog and any clone someone pulled).
2. Rotate the affected key immediately.
3. Open an issue so the project maintainer can purge if needed.

The same rule applies to test data: use placeholder secrets like
`sk-test-fake` (already used throughout the test suite), never real
keys.

---

## No internal scaffolding

Per repo policy, no committed file may reference [redacted], [redacted],
"generated with X", "made with Y", or similar attributions for the
toolchain used to author the code. The `scripts/scan_internals.sh`
hook enforces this in CI and pre-commit.

If you use any code-assist tool, that's fine — the rule is only about
what lands in the repository, not how you authored it. Strip any
attribution trailers before committing.

---

## PR checklist

Before opening a PR, confirm:

- [ ] `uv run pytest` passes
- [ ] `uv run ruff check .` passes
- [ ] `./scripts/scan_internals.sh` passes
- [ ] If the change touches a persona, the PR description includes
      before/after sample outputs on at least 2 bundled samples
- [ ] If the change adds an MCP tool, it has a rate limit AND a
      fail-soft behaviour
- [ ] If the change adds a budget cap, it has a unit test that
      triggers the cap
- [ ] No secrets, no `.env` files, no secrets trailers
- [ ] Conventional, descriptive commit messages — the merged history
      is the project's documentation

---

## Filing issues

A good issue includes:

- What you tried (`docker compose up`, `sharkhouse pitch submit ...`)
- What you expected
- What happened (relevant log lines, NOT the entire compose log)
- Your environment (`uname -a`, `docker --version`)

Bug reports are welcome. "Add my favourite investor archetype" is not.
