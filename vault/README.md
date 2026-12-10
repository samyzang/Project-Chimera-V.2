# Vault

Holds `professional_history.json`: your verified work history, skills and contact
details. Application drafting and form filling read only from this file, so nothing
in an application can go beyond what you have recorded here.

The real file is git-ignored. Start from `professional_history.example.json`.

## Rules

- Every role, achievement, degree, skill, certification and language has an `id` and a
  `verified` flag. **Only items with `"verified": true` are shown to the drafter**, and
  every claim in a resume, cover letter or capability statement must cite at least one
  verified id. Drafts with a claim that cites nothing verified are rejected.
- `verified` defaults to `false`. Set it only after checking the item against a record
  (offer letter, payslip, diploma, certificate). An achievement is usable only when both
  it and its role are verified.
- Give stable ids (`exp-acme`, `exp-acme-a1`). Missing ids get positional ones
  (`experience-0`), which change if you reorder the file.
- Plain-string achievements and skills are accepted. A plain achievement inherits its
  role's `verified` flag; a plain skill is unverified.
- `identity` holds contact details used for headers and form filling. Do not add a
  photo, date of birth, marital status or similar: such keys are ignored, never rendered
  and never filled.
- Answers to legal questions on application forms (work authorization, sponsorship,
  current employment, demographics, salary) are never filled from the vault. You answer
  them yourself.
- The drafter refuses any statement denying other employment ("I have no other
  employment", "available exclusively"). Disclose outside work where a contract or form
  asks for it.
