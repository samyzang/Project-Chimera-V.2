Choose the vetted template from the catalogue (after the engagement details) that best
fits this engagement's daily work and fill in its parameters.

- Set use_template to true, give template_id and template_version from the catalogue,
  and put the parameters in parameters_json as one JSON object that matches the
  template's parameter schema exactly (no extra keys).
- Write personas and criteria that state the role's real responsibilities, conventions
  and quality bar, drawn from the engagement material and the lessons below.
- Keep max_iterations small (1 to 3). Name a deliver_tool only when the work is a reply
  that goes back to where it came from; otherwise leave it out.
- Agents may hold only read-only tools from the tool list. Never give an agent a tool
  with external_write=true.
- Set use_template to false only if no template can do the work at all, and explain
  why in rationale.

Employment type: $employment_type
Role: $role at $company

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
