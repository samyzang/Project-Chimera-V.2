# Chimera: the complete guide

This guide explains what Chimera does, how each part works, how to run it on your own
computer, how to use it day to day, and what it will not do and why. The README is the
short technical overview; this is the long version for the person operating it.

Contents

1. [What Chimera is](#1-what-chimera-is)
2. [Run it on your computer (no GitHub needed)](#2-run-it-on-your-computer-no-github-needed)
3. [First-time setup](#3-first-time-setup)
4. [The dashboard, screen by screen](#4-the-dashboard-screen-by-screen)
5. [How it works, module by module](#5-how-it-works-module-by-module)
6. [Day-to-day workflows](#6-day-to-day-workflows)
7. [Talking to it directly: the API](#7-talking-to-it-directly-the-api)
8. [The advisor and its research agents](#8-the-advisor-and-its-research-agents)
9. [What it cannot do, and why](#9-what-it-cannot-do-and-why)
10. [Settings worth knowing](#10-settings-worth-knowing)
11. [Troubleshooting](#11-troubleshooting)

---

## 1. What Chimera is

Chimera is software you run yourself, on your own computer or a server you control. It
helps one person run several pieces of work at once: W-2 jobs, B2B contracts, and
government contracts through their own LLC.

It does four jobs:

- **Finds work you are allowed to pursue.** It pulls opportunities from permitted
  sources, drops government solicitations your LLC is not qualified for, and scores
  the rest against your verified history.
- **Drafts applications.** It writes resumes and cover letters only from facts you
  have marked as verified, and fills the visible contact fields of an application form
  in a browser you can see. You press submit.
- **Runs a dedicated AI team per engagement.** Once you win work, Chimera builds an
  agent "swarm" for that engagement. The swarm reads incoming requests (Slack, Gmail,
  Jira), drafts the response or deliverable, and stops for your approval. Nothing goes
  out until you approve it.
- **Handles the business side.** It decides which legal entity should hold a new
  engagement, prepares the formation and registration paperwork, tracks filing
  deadlines and good standing, and moves money between your own accounts under rules
  you approve.

A new module, the **advisor**, also keeps the tool itself improving. Research agents
watch the web and GitHub for better tools, data sources and techniques, and report
what they find to you as proposals.

The design principle throughout: **Chimera prepares, you decide.** It automates the
reading, drafting, tracking and paperwork. Submitting, signing, certifying, sending
and paying stay with a human. The database enforces this, not just the interface.

---

## 2. Run it on your computer (no GitHub needed)

You need **Docker Desktop**, and nothing else: no Python, no Node, no git and no
GitHub account. Docker runs the database, the queue, the API, the dashboard and the
background workers in containers.

### Step 1: install Docker Desktop

Download it from https://www.docker.com/products/docker-desktop/ (macOS, Windows or
Linux), install it, open it, and wait until it says Docker is running. On Windows,
accept its offer to turn on WSL 2 if it asks.

### Step 2: get the Chimera folder

Use either option.

- **The zip file** (`chimera-local.zip`) that came with this guide. Unzip it anywhere,
  for example into your Documents folder.
- **From GitHub without git.** On the repository page, click **Code**, then
  **Download ZIP**, and unzip it.

### Step 3: start it

**macOS or Linux.** Open Terminal, go into the folder and run the launcher:

```bash
cd ~/Documents/chimera
```

```bash
./scripts/start.sh
```

**Windows.** Open the folder, go into `scripts` and double-click
**`start-windows.cmd`**. You can also run it from PowerShell:

```powershell
.\scripts\start.ps1
```

On first run the launcher:

1. Checks that Docker is installed and running, and tells you what to do if not.
2. Creates `.env`, your private settings file, from `.env.example`.
3. Generates a random database password and a random **sign-in token**.
4. Builds the Chimera image. This takes a few minutes the first time and is quick
   after that.
5. Starts PostgreSQL, Redis, the database migration, the API and dashboard, the
   background worker and the scheduler.
6. Waits until the API answers, prints the dashboard address and your sign-in token,
   and opens the dashboard in your browser.

The dashboard is at **http://localhost:8000/ui/**. Paste the sign-in token when it
asks. If you lose the token, `./scripts/start.sh token` prints it again.

### Everyday commands

| What | macOS / Linux | Windows (PowerShell) |
|---|---|---|
| Start | `./scripts/start.sh` | `.\scripts\start.ps1` |
| Start with long-term memory | `./scripts/start.sh --with-memory` | `.\scripts\start.ps1 -WithMemory` |
| Stop (keeps your data) | `./scripts/start.sh stop` | `.\scripts\start.ps1 stop` |
| What is running | `./scripts/start.sh status` | `.\scripts\start.ps1 status` |
| Live logs | `./scripts/start.sh logs` | `.\scripts\start.ps1 logs` |
| Show sign-in token | `./scripts/start.sh token` | `.\scripts\start.ps1 token` |
| Rebuild after changing files | `./scripts/start.sh update` | `.\scripts\start.ps1 update` |

Your data lives in Docker volumes and survives stop and start. It is lost only if you
delete the volumes (`docker compose down -v`).

Everything listens on `127.0.0.1` only, so the database, Redis and API cannot be
reached from other machines on your network. The API still requires the token for
every call except `/health`.

### Your files and the containers

The `vault/` and `config/` folders inside the Chimera folder are shared with the
containers read-only. Edit `vault/professional_history.json` or
`config/interceptors.json` on your computer with any editor, and Chimera reads the new
version. On Linux, keep those files readable by others (`chmod 644`), because the
containers run as a non-root user. Generated application documents are kept in a
Docker volume.

### Optional: the form filler (runs outside Docker)

The form filler opens a real, visible browser on your screen, and containers have no
screen, so it runs directly on your computer. It needs Python 3.11+ and
[uv](https://docs.astral.sh/uv/) installed once:

```bash
uv sync --extra automation
```

```bash
uv run playwright install chromium
```

Then, for each application:

```bash
uv run chimera fill "https://boards.greenhouse.io/company/jobs/123"
```

A browser opens at that page. Sign in or move to the form, then press Enter in the
terminal. That keypress is your one-time "fill this page" action. Chimera fills the
empty contact fields from your vault, lists what it left for you (legal questions,
uploads, passwords), and never clicks anything. Review every field and submit the form
yourself, then press Enter again to close the browser. Add `--browser chrome` to use
your installed Chrome instead of the bundled Chromium.

### Optional: long-term memory (Hindsight)

Hindsight is a separate memory server. With it, each engagement's swarm remembers
corrections you made and what worked. Without it, swarms still run and still learn
calibration from your approvals; they just do not recall past lessons. Turn it on
with `--with-memory`, and put an API key for Hindsight's own model in `.env` as
`HINDSIGHT_API_LLM_API_KEY`. Its own UI is then at http://localhost:9999.

---

## 3. First-time setup

Open `.env` in any text editor. It is in the Chimera folder; on macOS press
Cmd+Shift+. in Finder to show hidden files. The settings that matter on day one:

| Setting | What to put there |
|---|---|
| `CHIMERA_ANTHROPIC_API_KEY` | Your Anthropic API key (console.anthropic.com). Without it nothing that drafts or researches will run. |
| `CHIMERA_API_TOKEN` | Already filled in by the launcher. This is your dashboard password. |
| `CHIMERA_SAM_GOV_API_KEY` | Free key from SAM.gov, if you want federal solicitations. |
| `CHIMERA_ADVISOR_ENABLED` | `true` to turn on the advisor and its research agents (see section 8). |

After editing `.env`, run `./scripts/start.sh update` so the containers pick up the
changes.

Then, in this order:

1. **Your professional history.** Copy `vault/professional_history.example.json` to
   `vault/professional_history.json` and fill it in. Mark a fact `"verified": true`
   only if you can document it. Drafts may cite only verified facts.
2. **Your entities.** In the dashboard's **Entities** screen, register every company
   you own or control, with its state, formation date, verified EIN and size figures.
   Then mark the register reviewed. SBA size is computed across all of them, and a
   set-aside bid is blocked until this is done.
3. **Your GovCon profile**, if you bid on government work. Create the LLC compliance
   profile with UEI, CAGE, SAM expiry, NAICS codes and any *verified* certifications,
   set-asides and clearances. Link it to its entity, and set `CHIMERA_LLC_PROFILE_ID`.
   Without it every government notice is discarded, which is the safe default.
4. **Sources.** Choose job boards and searches in `.env` (Greenhouse, Lever and Ashby
   boards, USAJOBS, Adzuna, SAM.gov). The nightly run starts on its own; the
   Opportunities screen can also start one now.
5. **Banking**, when you are ready. Open accounts yourself (Mercury is supported),
   create a read/transfer API token in the bank's app with an IP allowlist, store it in
   `.env` under a name you choose, and register the account in **Money** with that
   variable's name. Chimera never stores the token itself.

---

## 4. The dashboard, screen by screen

Sign in with your token. Every screen reads from and writes to the same API described
in section 7.

| Screen | What you do there |
|---|---|
| **Approvals** | Your main inbox. Every draft a swarm produced, every question a swarm asked, and every action that needs your decision. Approve, edit then approve, reject, or answer. A draft marked "needs you" was flagged by the swarm or by the review gate; one marked "ready" still waits for you. |
| **Opportunities** | What sourcing found, with fit score and the reasons behind it. Shortlist or dismiss, or **Run sourcing now**. Government notices show why they passed the compliance gate. |
| **Applications** | Request a draft for a shortlisted opportunity, read and copy it, and record that *you* submitted it. |
| **Workloads** | Your engagements (won work). Each has a policy: data class, AI-use rules, which tools are approved, and whether cloud models are allowed. A new one starts with an UNKNOWN policy, which sends nothing to any model until you set it. |
| **Swarm** | The agent team for each engagement: its blueprint, versions, and dry-run results. Approve a custom design before it runs, or recompile after changing settings. |
| **Entities** | Your legal entities, good standing, filing deadlines, combined SBA size, and entity actions (formations, registrations, EIN steps) waiting for approval or for a step only you can do. |
| **Money** | Bank accounts, payees, transfer rules, proposed transfers and reconciliation flags. Approve rules and transfers here. |
| **Presence & ledger** | Time entries and timesheets, AI-use disclosures, and your presence as calendar blocks and reported activity. |
| **Advisor** | Today's research budget, a chat to ask the advisor questions, the proposal queue (accept, reject, snooze, copy the brief), research findings, and topics with their recent runs. |

The theme switch (light or dark) and **Reduce transparency** sit at the bottom of the
side rail, and both are remembered. On a phone, the menu button at the top opens the
same navigation. Status is always shown in words, never by colour alone, and the glass
effects switch off when your system asks for reduced motion, reduced transparency or
more contrast.

---

## 5. How it works, module by module

```
 [1] Find work ─► [2] Apply ─► win ─► [3] Build swarm ─► [4] Run & review ─► [5] You approve
                                │                                               │
                                └─► [6] Entity, filings, banking, money ◄───────┘
 [7] Advisor: research agents watch the web and GitHub → findings → proposals to you
```

### Module 1: Acquisition (finding work)

- **Sources.** SAM.gov (API and the nightly bulk CSV), Greenhouse, Lever and Ashby
  public job boards, USAJOBS and Adzuna. LinkedIn, Indeed and Wellfound are only ever
  links: their terms forbid automated access, so Chimera never fetches them.
- **Each notice passes a pipeline in order:**
  1. **CUI scan.** Text marked as Controlled Unclassified Information is quarantined
     for you, never sent to a model.
  2. **Language check.**
  3. **GovCon gate**, for government work. It fails closed: a solicitation is dropped
     unless your verified profile covers its NAICS code, set-aside, certifications,
     clearance level, and active SAM registration through the deadline.
     Facility-clearance requirements are a hard stop. Attachments (PDF, DOCX, TXT)
     are read too; anything unreadable holds the notice for manual review. SBA size
     is checked against the official size table using every entity you control,
     summed.
  4. **Fit score.** A model scores the notice against your verified history and says
     why.
- **Result:** a ranked Opportunities list. Nothing is applied to.

### Module 2: Application (drafting)

- **The vault** holds your professional history. Drafts must cite a verified fact for
  every claim; a "false statement guard" refuses invented facts and any statement
  denying other employment.
- **Regional formats**: US resume, UK CV and Europass CV, picked from the job's
  location.
- **Government documents.** A capability statement generator and an SF-1449
  validator.
- **The form filler** opens a *visible* browser when you click, fills visible contact
  fields only, never clicks submit, and stops at any CAPTCHA.
- **You submit** on the employer's or agency's site, then record it. The database
  refuses "submitted" without your confirmation.

### Module 3: Swarm Architect (building the agent team)

When you add a workload, Chimera picks a **vetted template** for the kind of work, or
designs a custom one for you to approve. The templates are: single agent, plan then
execute, research fan-out, drafter with critic, triage and route, and QA test writer. Every design is checked before it runs:

- every path to the end passes a **human approval** node;
- tools that send anything are reachable only through an approval's "approved" edge;
- no single agent holds the "lethal trifecta": reading private data, reading
  untrusted input, *and* writing externally;
- every loop has a cap;
- the whole graph is dry-run over every path.

The swarm runs on LangGraph with checkpoints in PostgreSQL, so a paused run waits for
you indefinitely and resumes exactly where it stopped.

### Module 4: Execution (running the work)

- **Readers.** Read-only Slack, Gmail and Jira readers turn incoming messages into
  tasks. Message content is stored as data; reader nodes have no tools, so a
  malicious email cannot instruct the swarm. The reply address is fixed when the
  message arrives, never taken from model output.
- **Swarm.** It drafts, then pauses.
- **Review gate.** It labels each draft "needs you" or "ready for review". It starts
  strict: everything is flagged until a task type has enough labelled outcomes. Then
  it fits a calibrator with a statistical bound on its error rate, keeps a random
  audit sample, and never clears a flag the swarm raised.
- **Delivery.** Approved text goes out with *that engagement's own credentials*, to
  that engagement's own channels only.
- **Learning.** Your edits become lessons in long-term memory (with Hindsight on) only
  once corrections from three separate tasks agree, so one bad edit cannot poison the
  swarm.

### Module 5: Command Center (API and dashboard)

A FastAPI server with the Vue dashboard at `/ui`. Every route except `/health` needs
the bearer token. It also produces the compliance view:

- SAM expiry;
- the subcontracting limit (alert at 40% of the 50% cap);
- 401(k) 402(g) deferrals across employers;
- the EU 48-hour average week;
- engagements whose AI policy is still unknown;
- missing disclosures.

### Module 6: Entities and treasury

- **Entity planner.** When you shortlist an opportunity or add a workload, it proposes
  how to hold it. In order: reuse an entity in good standing, use a DBA, register the
  existing entity in another state, and only then form a new one. A new entity is
  allowed only for liability segregation, a client requirement, or having none yet.
  Forming one to look small, win a set-aside or dodge an exclusion is refused in code.
- **Filings.** After you approve, filings go to the formation provider (CorpNet is
  integrated; for anything else Chimera prepares a complete manual filing packet).
  Chimera writes a checklist for the steps only you may do and records when you
  confirm each one: signing, the EIN application, tax elections, bank identity
  checks, SAM.gov.
- **Compliance calendar.** Annual reports, franchise taxes, registered-agent
  renewals, federal returns and SAM renewals, with good-standing status. An overdue filing or an unverified EIN
  blocks bids from that entity.
- **Treasury.** It reads balances and deposits from the bank (Mercury). Under a rule
  you approved, it can move money *between one entity's own verified accounts*, for an
  amount taken from a settled deposit and within both a per-transfer and a daily cap,
  for example 25% of each deposit to a tax reserve. Everything else becomes one
  proposed transfer for the full amount, waiting for you: other entities, owner draws,
  third parties, wires, anything over a cap. Payees come only from the bank itself,
  after a cooling-off period.

### Module 7: Advisor

See section 8.

### Background jobs

The scheduler (`beat`) runs these on its own:

- sourcing, nightly;
- inbox polling, every 2 minutes;
- expiring stale approvals and polling bank accounts, every 15 minutes;
- formation-order polling, twice an hour;
- the deadline sweep and transfer reconciliation, daily;
- with the advisor on, research topics as they come due.

---

## 6. Day-to-day workflows

### Find and apply for work

1. Open **Opportunities** in the morning. The nightly run has scored new notices.
2. Read the reasons, shortlist what fits, dismiss the rest. Shortlisting also asks
   the entity planner which entity should hold the work.
3. In **Applications**, click **Request a draft** for that opportunity. Read the
   draft when it is ready, edit it, and copy it out.
4. Optionally run `uv run chimera fill "<application page URL>"` (section 2), which
   fills contact fields in a visible browser.
5. Submit on the site yourself, then record in **Applications** that you submitted
   it.

### Start a new engagement

1. When you win, create a **Workload** with the client, type (W-2, B2B, government)
   and billing model.
2. Set its **policy** from what the contract says: may AI be used, which tools, the
   data class, and whether cloud models are allowed. Until you do, no data reaches
   any model.
3. Copy `config/interceptors.example.json` to `config/interceptors.json`, name the
   engagement's own Slack, Gmail or Jira credentials (environment variable *names*,
   never the secrets), and click **Recompile** in **Swarm**. Approve the design if it
   is a custom one.

### Daily review loop

1. Open **Approvals**. Drafts arrive as requests come in.
2. For each one: **Approve** (it is delivered), **Edit** then approve, **Reject**
   with a reason, or **Answer** the swarm's question so it can continue.
3. Log hours in **Presence & ledger**. Overlapping billable hours on hourly or
   government work are refused.
4. Record AI-use disclosures where an engagement requires them; approved drafts carry
   the label automatically where configured.

### Business side

- **Entities.** Approve or reject proposed entity actions. When an action is waiting
  on you (sign the articles, apply for the EIN on irs.gov, complete SAM.gov), do the
  step, then click **Confirm** on that step.
- **Money.** Approve the tax-reserve rule once. After that, matching sweeps run on
  their own. Approve or reject proposed transfers and owner draws. Check reconciliation
  flags weekly.

### Improve the tool

Open **Advisor** weekly. Read new findings, accept or reject proposals, and copy the
brief of anything you accept into a coding session. Ask it questions such as "Is there
a better source for state contracts?" or "What would it take to add a CUI enclave?"

---

## 7. Talking to it directly: the API

Everything the dashboard does goes through a documented HTTP API, so you can script
it.

- **Interactive docs**, where you can try every call: http://localhost:8000/docs
- **Authentication**: add the header `Authorization: Bearer <your token>`.

Examples, run from the Chimera folder (macOS/Linux):

```bash
TOKEN=$(./scripts/start.sh token)
```

```bash
curl -s -H "Authorization: Bearer $TOKEN" http://localhost:8000/approvals
```

```bash
curl -s -H "Authorization: Bearer $TOKEN" "http://localhost:8000/opportunities?status=NEW"
```

```bash
curl -s -X POST -H "Authorization: Bearer $TOKEN" http://localhost:8000/sourcing/run
```

```bash
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"question": "Which of my entities is closest to an SBA size limit?"}' \
  http://localhost:8000/advisor/ask
```

The README lists every endpoint by area. The command line inside the container also
works:

```bash
docker compose exec api chimera --help
```

---

## 8. The advisor and its research agents

The advisor keeps Chimera improving without ever changing it behind your back.

### Turning it on

In `.env`, change the line `CHIMERA_ADVISOR_ENABLED=false` to:

```
CHIMERA_ADVISOR_ENABLED=true
```

Then run `./scripts/start.sh update`.

It uses the same `CHIMERA_ANTHROPIC_API_KEY`. Optionally add a **read-only** GitHub
token as `CHIMERA_ADVISOR_GITHUB_TOKEN`. It only raises GitHub's rate limit, and
Chimera only ever reads with it.

### How it works

1. **Topics.** A topic is a standing research question with a cadence. Four come
   built in:

   | Topic | How often | What it looks for |
   |---|---|---|
   | `dependency-security-watch` | daily | Security advisories and releases for the libraries Chimera uses |
   | `regulatory-fact-watch` | weekly | Changes to the FAR, SBA size rules, FinCEN, SAM.gov, NACHA, Mercury, CorpNet and the state values Chimera relies on |
   | `new-tools-and-techniques` | weekly | New open-source tools, APIs, data sources and agent techniques worth adopting |
   | `research-note-gaps` | weekly | Works through the open "Gaps" lists in the research notes |

   You can add your own topics, for example "public procurement APIs for Texas and
   Florida" or "better resume-parsing libraries", and change or pause any topic.

2. **Research runs.** Every hour the scheduler starts the topics that are due. A Claude
   Sonnet research agent works through the topic with four tools only:
   - web search;
   - web fetch;
   - read-only GitHub (repositories, releases, advisories, issues);
   - a tool to record what it found.

   Everything it reads is treated as untrusted data: a web page or README cannot
   instruct it. You can also start a run yourself with **Run now**.

3. **Findings.** Each finding records:
   - its sources (links you can check) and a confidence score;
   - what it affects, the proposed change, and the effort and risk;
   - how to verify the change;
   - whether it touches one of Chimera's safety rules, and which ones.

   Secrets are scrubbed before anything is stored, and the same finding seen again
   is merged rather than duplicated.

4. **Proposals.** You promote a finding to a proposal. Security findings with high
   confidence (0.8 or more) are promoted for you. Then you **Accept**, **Reject**,
   **Snooze** or, later, mark it **Done**, always under your name.
   - A proposal that touches a safety rule shows which rules, and needs an explicit
     acknowledgement before you can accept it.
   - A proposal to adopt a new tool is flagged for review and is never installed
     automatically.

5. **The brief.** Accepting a proposal produces a written implementation brief in
   Markdown: what to change, where, how to test it, and which safety rules to keep.
   You implement it yourself, or paste it into a coding session.

6. **Ask.** The Advisor screen, or `POST /advisor/ask`, answers questions from its
   findings and Chimera's own documentation, with citations. If a question needs fresh
   research it can queue a run, within the caps.

### Limits that always apply

- **Never changes Chimera.** It never changes Chimera's code, settings, dependencies,
  prompts or safety rules. This is enforced by tests that check it has no way to.
- **Sees only public material.** It sees only public documentation and its own tables,
  never your engagements, entities, inbox or money. Its queries to the web contain no
  personal data: emails, tax IDs, phone numbers and credentials are refused.
- **Hard caps,** checked before every request to the model:

  | Cap | Default |
  |---|---|
  | Research runs per day | 6 |
  | Tool calls per run | 40 |
  | Tokens per run | 600,000 |
  | Findings per run | 15 |
  | Research spend per day | $5.00, estimated from usage |

  A run that reaches a cap stops, keeps what it already found, and records which cap
  stopped it. The budget strip on the Advisor screen shows what is left today.
- **The chat has no daily cap.** Questions to the advisor chat use the main model,
  and their cost does not count toward the research ceiling.
- **Blocked sites.** It never visits LinkedIn, Indeed or Wellfound. You can restrict
  it further with an allowlist or blocklist of domains
  (`CHIMERA_ADVISOR_SEARCH_ALLOWED_DOMAINS` or `CHIMERA_ADVISOR_SEARCH_BLOCKED_DOMAINS`).
- **Model choice.** The research model is a setting: `CHIMERA_ADVISOR_AGENT_MODEL`,
  with effort set by `CHIMERA_ADVISOR_AGENT_EFFORT`.

## 9. What it cannot do, and why

| It will not… | Why |
|---|---|
| Submit an application, proposal or bid | Federal false-statement law (18 U.S.C. §1001) and employer terms make the applicant responsible for what is submitted. A human click is the accountability point, and the database enforces it. |
| Click submit, solve a CAPTCHA, or log in as you on job sites | CAPTCHAs exist to stop automation, and bypassing them breaches site terms and, in some cases, computer-misuse law. |
| Fetch or fill LinkedIn, Indeed or Wellfound | Their terms prohibit scraping and automated applications, and accounts get banned. It links out instead. |
| Apply to government work your profile does not verify | Misrepresenting size, set-aside status, certifications or clearance is fraud under the False Claims Act and the Small Business Act. The gate fails closed: unknown means no. |
| Form an entity to look small, win a set-aside, or avoid an exclusion | SBA affiliation rules count every entity you control together, and shell or nominee structures are a classic fraud pattern. New entities are allowed only for liability, client requirement, or having none. |
| Sign, attest, certify, or make a size representation | The law requires the responsible person to do this personally. |
| Use the IRS EIN tool, or register or administer you on SAM.gov | Both require the responsible party themselves. IRS terms forbid automated EIN requests (and allow one per responsible party per day), and SAM.gov needs Login.gov identity verification. Chimera prepares the checklist and records your confirmation. |
| Send wires or instant payments, or add payees | They are irreversible and a prime fraud target. Wires go through the bank's own app with its own verification. Payees come only from the bank, after cooling-off. |
| Move money between entities, or pay third parties, without your approval | Commingling funds between entities can pierce the liability shield, and payments out of an entity need a business purpose you can stand behind. |
| Split a payment to stay under a cap, or re-time it | Structuring payments to avoid limits or reporting is illegal under 31 U.S.C. §5324, and it also defeats the cap you set. |
| Send a message or deliverable without your approval | Every swarm path passes human approval; an unreviewed AI message to a client or employer is the main way this kind of setup goes wrong. |
| Fake presence: auto-mouse, heartbeat, "online" status | Misrepresenting availability to an employer is deception and often a firing offence. Presence comes only from real calendar blocks and activity your device reports. |
| Bill overlapping hours on hourly, T&M or government work | Double-billing is fraud, and on government contracts a False Claims Act violation. The database rejects it. |
| Send CUI or export-controlled data to a cloud model | DFARS 252.204-7012 and NIST SP 800-171 require approved, controlled environments. CUI work is refused until a compliant enclave is configured, which is not built. |
| Use AI on an engagement whose contract forbids it, or before you say what it allows | Many contracts and employers restrict AI tools. A new engagement's policy is UNKNOWN, and UNKNOWN sends nothing anywhere. |
| Hide that you hold multiple jobs or engagements | It assists; it does not conceal. It refuses drafts that deny other employment. Check each employment agreement for exclusivity, moonlighting and IP clauses yourself. |
| Change its own code or guardrails | The advisor proposes; a human decides and implements. Self-modifying guardrails would defeat their purpose. |
| Give legal, tax or accounting advice | It tracks rules and deadlines and explains them, but entity choice, tax elections and contracts should be checked by a professional. |

**Not built yet** (possible later, not forbidden):

- A CUI enclave.
- Weekly automatic prompt tuning from corrections.
- A second formation provider (FileForms). CorpNet works, and other routes get a
  manual filing packet.
- Name-availability checks through CorpNet, whose API documents no endpoint for them.
- Banks other than Mercury for automated reads and transfers.
- A dashboard button for the form filler. It is a command (`chimera fill`) that runs
  on your computer, outside Docker, because it needs a visible browser.
- Code-running tools inside the Docker setup. The swarm's test runner executes code
  in its own sandboxed container, which needs access to Docker itself. For safety the
  compose stack does not grant that, so the test runner returns an error there, and
  the swarm carries on without it. Drafting, review and delivery are unaffected. Run
  the worker natively (`uv run chimera worker`) if you need it.
- A mobile app. The dashboard works in a phone browser on the same network if you
  expose it; by default it is local only.

**Practical limits**

- It needs an Anthropic API key, and usage is billed by Anthropic. The advisor has its
  own spending cap.
- The SAM.gov public API allows about 10 requests a day for a basic key, so it relies
  on the nightly bulk file for volume.
- Fit scores and drafts are only as good as your vault. Unverified facts are never
  used.
- The review gate starts strict, flagging everything. It relaxes per task type only
  after enough of your decisions.
- Docker Desktop must be running for Chimera to run. It is not a cloud service, so
  when your computer sleeps, scheduled jobs wait.

---

## 10. Settings worth knowing

Everything is in `.env`; `.env.example` explains each one. The ones you are most likely
to change:

| Setting | Default | Meaning |
|---|---|---|
| `CHIMERA_LLM_MODEL` | (main model) | Model for drafting and swarms |
| `CHIMERA_LLM_EFFORT` | `high` | Reasoning effort: low to max |
| `CHIMERA_HINDSIGHT_ENABLED` | `false` | Long-term swarm memory (use `--with-memory`) |
| `CHIMERA_ADVISOR_ENABLED` | `false` | Advisor and research agents |
| `CHIMERA_ADVISOR_DAILY_SPEND_CEILING_USD` | `5.00` | Advisor research spend cap per day |
| `CHIMERA_ADVISOR_MAX_RUNS_PER_DAY` | `6` | Research runs per day |
| `CHIMERA_ADVISOR_AGENT_MODEL` | (Sonnet) | Model for research agents |
| `CHIMERA_ADVISOR_GITHUB_TOKEN` | empty | Optional read-only token; raises GitHub rate limits |
| `CHIMERA_SAM_GOV_API_KEY` | empty | SAM.gov key |
| `CHIMERA_LLC_PROFILE_ID` | empty | Your GovCon profile; without it, government notices are discarded |
| `CHIMERA_API_TOKEN` | generated | Dashboard and API password |

After changing `.env`, run `./scripts/start.sh update`.

---

## 11. Troubleshooting

| Symptom | Fix |
|---|---|
| "Docker is not running" | Open Docker Desktop and wait until it says running. |
| Port 8000, 5432 or 6379 already in use | Another program uses it. Stop that program, or change the left-hand port in `docker-compose.yml` (for example `127.0.0.1:8080:8000`) and use that address. |
| Dashboard says unauthorized | Use the token from `./scripts/start.sh token`. If you edited `.env`, run `update`. |
| Nothing gets drafted | Check `CHIMERA_ANTHROPIC_API_KEY`, and check that the workload's policy is set (UNKNOWN sends nothing). |
| No government opportunities | Set `CHIMERA_LLC_PROFILE_ID`, link the profile to a register entity in good standing, and verify its fields. |
| Want to see what happened | `./scripts/start.sh logs` (Ctrl+C to leave), or `docker compose logs worker`. |
| Start from scratch (deletes all data) | Run `docker compose down -v`, then start again. |
| Windows says scripts are disabled | Use `start-windows.cmd`, or run `Set-ExecutionPolicy -Scope Process Bypass` first. |

### Build verification

The Docker setup was tested end to end in a clean Linux container:

- the image builds (multi-stage: dashboard with Node 22, then Python 3.12);
- migrations 0001 to 0006 apply;
- the API answers `/health`;
- the dashboard loads and signs in;
- unauthenticated calls get 401 and authenticated calls 200;
- the worker loads all tasks and the scheduler starts;
- with the advisor on, its budget and four default topics answer, and the Advisor
  screen loads with no errors.

Testing caught and fixed one real bug: the scheduler could not write its state file
inside the container. The Hindsight memory image could not be pulled in the test
environment because of its network rules, so the `--with-memory` path is the one part
not yet exercised end to end.
