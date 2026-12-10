# Project Chimera

A workflow platform for one person running several engagements at once: W-2 roles,
B2B contracts and government contracts through their own LLC. Chimera finds work you
are allowed to pursue, drafts applications from your verified history, builds a
dedicated agent swarm for each engagement, and puts every deliverable in front of
you before anything is sent. It also runs the business side: it decides which legal
entity a new engagement should use, prepares the filings, banking and compliance
calendar, and moves money between your own accounts under rules you approve.

It is built around review, not volume. Nothing is submitted, sent or certified
without a human decision, and the rules that keep multi-engagement work lawful
(no double-billed hours, honest presence, per-engagement data isolation, disclosed
AI use) are enforced in code and in the database.

## How it fits together

```
 Permitted sources: SAM.gov API + bulk CSV, Greenhouse/Lever/Ashby boards, USAJOBS, Adzuna
        │  (LinkedIn, Indeed, Wellfound, Workday: link-out only, never fetched)
        ▼
 [1] Acquisition ── CUI scan → language → GovCon gate (fail-closed) → fit score → opportunities
        │                                                   you shortlist
        ▼
 [2] Application ── drafts grounded in verified vault facts → headed form fill (never
        │            submits, stops at CAPTCHAs) → you submit, then record it
        ▼  engagement won: POST /workloads, then set its AI-use policy
 [3] Swarm Architect ── vetted template (or a custom design you approve) → validated
        │                blueprint → LangGraph with Postgres checkpoints
        ▼
 [4] Execution ── read-only Slack/Gmail/Jira readers → task → swarm drafts → pause
        │          → calibrated review gate marks it "needs you" or "ready for review"
        ▼
 [5] Command Center API ── approve / edit / reject → swarm resumes → approved text is
        │                   delivered with the engagement's own credentials
        └──► corrections → Hindsight memory (one bank per engagement) → better drafts
                           (a correction becomes a lesson only once 3 tasks agree)

 [6] Entities and treasury ── a shortlisted opportunity → entity plan (reuse, DBA,
        foreign-qualify or form) → you approve → filing order → EIN → bank → SAM.gov
        → compliance calendar; deposits → tax reserve under your rules; everything
        else → a transfer you approve

 [7] Advisor ── scheduled research agents (web search/fetch, read-only GitHub) →
        sourced findings → proposals you accept or reject → a written brief for you
        to implement; ask it questions at any time. It never changes Chimera itself.
```

| Package | What it does |
|---|---|
| `chimera.core` | Settings, async DB, LLM client, engagement policy and routing rules, HITL contract, prompt loader |
| `chimera.db` | Models: workloads, LLC profile, opportunities, applications, swarm versions, tasks, approvals, time entries, disclosures, user activity |
| `chimera.acquisition` | Module 1: source adapters, language, GovCon gate, effective-dated thresholds, fit scorer, pipeline |
| `chimera.application` | Module 2: vault, grounded drafter with false-statement guard, regional formats, form filler, capability statement, SF-1449 validator |
| `chimera.swarm_architect` | Module 3: templates, blueprint validation, Meta-Agent, registries, compiler, dry run, runtime, versions |
| `chimera.execution_env` | Module 4: workspaces, interceptors, delivery, review gate, presence, metrics, approvals |
| `chimera.api` | Module 5: FastAPI Command Center, and the dashboard at `/ui` |
| `chimera.entities` | Module 6: affiliation register, entity planner, filings and human checklists, compliance calendar, good standing, combined SBA size |
| `chimera.treasury` | Module 6: bank accounts, payees, transfer rules, transfers, Mercury client, reconciliation |
| `chimera.advisor` | Module 7: research topics, budgeted research agents, findings, proposals, advisor chat |
| `frontend/` | Dashboard (Vue 3, Vite; design system in `frontend/DESIGN.md`), built into `frontend/dist` |
| `chimera.integrations` | Hindsight memory (policy-checked retains) |
| `chimera.workers` | Celery app and beat schedule |
| `prompts/` | Every LLM prompt, as `string.Template` Markdown |

## Guardrails built into the design

- **You submit; the system drafts.** An application cannot be `SUBMITTED` unless you
  confirm you submitted it yourself, and a task cannot be `EXECUTED` without human
  approval. Both are PostgreSQL check constraints. The form filler runs only in a
  visible browser on your click, fills only visible contact fields, never clicks
  submit, refuses LinkedIn, Indeed and Wellfound (Workday is off by default), and
  hands control back at any CAPTCHA.
- **Drafts never invent facts.** Every claim in a resume or cover letter must cite a
  vault fact marked `verified`. Statements denying other employment are refused.
- **GovCon fails closed.** A solicitation is discarded unless NAICS, set-aside,
  certifications, clearance level, SAM registration (active, no exclusion, valid at
  the deadline) are all covered by *verified* entries in your LLC profile. Any
  facility-clearance requirement is a hard stop. Text with CUI markings is
  quarantined for manual review and never sent to any model. The description and every
  attachment (PDF, DOCX, TXT) are scanned; anything that cannot be fetched or read
  holds the solicitation for manual review. SBA size is checked against the official
  table for the solicitation's NAICS code, using the combined, verified size of every
  entity you control. CMMC Level 2
  third-party requirements are flagged for the contracting officer while Phase II is
  suspended.
- **Every swarm path ends in your review.** Blueprints are rejected unless every path
  to `END` passes a `human_approval` node. Tools that send anything are reachable
  only through an approval's `approved` edge. No agent may hold tools that read
  private data, read untrusted input and write externally at once. Edge conditions
  come from a closed vocabulary, every loop has a cap, and every design is dry-run
  over all its paths. Custom designs need your approval before they run.
- **Untrusted messages cannot steer the swarm.** Slack, email and Jira content is
  stored as data, reader nodes have no tools, and the reply address is fixed when
  the message arrives, never taken from model output. Each engagement posts only
  with its own credentials and only to its own channels.
- **Review is calibrated, and starts strict.** Every draft is flagged for full review
  until its task type has enough labelled outcomes. The gate then fits a calibrator
  and picks a threshold with a statistical bound on the error rate, keeps a random
  audit sample, and never clears a flag the swarm itself raised. "Ready" still means
  "ready for your review".
- **Data stays where the engagement allows.** Each engagement has a policy profile:
  data class (PUBLIC, FCI, CUI), AI-use policy, approved tools, and whether cloud
  models are allowed. A new engagement starts with an UNKNOWN policy, which sends
  nothing to any model. CUI can go only to a GovCloud or local model, and never to
  a CUI workspace until an enclave is configured. Hindsight retains are checked the
  same way.
- **Honest time and presence.** Billable hours on hourly, T&M or government-funded
  engagements can never overlap; the database rejects the insert and timesheet
  export refuses. Presence comes only from real calendar blocks and activity your
  own device reports. There is no heartbeat, no input simulation and no endpoint
  that sets a status. Approved AI-drafted messages carry a disclosure label where
  the engagement requires it.
- **Compliance in one place.** SAM expiry, subcontracting share against the 50%
  limit (alert at 40%), 402(g) deferrals across employers, the EU 48-hour average
  week, engagements whose AI policy is still unknown, and missing disclosures.
- **Entities are reused, not multiplied.** The planner reuses an entity in good
  standing, then suggests a DBA or registering it in another state. It proposes a new
  entity only for liability segregation, a client requirement, or having none yet.
  Forming one to look small, win a set-aside or avoid an exclusion is refused. Every
  entity you control counts together for SBA size, and a new entity inherits no
  certification, set-aside, past performance or clearance. An overdue filing or an
  unverified EIN blocks bids from that entity.
- **Chimera prepares; you sign.** Filings go to the formation provider only after you
  approve them. Signing, the EIN application, tax elections, bank identity checks,
  SAM.gov administration and any size representation are yours. Chimera writes the
  checklist and records when you confirm each step.
- **Money moves on your rules, never split.** A transfer runs on its own only under a
  rule you approved, between one entity's own verified accounts, for an amount taken
  from a settled deposit and within both caps. Anything else (other entities, owner
  draws, third parties, wires, over a cap) waits for your approval as one transfer for
  the full amount. Payees come only from the bank's own app and wait out a cooling-off
  period. Each transfer runs once.
- **The advisor proposes; you decide.** Research agents only read: web search, web
  fetch and GET-only GitHub. What they read is treated as untrusted data, and they see
  only public documentation, never engagement, entity or money data. An accepted
  proposal produces a written brief; nothing is applied automatically. Research is off
  by default and capped by runs, tool calls, tokens and dollars per day.
- **Lessons need corroboration.** A reviewer's edit becomes a lesson in memory only
  once corrections from 3 separate tasks agree, so one bad edit cannot poison drafts.
- **The API is locked by default.** Every call except `/health` needs the bearer token
  (`CHIMERA_API_TOKEN`). A server reachable beyond loopback, or running in production,
  refuses all calls until the token is set.
- **No secrets in code.** Configuration comes from `.env`; blueprints and inbox
  config name environment variables only. Swarm checkpoints can be encrypted at rest.

## Running it

**[docs/GUIDE.md](docs/GUIDE.md)** is the full operator's guide: setup, every screen,
day-to-day workflows, and what Chimera will not do and why.

### On your computer, with Docker only

Install Docker Desktop, then from this folder:

```bash
./scripts/start.sh
```

On Windows, double-click `scripts/start-windows.cmd` (or run `.\scripts\start.ps1`).
The launcher creates `.env`, generates the sign-in token and a database password,
starts the stack, and opens the dashboard at http://localhost:8000/ui/. Put your
`CHIMERA_ANTHROPIC_API_KEY` in `.env` and run `./scripts/start.sh update`. Other
commands: `stop`, `status`, `logs`, `token`. Add `--with-memory` to also run the
Hindsight memory server (UI at http://localhost:9999). The API's interactive docs
are at http://localhost:8000/docs.

The assisted form filler needs a visible browser, so it runs outside Docker:
`uv sync --extra automation`, `uv run playwright install chromium`, then
`uv run chimera fill "<application page URL>"`.

### Locally (for development)

```bash
uv sync
```

```bash
cp .env.example .env
```

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), PostgreSQL 16 and
Redis 7. Start PostgreSQL and Redis (for example `docker compose up -d postgres redis`),
then:

```bash
uv run chimera migrate
```

```bash
uv run chimera serve --reload
```

```bash
uv run chimera worker
```

```bash
uv run chimera beat
```

The dashboard needs Node 22:

```bash
make ui-build
```

During dashboard development, run `make ui-dev` beside `chimera serve`; it serves
http://localhost:5173/ui/ and proxies API calls to port 8000.

For Claude credentials you can also skip the key and sign in once with
`ant auth login`; the SDK picks that up automatically.

### Checks

```bash
make check
```

That runs ruff, mypy (strict), pytest (about 690 tests) and the dashboard's type
check and unit tests. The database tests use
`CHIMERA_TEST_DATABASE_URL` (default `postgresql+asyncpg://chimera:chimera@localhost:5432/chimera_test`)
and are skipped if it is unreachable.

## First run

1. Copy `vault/professional_history.example.json` to `vault/professional_history.json`
   and fill in your history. Mark a fact `"verified": true` only if you can document it.
2. Register every entity you already own (`POST /entities`), record its verified EIN
   and size figures, and mark the register reviewed. If you bid on government work,
   `POST /llc-profiles` with your UEI, CAGE, SAM expiry, NAICS codes, verified
   set-asides and credentials, link it to its entity (`POST /entities/{id}/llc-profile`)
   and set `CHIMERA_LLC_PROFILE_ID`.
3. Configure sources in `.env` (SAM.gov key, job boards, USAJOBS, Adzuna) and run
   `POST /sourcing/run`, or wait for the nightly run.
4. Review `GET /opportunities`, shortlist, and `POST /applications/draft`. Submit on
   the employer's site yourself, then `POST /applications/{id}/submitted`.
5. When you win an engagement, `POST /workloads` and then
   `PATCH /workloads/{id}/policy` with what the contract says about AI tools and data.
6. Copy `config/interceptors.example.json` to `config/interceptors.json`, name the
   engagement's own credentials, and `POST /swarm/{id}/recompile`.
7. Work from `GET /approvals`: approve, edit or reject each draft, or answer the
   swarm's question. Log hours with `POST /time-entries` and disclosures with
   `POST /disclosures`.
8. For banking, open each entity's account yourself (Mercury recommended), create a
   token with an IP allowlist, put it in an environment variable, and register the
   account with that variable's name (`POST /treasury/accounts`). Propose a
   tax-reserve rule (`POST /treasury/rules`) and approve it.

## API

Interactive documentation is at `/docs` when the server runs.

| Area | Endpoints |
|---|---|
| Dashboard | `GET /dashboard/portfolio`, `GET /dashboard/metrics`, `GET /inbox/unified`, `GET /compliance` |
| Engagements | `GET/POST /workloads`, `PATCH /workloads/{id}`, `PATCH /workloads/{id}/policy`, `GET/POST /llc-profiles`, `PUT /llc-profiles/{id}` |
| Sourcing | `GET /opportunities`, `PATCH /opportunities/{id}`, `POST /sourcing/run` |
| Applications | `GET /applications`, `GET /applications/{id}`, `POST /applications/draft`, `POST /applications/{id}/submitted` |
| Review | `GET /approvals`, `POST /approvals/{id}/decision`, `POST /approvals/{id}/answer`, `POST /approve/{task_id}` |
| Entities | `GET/POST /entities`, `GET /entities/{id}`, `GET /entities/{id}/standing`, `POST /entities/{id}/size`, `POST /entities/{id}/ein`, `POST /entities/{id}/ein/verify`, `POST /entities/{id}/llc-profile`, `GET /entities/size/aggregate`, `POST /entities/register-review`, `GET/POST /entities/plan/{opportunity_id}` |
| Entity actions | `GET /entities/actions`, `GET /entities/actions/{id}`, `POST /entities/actions/{id}/approve`, `POST /entities/actions/{id}/reject`, `POST /entities/actions/{id}/steps/{step_id}/confirm`, `GET /entities/deadlines`, `POST /entities/deadlines/{id}/done`, `GET/POST /entities/{id}/intercompany-agreements` |
| Treasury | `GET/POST /treasury/accounts`, `POST /treasury/accounts/{id}/verify`, `GET /treasury/payees`, `POST /treasury/payees/{id}/link`, `GET/POST /treasury/rules`, `POST /treasury/rules/{id}/approve`, `POST /treasury/rules/{id}/pause`, `GET/POST /treasury/transfers`, `POST /treasury/transfers/{id}/approve`, `POST /treasury/transfers/{id}/reject`, `POST /treasury/owner-draws`, `GET /treasury/flags` |
| Advisor | `GET /advisor/budget`, `GET/POST /advisor/topics`, `GET/PATCH/DELETE /advisor/topics/{id}`, `GET/POST /advisor/runs`, `GET /advisor/runs/{id}`, `GET /advisor/findings`, `GET /advisor/findings/{id}`, `POST /advisor/findings/{id}/promote`, `GET /advisor/proposals`, `GET /advisor/proposals/{id}`, `POST /advisor/proposals/{id}/decision`, `GET /advisor/proposals/{id}/brief`, `POST /advisor/ask`, `GET /advisor/threads`, `GET /advisor/threads/{id}` |
| Swarms | `GET /swarm/{workload_id}/versions`, `POST /swarm/versions/{id}/approve`, `POST /swarm/{workload_id}/recompile` |
| Time and disclosure | `GET/POST /time-entries`, `GET /workloads/{id}/timesheet`, `GET/POST /disclosures` |
| Presence | `POST /presence/activity`, `GET /presence` |
| Health | `GET /health` |

## Background jobs

`chimera worker` runs Celery tasks; `chimera beat` schedules them. Beat runs sourcing
nightly, polls inboxes every 2 minutes, expires stale approvals and polls bank
accounts every 15 minutes, polls formation orders twice an hour, and sweeps entity
deadlines and reconciles transfers daily. A shortlisted opportunity, or a new
workload, queues an entity plan. With the advisor enabled, it queues due research
topics hourly, within the daily run and spend caps.

## Not built yet

- A CUI enclave (Tier B). CUI work is refused until one exists.
- Weekly prompt optimisation from corrections.
- A FileForms formation client; CorpNet is implemented, and the manual provider
  produces a complete filing packet for any other route. CorpNet documents no
  name-check endpoint, so name availability is checked by hand.
- Wires and instant payments through the bank API; send them in the bank's own app.
- By design, never: the IRS EIN tool, SAM.gov registration and SBA certification are
  done by you, because the law requires the responsible person to do them.

## Configuration

All settings are environment variables prefixed `CHIMERA_`; `.env.example` lists them
with explanations. The model, effort level and server-side refusal fallbacks are set
there too (`CHIMERA_LLM_*`).
