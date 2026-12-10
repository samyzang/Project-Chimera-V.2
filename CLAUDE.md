# Working in this repo

- Python 3.11+, managed with uv. Package lives in `src/chimera/`; tests in `tests/`.
- Run `make check` (ruff, strict mypy, pytest) before committing. All three must pass.
- Each module keeps its own settings class (`<module>/settings.py`, prefix `CHIMERA_`);
  document new settings in `.env.example`.
- DB tests need PostgreSQL at `CHIMERA_TEST_DATABASE_URL`; they are skipped otherwise.
- Schema changes: edit `src/chimera/db/models.py`, then `make revision m="..."`; review the
  generated file (enum types need explicit drops in `downgrade`), and confirm
  `alembic upgrade head && alembic check` is clean.
- LLM prompts live only in `prompts/` as `string.Template` Markdown. Load them with
  `chimera.core.prompts.get_prompt_loader()`. Output shape comes from a Pydantic schema
  passed to `StructuredLLM.generate`, not from prompt text.
- Modules depend on the `StructuredLLM` protocol, not on the Anthropic SDK directly.
- Never relax these invariants (each has a test):
  - GovCon gate fails closed (`acquisition/compliance.py`).
  - Every `SwarmBlueprint` path to END passes a `human_approval` node.
  - DB check constraints: submission needs user verification; execution needs approval.
  - `require_llm_route_allowed` (or `policy=` on `StructuredLLM.generate`) before any workload
    data reaches a model, including Hindsight retains. It fails closed on an UNKNOWN AI policy.
  - Billable hours on HOURLY/T&M/government-funded engagements never overlap (`time_entries`).
  - `external_write` tools are reachable only through a review approval's `approved` edge;
    no agent holds the lethal trifecta; reply targets come from ingest, never model output.
  - New drafts start NEEDS_HUMAN; the review gate never clears a flag the swarm raised.
  - Delivery uses the engagement's own credentials and refuses targets outside it.
  - The form filler never clicks submit or touches a CAPTCHA; LinkedIn/Indeed/Wellfound
    are never fetched or filled.
  - Presence comes only from real calendar blocks and reported activity; no setter, no heartbeat.
  - A new entity only for LIABILITY_SEGREGATION, CLIENT_REQUIRES_SEPARATE_ENTITY or
    NO_ENTITY_YET; size, set-aside, certification, exclusion-avoidance and nominee purposes
    fail closed (`entities/reasons.py`). A new entity inherits no certification, set-aside,
    past performance or clearance.
  - SBA size comes only from `aggregate_size` (all affiliates summed, human-verified, fresh,
    register reviewed); otherwise None and set-asides are blocked. A GovCon profile must be
    linked to a register entity in good standing, or every bid from it is blocked.
  - Chimera never signs, attests, certifies or makes size representations, never scripts the
    IRS EIN tool or SAM.gov. Entity actions need a named approver (DB check); human steps
    are marked done only by the confirm endpoint; at most one EIN action per day.
  - Money moves without fresh approval only under an ACTIVE human-approved rule between one
    entity's own verified accounts, amount from a settled deposit, within both caps (DB
    check). Otherwise one PROPOSED transfer for the full amount: never split or re-timed.
    Payees come only from the bank, after cooling-off; wires are never sent by the API.
  - The Advisor never changes Chimera's code, config, dependencies, prompts or invariants:
    an accepted proposal yields only a Markdown brief for a human. Research agents get only
    web_search, web_fetch, GET-only GitHub and record_findings; any other tool is refused.
  - Advisor context is public only: allowlisted docs and advisor tables. It imports no
    workload, entity, inbox or money code. Web and GitHub text is neutralised before the
    agent sees it, and findings are secret-scrubbed before storage.
  - A touches_invariant finding names its invariants (DB check), the flag is never cleared,
    and accepting it needs acknowledge_invariants. Decisions need a named human (DB check).
  - Advisor research is off by default; runs/day, tool calls, tokens and daily spend are
    hard caps checked before every model request.
- No secrets in code or blueprints; settings come from `.env` via pydantic-settings.
