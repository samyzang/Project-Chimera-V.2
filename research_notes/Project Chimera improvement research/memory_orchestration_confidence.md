# Agent Memory, Orchestration/Lifecycle Infrastructure, and Confidence Calibration for HITL Draft Gating (as of 2026-12-09)

Scope: (a) agent memory that learns from human corrections, (b) whether vectorize-io/hindsight (memory) and ruvnet/ruflo (orchestration/lifecycle) are sound choices and what the alternatives are, (c) how to replace a naive ">90% confidence" gate with a calibrated one. GitHub stats were pulled live on 2026-12-09 through the GitHub API (via Firecrawl's github-com provider), so they are point-in-time. Vendor benchmark numbers are labelled as vendor claims unless an independent source exists.

## Q1. What is vectorize-io/hindsight, and is it a sound memory choice?

### Takeaway
Hindsight is a real, actively maintained, MIT-licensed, Python-first memory server. It has a coherent architecture: retain/recall/reflect, memory banks, observations, mental models, PostgreSQL schema-per-tenant isolation, and Docker/Helm deployment. It is a defensible choice for a Python FastAPI stack. Two caveats matter. Its headline LongMemEval number was "independently reproduced" by the paper's own co-authors, so it is not truly independent. And the project is young (created Oct 2025), with very fast star growth, which is a weak maturity signal.

### Cited Findings
**Identity and maturity**
- The repo moved from `vectorize-io/hindsight` to `hindsightai/hindsight` after the company renamed itself from Vectorize to Hindsight AI. It stays MIT licensed. — [GitHub README](https://github.com/hindsightai/hindsight); [Yahoo Finance press item](https://finance.yahoo.com/technology/ai/articles/vectorize-ai-inc-becomes-hindsight-172700423.html)
- Live GitHub stats (2026-12-09): 67,194 stars, 7,923 forks, MIT, primary language Python, created 2025-10-30, last push 2026-12-09. — [GitHub API via repo page](https://github.com/hindsightai/hindsight)
- Latest release is v1.3.1, published 2026-12-02. It ships Linux/macOS/Windows binaries, a Python wheel and an npm package. Release assets show modest download counts (for example linux-amd64 at 594 downloads). — [GitHub releases](https://github.com/hindsightai/hindsight/releases/tag/v1.3.1)
- The README claims use "in production at Fortune 500 enterprises and by a growing number of AI startups", but names no customers (vendor claim, unverified). — [README](https://github.com/hindsightai/hindsight)

**Architecture**
- There are three operations. Retain turns interactions into structured, time-aware memory. Recall retrieves relevant memories within a token budget. Reflect reasons over memory to answer questions and update beliefs. — [Vectorize launch blog](https://vectorize.io/blog/introducing-hindsight-agent-memory-that-works-like-human-memory)
- Memories live in banks. On retain, an LLM extracts facts, entities, relationships and time series. Recall runs semantic (vector), keyword (BM25), graph and temporal retrieval in parallel, then merges results with reciprocal rank fusion plus a cross-encoder reranker. — [README](https://github.com/hindsightai/hindsight); [oflight.co.jp overview](https://www.oflight.co.jp/en/columns/hindsight-agent-memory-vectorize-2026)
- A background process consolidates facts into "observations", which are deduplicated beliefs with supporting quotes and a proof count. Observations are refined rather than overwritten. "Mental models" are learned understanding synthesized from observations and facts. — [README](https://github.com/hindsightai/hindsight)
- The paper organizes memory into world, bank (experience), observation and opinion networks, separating evidence from synthesized beliefs. — [arXiv 2512.12818](https://arxiv.org/html/2512.12818v1)
- The Python client is minimal: `Hindsight(base_url=...)`, `.retain(bank_id, content)`, `.recall(bank_id, query)`, `.reflect(bank_id, query)`. An embedded Python mode needs no server. — [product page](https://vectorize.io/product); [README](https://github.com/hindsightai/hindsight)
- It supports 25+ LLM providers through `HINDSIGHT_API_LLM_PROVIDER`, including OpenAI, Anthropic, Gemini, Bedrock, Vertex, Ollama and LiteLLM. Each bank also gets a built-in MCP endpoint at `/mcp/{bank_id}/`. — [README](https://github.com/hindsightai/hindsight)

**Self-hosting and multi-tenancy**
- Deployment options are Docker (recommended), Docker Compose with external PostgreSQL, a Kubernetes Helm chart (`--set postgresql.enabled=true`), and pip bare metal. Oracle AI Database is supported for enterprise. Grafana dashboards are included. A hosted Hindsight Cloud with a 99.9% SLA and usage-based billing is also offered. — [README](https://github.com/hindsightai/hindsight)
- Multi-tenancy runs through a `TenantExtension`. It authenticates requests and returns a `TenantContext(schema_name=...)`, so each tenant gets its own PostgreSQL schema. The docs show a custom JWT example that maps `tenant_id` to the schema `tenant_{id}`. The built-in `ApiKeyTenantExtension` puts all authenticated requests in the `public` schema, which means it provides authentication, not isolation. — [Hindsight Extensions docs](https://hindsight.ai/oss/developer/extensions)
- The docs warn: "Bank ids are unique per tenant schema only — a multi-tenant deployment must key on `target.schema` too, or one tenant can name a bank after another tenant's and be billed to its key." — [Hindsight Extensions docs](https://hindsight.ai/oss/developer/extensions)
- Within a tenant, banks are isolation and permission boundaries, enforced by `OperationValidatorExtension`. Official tenant extensions include `static-keys-tenant` and `supabase-tenant`. — [DeepWiki multi-tenancy page](https://deepwiki.com/vectorize-io/hindsight/3.6-multi-tenancy-and-authentication) (third-party code summary)

**Benchmarks (treat with skepticism)**
- The vendor claims 94.6% on LongMemEval-S, "peer-reviewed and independently reproducible". — [Vectorize product page](https://vectorize.io/product)
- The README says the results were "independently reproduced by research collaborators at Virginia Tech ... and The Washington Post" and that "other scores are self-reported by software vendors." — [README](https://github.com/hindsightai/hindsight)
- Those same Virginia Tech and Washington Post people are co-authors of the Hindsight paper (Latimer, Boschi, Neeser, Bartholomew, Srivastava, Wang, Ramakrishnan). — [arXiv 2512.12818](https://arxiv.org/html/2512.12818v1)
- The paper releases its LongMemEval and LoCoMo evaluation scripts, which makes reproduction possible in principle. — [arXiv 2512.12818](https://arxiv.org/html/2512.12818v1)
- LongMemEval itself has 500 curated questions and tests information extraction, multi-session reasoning, temporal reasoning, knowledge updates and abstention. Its authors report a 30% accuracy drop for commercial assistants and long-context LLMs. — [arXiv 2410.10813](https://arxiv.org/abs/2410.10813)

### Inferences
- The "independent reproduction" is by paper co-authors. It should be treated as a collaborator replication, not third-party verification. Still, Hindsight publishes its harness, which is better than most vendors.
- Hindsight's design fits "learning from corrections" better than a flat vector store. Reflect, observations with proof counts and mental models give a natural place for patterns like "reviewers repeatedly change X to Y" to accumulate as beliefs with evidence.
- For a SaaS with per-customer data, the stock API-key extension is not enough. You must write or configure a TenantExtension that maps each tenant to a schema, and key any per-bank billing or LLM overrides on the schema as well as the bank_id.
- Gaining 67k stars in about 13 months is unusually fast. Star counts in this space look inflated across the board (see Ruflo at 83k), so they should carry little weight.
- Risk: the project is young, with many releases and a rebrand mid-life. Pin versions and plan around API churn.

### Gaps
- No truly third-party (non-co-author) reproduction of Hindsight's LongMemEval score was found.
- No named production customers were found.
- No published latency or cost figures at scale were reviewed. The README links [benchmarks.hindsight.ai](https://benchmarks.hindsight.ai/) for per-model accuracy, latency and cost, but that page was not fetched.
- No independent security review of the tenant-isolation implementation was found.

## Q2. What is ruvnet/ruflo (formerly claude-flow), and is it suitable as a lifecycle manager called from a Python service?

### Takeaway
Ruflo is a TypeScript/Node CLI and MCP server whose main job is extending Claude Code and Codex sessions with tools, hooks, memory and "swarm" abstractions. It is not a durable workflow or job-lifecycle engine. A detailed public audit in April 2026 found that most of its 300+ MCP tools were stubs and that its token-saving and performance metrics were fabricated in code. The maintainer then patched many items. Even after the fixes, it is a poor fit as the lifecycle manager behind a Python FastAPI/Celery service, and I recommend against it for that role.

### Cited Findings
**Identity and maturity**
- Live GitHub stats (2026-12-09): 83,683 stars, 9,879 forks, MIT, primary language TypeScript, created 2025-06-02. The description reads: "The original agent harness. Deploy intelligent multi-player swarms ... native Claude Code / Codex / Hermes ..." — [GitHub](https://github.com/ruvnet/ruflo)
- Latest release is v3.85.1 (2026-12-08). Its fixes include `memory cleanup --older-than` having previously been "accepted and ignored" and reporting success while deleting nothing. — [GitHub release v3.85.1](https://github.com/ruvnet/ruflo/releases/tag/v3.85.1)
- Installation and operation run through `npx ruflo@latest`, Claude Code plugins (`/plugin install ruflo-core@ruflo`), or `claude mcp add ruflo -- npx ... mcp start`. — [RuFlo Explained](https://github.com/ruvnet/ruflo/blob/main/docs/ruflo-explained.md)
- The maintainer's own beginner guidance: "After that, you mostly keep using Claude Code as usual." In other words, it is a Claude Code augmentation layer. — [Discussion #715](https://github.com/ruvnet/ruflo/discussions/715)

**Independent audit (April 2026, v3.5.51)**
- The audit found that "~290 out of 300+ MCP tools are stubs". `agent_spawn` "writes `{ status: 'idle' }` to a Map". `task_assign` "emits event to EventEmitter nobody listens to". `workflow_execute` returns "Workflow not found". All hive-mind consensus types run the same code. `neural_train` returned randomized accuracy. — [Issue #1514](https://github.com/ruvnet/ruflo/issues/1514); [full audit gist](https://gist.github.com/roman-rr/ed603b676af019b8740423d2bb8e4bf6)
- The audit judged memory/HNSW search (all-MiniLM-L6-v2, 384-dim, SQLite), embeddings, terminal and session save/restore to be real. — [Issue #1514](https://github.com/ruvnet/ruflo/issues/1514)
- Metrics fabricated in code: the "352x faster" benchmark compared against `await this.sleep(352)`, token savings were `totalTokensSaved += 100` per cache hit, and the baseline was `const baseline = 1000`. The audit estimated Ruflo adds 15k–25k tokens of context noise per session. — [Issue #1514](https://github.com/ruvnet/ruflo/issues/1514)
- Maintainer response: v3.5.53 removed the fabricated metrics and wired neural_train/predict to real embeddings. He disputed the audit on `verifySignature()` (saying it uses HMAC + `timingSafeEqual`) and attributed the WASM echo behaviour to a dependency. v3.5.59 claimed 19 tools upgraded, 291 tests passing and "zero `_stub: true` in production code", and ADR-073 adopted a "stub tool honesty policy". — [Issue #1514 comments](https://github.com/ruvnet/ruflo/issues/1514)
- The auditor's follow-up: "The entire software relies on marketing rather than real technical substance ... back to pure Claude Code." Another commenter called it a "prime example of vibecoding slop". — [Issue #1514](https://github.com/ruvnet/ruflo/issues/1514)
- The auditor's practical guide: "For multi-agent work, use Claude Code's built-in Agent tool instead of ruflo's agent_spawn." — [Discussion #715](https://github.com/ruvnet/ruflo/discussions/715)
- Reddit users questioned whether it beats vanilla Claude Code with a few sub-agents ("was just a flash in the pan"). — [r/ClaudeCode thread](https://www.reddit.com/r/ClaudeCode/comments/1oe0pmj/is_claude_flow_much_better_than_vanilla_claude/)

### Inferences
- Architecture mismatch. Ruflo has no Python SDK, no durable task queue with retries, timeouts or exactly-once semantics, and no persisted workflow history comparable to Temporal. Calling it from Python would mean shelling out to `npx` or acting as an MCP client to a Node process. That adds a second runtime and an opaque failure surface.
- Trust. Shipping fabricated benchmarks is a governance red flag that later fixes do not fully undo, and the v3.85.1 notes show bugs that silently report success still appearing in late 2026. For a lifecycle manager, where silent success is the worst failure mode, this weighs heavily.
- Its one validated component, local HNSW memory, duplicates what Hindsight or Postgres+pgvector already provide.
- Recommendation: do not use Ruflo as the lifecycle or orchestration layer. If the team likes its developer-time tooling inside Claude Code, keep it out of the production request path.

### Gaps
- No evidence of production use of Ruflo behind a backend service was found. I found none and cannot rule it out.
- No independent re-audit after v3.5.59 was found, so how much of the "300+ tools" is real today is unverified.
- Hacker News discussion was not reviewed.

## Q3. Memory alternatives: Mem0, Letta, Zep/Graphiti, LangMem/LangGraph Store, Cognee, Anthropic memory tool

### Takeaway
Every vendor's headline LoCoMo or LongMemEval number is self-reported, and the one widely cited independent measurement put Mem0 OSS at 49.0 on LongMemEval against Mem0's own 94.4. Benchmarks cannot pick the winner. Choose on architecture, Python and self-hosting fit, and tenant isolation, then run an eval on your own correction data. For a FastAPI + LangGraph stack, the realistic shortlist is Hindsight, Mem0 OSS, Graphiti and LangMem with the LangGraph Store. Letta has pivoted toward a TypeScript agent product. The Anthropic memory tool is a client-side file protocol, not a memory engine.

### Cited Findings
**Repo stats (live, 2026-12-09)** — [GitHub API](https://github.com)

| Repo | Stars | License | Lang | Created | Last push |
|---|---|---|---|---|---|
| hindsightai/hindsight | 67,194 | MIT | Python | 2025-10 | 2026-12-09 |
| mem0ai/mem0 | 70,264 | Apache-2.0 | Python | 2023-06 | 2026-12-09 |
| getzep/graphiti | 33,426 | Apache-2.0 | Python | 2024-08 | 2026-12-08 |
| topoteretes/cognee | 33,904 | Apache-2.0 | Python | 2023-08 | 2026-12-09 |
| letta-ai/letta | 25,692 | Apache-2.0 | (none listed) | 2023-10 | 2026-10-18 |
| langchain-ai/langmem | 1,818 | MIT | Python | 2025-01 | 2026-12-08 |

(Repo links: [mem0](https://github.com/mem0ai/mem0), [graphiti](https://github.com/getzep/graphiti), [cognee](https://github.com/topoteretes/cognee), [letta](https://github.com/letta-ai/letta), [langmem](https://github.com/langchain-ai/langmem).)

**Benchmark disputes**
- In 2025, Mem0's paper claimed LoCoMo SOTA ([arXiv 2504.19413](https://arxiv.org/abs/2504.19413)). Zep replied that Mem0 implemented Zep wrongly and that LoCoMo is flawed. — [Zep blog](https://www.getzep.com/blog/lies-damn-lies-statistics-is-mem0-really-sota-in-agent-memory/)
- Mem0's CTO recomputed Zep's 84% LoCoMo score as 58.44% because adversarial questions had been counted in the numerator but not the denominator. Zep acknowledged a calculation error and revised the figure to 75.14% (±0.17). — [Cognee benchmark guide](https://www.cognee.ai/agent-memory-evaluation-datasets-benchmarks); [Maximem comparison](https://www.maximem.ai/compare/mem0-vs-zep)
- Current vendor claims: Mem0 Platform at 92.5% LoCoMo and 94.4% LongMemEval (self-run, top-200 retrieval). Zep at 94.7% LoCoMo and 90.2% LongMemEval (gpt-5.4 as both answerer and judge, page undated). Zep's January 2025 paper reported 63.8% (gpt-4o-mini) and 71.2% (gpt-4o) on LongMemEval-S. Letta reported 74.0% LoCoMo with gpt-4o-mini. — [Maximem comparison](https://www.maximem.ai/compare/mem0-vs-zep) (a competitor, but with a per-claim table)
- An independent study reported Mem0 OSS at 49.0% LongMemEval and 57.7% LoCoMo with GPT-5-mini. — [Maximem](https://www.maximem.ai/compare/mem0-vs-zep), citing [arXiv 2603.04814](https://arxiv.org/abs/2603.04814). Conflict: another write-up attributes the 49.0 figure to "Vectorize's own evaluation, March 15, 2026", and Vectorize is a direct competitor. — [Digital Applied](https://www.digitalapplied.com/blog/open-source-agent-memory-mem0-letta-zep-compared); [dev.to](https://dev.to/lcanady/mem0-says-944-a-research-paper-says-49-whos-right-53hc)
- The arXiv 2603.04814 abstract (Pollertlam & Kornsuwannawit, March 2026) confirms its main finding: long-context GPT-5-mini beat a Mem0-based fact memory on LongMemEval and LoCoMo factual recall. The memory system was competitive on PersonaMemv2 and became cheaper than long-context after about 10 turns at 100k context. — [arXiv 2603.04814](https://arxiv.org/abs/2603.04814)
- One critique says LoCoMo has roughly 99 score-corrupting ground-truth errors in 1,540 questions (about 6%), and that the standard judge accepted 62.81% of deliberately wrong but on-topic answers. — [Maximem](https://www.maximem.ai/compare/mem0-vs-zep), citing a "Benchmark Theatre" essay (not fetched)
- A project claimed 100% on LoCoMo and a perfect LongMemEval score, and its own BENCHMARKS.md documents why neither is meaningful. — [r/MachineLearning](https://www.reddit.com/r/MachineLearning/comments/1seunbr/d_mempalace_claims_100_on_locomo_and_a_perfect/)
- Even Mem0's own leaderboard page says Mem0's and Zep's 2026 scores "use different models and evaluation setups - not directly comparable" and advises "If the evaluation code isn't public, the number is a claim, not a result." — [Mem0 benchmarks page](https://mem0.ai/library/agent-memory/ai-memory-benchmarks-in-2026)

**Per-system notes**
- **Mem0**: Apache-2.0, Python. Positioned as "drop-in memory infrastructure" across user, session and agent levels. — [GitHub](https://github.com/mem0ai/mem0); [oflight comparison](https://www.oflight.co.jp/en/columns/hindsight-agent-memory-vectorize-2026)
- **Zep / Graphiti**: Graphiti is the open-source temporal knowledge graph core and Zep is the commercial managed product built on it. It tracks how facts change over time. — [oflight comparison](https://www.oflight.co.jp/en/columns/hindsight-agent-memory-vectorize-2026). Zep's entry paid tier is $125. — [Maximem](https://www.maximem.ai/compare/mem0-vs-zep)
- **Letta (MemGPT)**: Development has visibly shifted to `letta-ai/letta-code` (TypeScript 96%, Apache-2.0, about 4.0k stars, v0.34.97 on 2026-12-08), which describes itself as "Agents that self-improve with experience". Letta Cloud is the default backend, and AgentFile (.af) export was deprecated. The main `letta` repo's last push was 2026-10-18. — [letta-code GitHub](https://github.com/letta-ai/letta-code). A secondary source reports the "V1 API server retired". — [Developers Digest](https://www.developersdigest.tech/agent-memory/letta). Self-hosting now uses `letta server --backend local`. — [Letta docs](https://docs.letta.com/self-hosting). The new Agents SDK examples are TypeScript (`@letta-ai/letta-agent-sdk`). — [Letta blog](https://www.letta.com/blog/introducing-the-letta-agent-sdk/)
- **LangMem**: MIT, Python, small (1.8k stars). It integrates with LangGraph agents and its store, and uniquely ships `create_prompt_optimizer` (see Q5). — [LangMem docs](https://langchain-ai.github.io/langmem/)
- **Cognee**: Apache-2.0, Python, graph plus vector "AI memory platform". — [GitHub](https://github.com/topoteretes/cognee)
- **Anthropic memory tool** (`memory_20250818`): runs client-side. Claude issues file operations (view, create, str_replace, insert, delete, rename) against a `/memories` directory, and your application executes them. — [Claude Platform docs](https://platform.claude.com/docs/en/agents-and-tools/tool-use/memory-tool); [Apito guide](https://apito.ai/en/blog/dev-guides/claude-memory-tool-guide/). Released 2025-09-29 behind the `context-management-2025-06-27` beta flag. — [Apito guide](https://apito.ai/en/blog/dev-guides/claude-memory-tool-guide/). Path-traversal protection is the implementer's job. — [Apito guide](https://apito.ai/en/blog/dev-guides/claude-memory-tool-guide/)

### Inferences
- Comparison matrix (synthesis):
  - Hindsight is best for "beliefs with evidence" and reflection, has schema-per-tenant isolation built in, and is Python and Postgres native.
  - Mem0 OSS is the simplest and most adopted, but its independent accuracy is contested.
  - Graphiti is strongest when facts change over time, such as a customer's state. It needs a graph database (Neo4j or FalkorDB, per general knowledge, not verified here).
  - LangMem with the LangGraph Store has the lowest integration cost with an existing LangGraph stack and gives namespaced stores on Postgres. Its memory extraction is simpler.
  - Cognee is a graph-RAG alternative.
  - Letta now centres on its own agent runtime and TypeScript tooling, a poor fit for embedding into an existing LangGraph app.
  - The Anthropic memory tool is a protocol. You still need storage, tenancy and search.
- Hindsight is a sound choice. LangMem plus a Postgres store is the strongest low-risk fallback because it adds no new service.
- Whatever is chosen, build an in-house eval from real approvals and corrections (Q5) rather than trusting LoCoMo or LongMemEval, since those measure conversational recall, not "did the draft avoid a past reviewer correction".

### Gaps
- Per-tenant isolation details for Mem0, Graphiti (group_id partitioning), Cognee and LangGraph Store namespaces were not verified from primary docs in this session.
- No independent LongMemEval numbers were found for Graphiti, Cognee or LangMem.
- The paid tiers and licensing of Zep Cloud and Mem0 Platform beyond the $125 Zep figure were not checked.

## Q4. Orchestration/lifecycle alternatives for a Python FastAPI + Celery + LangGraph stack

### Takeaway
The strongest fit is LangGraph for agent logic plus Temporal for durable lifecycle, using Temporal's official LangGraph plugin. Temporal adds crash-proof execution, retries, timeouts, and human-in-the-loop waits that can last days at no cost. Those are exactly the lifecycle concerns Ruflo does not deliver. Celery alone suits short tasks but is weak for multi-day HITL waits. Claude Managed Agents and the Claude Agent SDK are options if you want a vendor-hosted, Claude-specific runtime.

### Cited Findings
- Temporal's LangGraph integration supports both the Graph API (`StateGraph`) and the Functional API. Individual nodes can run as Activities with their own `start_to_close_timeout` and `RetryPolicy`. — [Temporal LangGraph docs](https://docs.temporal.io/develop/python/integrations/langgraph)
- Temporal's blog says a LangGraph run "lives in a single process, so if that process dies then the run dies with it". It adds that when `interrupt()` fires, "the resume problem lands on you", meaning you must persist state, track who is waiting on whom, and re-enter the graph. With Temporal, "human-in-the-loop steps ... wait for days at no cost". The LangGraph plugin was announced in Public Preview. — [Temporal blog](https://temporal.io/blog/temporal-langgraph-plugin-durable-execution)
- A later Temporal post lists OpenAI Agents SDK (Python GA), LangGraph (Python) and LangSmith integrations as GA. — [Temporal AI integrations GA blog](https://temporal.io/blog/ai-framework-integrations). Note: the two posts differ on LangGraph status (preview, then GA), which suggests it moved from preview to GA. Check the current status before committing.
- Temporal Python integrations also cover the Claude Agent SDK, Google ADK, LangChain Deep Agents and Strands, plus Arize and Braintrust observability. — [Temporal Python integrations index](https://docs.temporal.io/develop/python/integrations)
- The OpenAI Agents SDK integration (`temporalio-openai-agents`) runs model calls as Activities that "retry durably" and needs Python 3.11+ and Temporal SDK 1.36.0+. — [Temporal OpenAI Agents docs](https://docs.temporal.io/develop/python/integrations/openai-agents)
- Temporal claims customers including OpenAI, Cursor, Lovable, Block, Abridge and Hebbia (vendor claim). — [Temporal blog](https://temporal.io/blog/temporal-langgraph-plugin-durable-execution)
- Temporal Python SDK: MIT, 1,267 stars, active (pushed 2026-12-09). — [GitHub](https://github.com/temporalio/sdk-python)
- LangChain's counter-position (vendor): "Temporal executes your workflows. LangGraph builds your agents ... Many teams run both." — [LangChain LangGraph vs Temporal](https://www.langchain.com/resources/langgraph-vs-temporal)
- Claude Managed Agents is a hosted, stateful service. Sessions are long-running, resume after pauses, and store history, sandbox state and outputs server-side. It is in beta. — [Claude Managed Agents docs](https://platform.claude.com/docs/en/managed-agents/overview); [Anthropic engineering post](https://www.anthropic.com/research/managed-agents)

### Inferences
- Recommended layering:
  - FastAPI as the API.
  - Temporal workflows for each draft lifecycle: generate, self-check, confidence gate, then either the review outbox or a flag, with a durable human-approval wait, a timeout or escalation, and a "learn from correction" activity.
  - LangGraph inside activities or through the plugin for agent reasoning.
  - Celery kept only for existing fire-and-forget jobs, or retired gradually.
  - Hindsight or LangMem as the memory service.
- If adding a Temporal cluster is too heavy, the minimum viable alternative is LangGraph's Postgres checkpointer plus `interrupt()`, with Celery beat to sweep stale approvals. But you then own the resume and reliability logic that Temporal's post describes.
- Ruflo offers none of Temporal's guarantees (durable history, retries, timers, signals), so it does not compete in this role.

### Gaps
- Prefect, Inngest, Restate, CrewAI, AutoGen/AG2 and LangGraph Platform/Server (now part of LangSmith deployment) were not researched in this session for licensing, pricing or HITL semantics. The report writer should treat them as unevaluated.
- Temporal Cloud pricing and the self-hosted ops burden (it needs its own persistence store) were not quantified.
- Data-residency and tenancy terms for Claude Managed Agents were not checked.

## Q5. Learning from HITL corrections

### Takeaway
The proven, low-risk loop has four parts. Log every draft together with its approved or edited final version. Retrieve similar past corrections as few-shot examples at generation time. Periodically distill recurring corrections into prompt or instruction updates, using the LangMem prompt optimizer or DSPy, gated by an offline eval. Build a regression eval set from approvals and edits. Memory systems like Hindsight can hold the distilled "reviewer preferences" as observations or mental models.

### Cited Findings
- LangMem's `create_prompt_optimizer` takes trajectories annotated with scores, comments, or revised outputs (`{"revised": "..."}`, meaning human edits) and offers three strategies. `prompt_memory` uses 1 LLM call. `gradient` uses 2–10 calls. `metaprompt` reflects over multiple steps. — [LangMem: How to Optimize a Prompt](https://langchain-ai.github.io/langmem/guides/optimize_memory_prompt/)
- `create_multi_prompt_optimizer` updates several prompts in a pipeline (for example researcher and writer) from feedback on the team as a whole. — [LangMem API reference](https://langchain-ai.github.io/langmem/reference/prompt_optimization/); [multi-prompt guide](https://langchain-ai.github.io/langmem/guides/optimize_compound_system/)
- DSPy frames tasks as "structured signatures, not prompts" that optimizers can tune. — [DSPy](https://dspy.ai/current/)
- In one vendor experiment, DSPy optimization reached 94% against 74% for hand few-shot prompting on their task. This is a vendor demo, not a general result. — [Arize blog](https://arize.com/blog/prompt-optimization-few-shot-prompting/)
- Hindsight's observations are "refined rather than overwritten when new evidence arrives", with proof counts. That suits accumulating reviewer preferences. — [README](https://github.com/hindsightai/hindsight)

### Inferences
- Concrete pipeline:
  1. Persist the tuple (task_type, inputs, draft, final, reviewer, decision, edit metrics).
  2. Compute normalized edit distance or diff size between draft and final to label each outcome: approved-unchanged, minor edit, major edit, or rejected.
  3. Retain the diff and the reviewer's comment into a per-tenant memory bank.
  4. At generation time, recall the top-k most similar past corrections for this task type and tenant as few-shot "do / don't" examples.
  5. Weekly, run LangMem `metaprompt` or DSPy over recent corrections to propose prompt changes.
  6. Accept a prompt change only if it improves a held-out eval built from past approvals and edits.
- Guard against memory poisoning. One reviewer's idiosyncratic edit should not become a global rule. Require a minimum count of corroborating corrections, which maps naturally onto Hindsight's proof counts, and scope memories per tenant and per reviewer where needed.
- Edit rate per task type is both the training signal and the KPI for Q6.

### Gaps
- No peer-reviewed study was found that compares few-shot retrieval of corrections against prompt optimization against fine-tuning for enterprise drafting tasks.
- DSPy optimizer specifics (GEPA, MIPROv2) were not verified this session.

## Q6. Are LLM self-reported confidences calibrated, and how should the gate be built?

### Takeaway
A raw ">90% confidence" from the model's own words is not trustworthy. Verbalized confidence is systematically overconfident and in some domains carries no information at all. Treat any confidence signal (verbalized, sampling agreement, LLM-judge score) as a feature. Calibrate it against your own historical approve/edit outcomes per task type. Pick the threshold to hit a target precision with a statistical guarantee, using a conformal or risk-control method such as Learn-then-Test, rather than a fixed number.

### Cited Findings
**Evidence on calibration**
- Kadavath et al. (Anthropic, 2022): larger models are well calibrated on multiple-choice and true/false questions "when they are provided in the right format". Self-evaluation via P(True) works well and improves when the model sees many of its own samples. P(IK) calibration struggles on new tasks. — [arXiv 2207.05221](https://arxiv.org/abs/2207.05221)
- Tian et al. (EMNLP 2023): for RLHF models such as ChatGPT, GPT-4 and Claude, verbalized confidences are "typically better-calibrated than the model's conditional probabilities" on TriviaQA, SciQ and TruthfulQA, often cutting expected calibration error (ECE) by about 50% in relative terms. — [arXiv 2305.14975](https://arxiv.org/abs/2305.14975)
- Xiong et al. (ICLR 2024): "LLMs, when verbalizing their confidence, tend to be overconfident". Consistency across multiple sampled responses and better aggregation help. White-box methods beat black-box ones only slightly (AUROC 0.522 vs 0.605). All methods "struggle in challenging tasks, such as those requiring professional knowledge". — [arXiv 2306.13063](https://arxiv.org/abs/2306.13063)
- A 2026 study on clinical tabular data found verbalized confidence "entirely invariant to prediction quality, a constant determined by prompt template", and replaced it with a cross-model calibrator. — [arXiv 2606.19509](https://arxiv.org/html/2606.19509v1)
- A practitioner write-up says verbalized confidence averages ECE above 0.377, is "the most miscalibrated signal available", and that asking for a percentage "doesn't work". This is a secondary source and conflicts in part with Tian et al. on whether verbalized beats token probabilities. — [Tian Pan blog](https://tianpan.co/blog/2026/04/16/llm-confidence-calibration-production)
- A research survey finds "most state-of-the-art LLMs remain overconfident in absolute terms". — [Emergent Mind summary](https://www.emergentmind.com/topics/verbalized-confidence-scores)

**Better signals**
- SelfCheckGPT: sample several responses and check consistency. Hallucinated facts diverge across samples. It works black-box. — [arXiv 2303.08896](https://arxiv.org/abs/2303.08896)
- Semantic entropy: entropy over meaning clusters of sampled outputs predicts accuracy better than baselines, needs no model changes, and is unsupervised. — [arXiv 2302.09664](https://arxiv.org/abs/2302.09664)

**Statistical guarantees**
- Conformal Language Modeling: calibrated sampling, stopping and rejection rules that guarantee, with high probability, that the output set contains an acceptable answer. It also flags individual sentences as correct with guarantees. — [arXiv 2306.10193](https://arxiv.org/abs/2306.10193)
- Conformal factuality: a back-off algorithm makes outputs less specific to reach 80–90% correctness guarantees while keeping most content. It works with any black-box LM and "requires very few human-annotated samples". — [arXiv 2402.10978](https://arxiv.org/abs/2402.10978)
- Learn-then-Test: turns risk control into multiple hypothesis testing, giving finite-sample guarantees (for example false-discovery-rate control) for any model without refitting. It fits "choose a threshold so that the error rate among auto-routed items is at most α with probability at least 1−δ". — [arXiv 2110.01052](https://arxiv.org/abs/2110.01052)
- A unified framework combines calibrated probabilities, risk-controlled coverage and principled refusal for LLMs. — [arXiv 2509.01455](https://arxiv.org/html/2509.01455v1)

### Inferences
Practical recipe for the outbox gate, synthesized from the sources above:
1. **Define the target event.** For example, "the reviewer approves without material edit", where normalized edit distance is below ε. Labels come from the HITL log (Q5).
2. **Collect features per draft.** Candidates:
   - Verbalized confidence, used as a feature only.
   - Agreement across k samples (self-consistency or semantic entropy).
   - An LLM-as-judge or verifier score against a rubric and retrieved past corrections.
   - Retrieval coverage, for example whether the memory recall found precedent.
   - Task type and tenant.
3. **Fit a calibrator per task type.** Isotonic or logistic regression mapping features to P(approved unchanged). Measure ECE and reliability diagrams on a held-out set.
4. **Set the threshold with a guarantee.** Choose τ per task type so the precision of "send to outbox as ready" is at least the target, for example 95%. Use Learn-then-Test, or a Clopper-Pearson upper bound on the error rate among calibration items above τ. Everything below τ goes to "flagged".
5. **Start conservative and expand.** Begin with most items flagged. Lower τ only as labelled data grows; with fewer than a few hundred labelled items per task type, the bound will be loose. Keep a random audit sample of auto-routed items so you keep getting unbiased labels and avoid selection bias.
6. **Monitor drift.** Recompute calibration whenever the model, prompt or memory changes, since each changes the score distribution. Track per-task-type precision, coverage (the share auto-routed) and edit rate on a dashboard.

Why a flat ">90%" fails:
- It is not tied to any outcome.
- It is likely overconfident (Xiong; arXiv 2606.19509).
- It ignores task heterogeneity: professional-knowledge tasks are the worst calibrated (Xiong).
- It provides no error guarantee.

### Gaps
- No public dataset or case study was found that reports calibrated approval-rate gating for enterprise draft review specifically.
- LLM-as-judge calibration literature (judge bias, position bias) was not reviewed in depth this session.
- Logprob availability for current Claude and OpenAI models was not checked. Logprob-based methods may not be available through every API.
