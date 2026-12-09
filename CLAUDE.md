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
- No secrets in code or blueprints; settings come from `.env` via pydantic-settings.
