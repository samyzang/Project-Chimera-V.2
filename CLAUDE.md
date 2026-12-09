# Working in this repo

- Python 3.11+, managed with uv. Package lives in `src/chimera/`; tests in `tests/`.
- Run `make check` (ruff, strict mypy, pytest) before committing. All three must pass.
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
- No secrets in code or blueprints; settings come from `.env` via pydantic-settings.
