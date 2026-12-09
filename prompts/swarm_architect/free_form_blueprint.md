No vetted template fits this engagement, so design a workflow graph. A human will
inspect and approve it before it ever runs, and it is held to stricter limits than
templates.

- agents: the personas the work needs. State each one's responsibilities and quality
  bar. Agents may hold only read-only tools from the tool list (external_write=false),
  and no agent may combine reads_private, untrusted_source and external_write tools.
  Use model "default".
- tools: only tools from the tool list, with exactly the labels shown. Credentials are
  environment-variable names in secret_refs, never values.
- nodes: kind "agent" for drafting, planning or verifying; kind "reader" (agent with no
  tools) to digest untrusted incoming messages into a label; kind "tool" to run a tool on
  the current draft; kind "human_approval" where the human decides. Include one
  human_approval node with purpose "clarification" and route needs_clarification to it.
- edges: conditions come only from the allowed vocabulary. Agents: done, verified,
  not_verified, needs_clarification, max_iterations_reached. Readers: the triage labels
  or needs_clarification. Human approval: approved, changes_requested, rejected,
  max_iterations_reached. Tool nodes: unconditional only. A node either has one
  unconditional edge or only conditional ones.
- Every path to END passes a human_approval node. An external_write tool node may only
  be entered from a review human_approval node's "approved" edge.
- Every loop needs a node with max_iterations (at most 3) and a max_iterations_reached
  edge that leaves the loop. A fan-out needs max_width (at most 4).
- At most 12 nodes. ids are snake_case.

Employment type: $employment_type
Role: $role at $company

<tools>
$tools
</tools>

<job_description>
$job_description
</job_description>

<onboarding_documents>
$onboarding_documents
</onboarding_documents>

<initial_tasks>
$initial_tasks
</initial_tasks>

<lessons_from_past_reviews>
$lessons
</lessons_from_past_reviews>
