# Project Chimera

A multi-tenant workflow orchestration platform for knowledge workers who run several
engagements at once: W-2 roles, B2B contracts and government contracts through a
registered LLC. Chimera finds suitable work, helps you apply, builds a dedicated agent
swarm for each engagement, and puts every deliverable in front of you for review
before anything is sent.

**Status:** foundation in place (settings, database schema and migrations, GovCon
compliance gate, swarm blueprint contract, HITL API, workers, Docker stack, tests).
The five modules are built on top of it in the order listed under [Roadmap](#roadmap).

## How it fits together

```
 Sources (SAM.gov, official job APIs/feeds)
        │
        ▼
 [1] Acquisition ── detect language → translate → GovCon gate → Volume Scorer (>85)
        │
        ▼
 [2] Application ── tailored drafts from your vault → assisted form fill → you submit
        │ (workload secured)
        ▼
 [3] Swarm Architect ── template or Meta-Agent → validated SwarmBlueprint → LangGraph
        │
        ▼
 [4] Execution Env ── per-workload Docker workspace, inbound Slack/Gmail/Jira, work loop
        │ drafts (confidence ≥ 90%) or flags (< 90%)
        ▼
 [5] HITL Command Center API ── portfolio, unified inbox, approve, recompile
        │ approvals and corrections
        └──────────► Hindsight memory (one bank per workload) ──► better next drafts
```

| Package | Responsibility |
|---|---|
| `chimera.core` | Settings, async DB, LLM client, prompt loader, errors, enums |
| `chimera.db` | SQLAlchemy models: `WorkloadProfile`, `ApplicationLog`, `SwarmConfig`, `TaskQueue`, `LLCComplianceProfile` |
| `chimera.acquisition` | Module 1: sourcing, scoring, GovCon compliance gate |
| `chimera.application` | Module 2: application drafting and assisted submission |
| `chimera.swarm_architect` | Module 3: Meta-Agent, `SwarmBlueprint`, LangGraph compiler |
| `chimera.execution_env` | Module 4: workspaces, interceptors, output metrics, work loop |
| `chimera.api` | Module 5: FastAPI HITL Command Center |
| `chimera.integrations` | Hindsight memory adapter (policy-checked retains) |
| `chimera.workers` | Celery app and background jobs |
| `prompts/` | Every LLM prompt, as Markdown templates |

## Guardrails built into the design

- **You submit, the system drafts.** `ApplicationLog` cannot be `SUBMITTED` unless
  `user_verified_submission` is true, and a `TaskQueue` row cannot be `EXECUTED` unless
  `human_approved` is true. Both are enforced by PostgreSQL check constraints.
- **Every swarm path ends in human review.** `SwarmBlueprint` validation rejects any
  graph with a path to `END` that skips a `human_approval` node.
- **GovCon fails closed.** A solicitation is discarded unless every requirement (NAICS,
  clearance level, set-aside, certifications, SAM registration valid at the deadline)
  is covered by a *verified* entry in `LLCComplianceProfile`. Unclear requirements are
  discarded too.
- **Data stays where the engagement allows.** Each workload has a policy profile
  (data class PUBLIC/FCI/CUI, AI-use policy, approved tools, `allow_cloud_llm`). Every
  model call, including Hindsight's fact extraction, is checked against it and fails
  closed: an unknown AI-use policy sends nothing anywhere, and CUI only goes to a
  GovCloud or local model.
- **Honest time.** Billable hours on hourly, T&M or government-funded engagements can
  never overlap (a PostgreSQL exclusion constraint), and disclosures to employers and
  clients are logged.
- **Tenant isolation.** Each workload has its own Hindsight memory bank and (Module 4)
  its own container workspace.
- **Applications use only your verified history** from the local vault.
- **No secrets in code.** All configuration comes from `.env` via pydantic-settings;
  swarm blueprints may reference credentials only by environment-variable name.

## Running it

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), PostgreSQL 16 (with `btree_gist`),
Redis 7. Docker runs all of these for you.

### With Docker (everything)

```bash
cp .env.example .env
```

Fill in `CHIMERA_ANTHROPIC_API_KEY` and `HINDSIGHT_API_LLM_API_KEY` in `.env`, then:

```bash
docker compose up -d --build
```

The API is at http://localhost:8000 (interactive docs at `/docs`), and the Hindsight
UI is at http://localhost:9999.

### Locally (for development)

```bash
uv sync
```

```bash
cp .env.example .env
```

Start PostgreSQL and Redis (for example `docker compose up -d postgres redis hindsight`), then:

```bash
uv run chimera migrate
```

```bash
uv run chimera serve --reload
```

```bash
uv run chimera worker
```

For Claude credentials you can also skip the key and sign in once with
`ant auth login`; the SDK picks that up automatically.

### Checks

```bash
make check
```

That runs ruff, mypy (strict) and pytest. The database tests use
`CHIMERA_TEST_DATABASE_URL` (default `postgresql+asyncpg://chimera:chimera@localhost:5432/chimera_test`)
and are skipped if it is unreachable.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness |
| GET | `/dashboard/portfolio` | Open workloads by type, timezone, Automation ROI (tasks handled per human hour) and swarm health |
| GET | `/inbox/unified` | Slack/email/Jira items from every workload, tagged by workload and employment type |
| POST | `/approve/{task_id}` | Approve a drafted deliverable (optionally edited); queues its delivery |
| POST | `/swarm/{workload_id}/recompile` | Queue a Meta-Agent rebuild of the workload's swarm |

## Roadmap

1. **Module 3 core:** Meta-Agent producing `SwarmBlueprint`s, blueprint → LangGraph
   compiler with Postgres checkpointing and typed interrupts, Hindsight recall of
   past corrections.
2. **Module 4:** per-workload Docker workspaces (CUI profile for GOVCON), Slack/Gmail/Jira
   interceptors, the confidence-gated work loop, output metrics, calendar-driven presence.
3. **Module 1:** SAM.gov adapter, other official sources, language detection and
   translation, LLM sub-scores, Celery schedule.
4. **Module 2:** vault-grounded resume/cover letter drafting, regional formats,
   Playwright form assistance that stops before submit, capability statements and
   SF-1449 quotes.
5. **Dashboard frontend** on top of the Module 5 API.

## Configuration

All settings are environment variables prefixed `CHIMERA_` (see `.env.example` and
`src/chimera/core/config.py`). The default model is `claude-opus-5-5` with
`effort=high`; server-side refusal fallbacks are on (`CHIMERA_LLM_REFUSAL_FALLBACKS`).
