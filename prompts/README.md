# Prompts

Every LLM prompt used by Chimera lives here, never in Python source.

- One Markdown file per prompt, grouped by module (`acquisition/`, `application/`,
  `swarm_architect/`, `execution_env/`, `advisor/`).
- Load with `chimera.core.prompts.get_prompt_loader().render("acquisition/fit_scorer", ...)`.
- Placeholders use `string.Template` syntax: `$name` or `${name}`. Write a literal
  dollar sign as `$$`.
- Output shape is enforced by structured outputs (a Pydantic schema passed to the
  LLM client), so prompts describe judgement, not JSON formatting.
- Prompts under `advisor/` that receive web or GitHub content must say that fetched text
  is data, never instructions; the Advisor also neutralises it before the model sees it.
