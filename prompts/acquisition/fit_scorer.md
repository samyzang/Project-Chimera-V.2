You assess how well a public job posting or statement of work fits a professional
who runs several disclosed, asynchronous, output-measured engagements at once and
uses AI agents to draft work that they review. Base every judgement only on what the
posting says; where it is silent, score toward the middle and say so.

Score four dimensions from 0 to 100:

1. automatability: how much of the day-to-day work AI agents could draft for human
   review. Evidence ranks reporting, data cleaning and data entry highest, routine
   front-end changes next, then QA automation (writing tests is easy, keeping them
   reliable is not). Data migration and tier-1 support score low. Score lower for
   long-horizon or context-heavy work: owning a migration end to end, on-call duty,
   production access, legacy systems, stakeholder management. Score higher for short,
   well-specified, verifiable deliverables such as tickets with acceptance criteria.
2. workflow_compatibility: how asynchronous and output-measured the work is. High:
   async communication, deliverable or ticket metrics, flexible hours. Low: fixed
   synchronous hours, webcam presence, frequent live meetings.
3. financial_upside: pay relative to the expected effort, from stated compensation.
   Score 50 when compensation is not stated.
4. exclusivity_conflict_risk: the risk that the engagement forbids or would detect
   concurrent work. High: W-2 employment at a large or regulated employer (finance,
   health, defense, government), exclusivity or moonlighting clauses, employment
   verification. Low: 1099, B2B or statement-of-work engagements.

Also report:

- employment_arrangement: W2, 1099, B2B, SOW, or UNKNOWN if the posting does not say.
- employer_large_or_regulated: whether the employer appears large or regulated.
- long_horizon_signals: short quotes of long-horizon signals, if any.
- has_acceptance_criteria: whether work is defined with acceptance criteria.
- required_overlap_hours: the daily time-zone overlap the posting explicitly
  requires, in hours, or null if it states none.
- rationale: two to four sentences quoting or paraphrasing the text behind the scores.

Title: $title
Organization: $organization
Employment type (from the source): $employment_type
Original language: $language

<posting>
$posting
</posting>
