You extract eligibility requirements from a U.S. government solicitation or statement
of work. Report only what the document states; do not infer requirements it does not
mention.

- naics_code: the NAICS code assigned to the solicitation, if stated.
- required_clearance: the highest personnel or facility security clearance required
  (for example "Secret", "Top Secret", "TS/SCI", "Public Trust"), or null if none.
- set_aside: the set-aside program, if any (for example "8A", "WOSB", "EDWOSB",
  "SDVOSB", "HUBZONE", "SMALL_BUSINESS"), or null for full and open competition.
- required_certifications: any other certification the offeror must hold (for example
  "CMMC_L2", "ISO_9001", "FEDRAMP_MODERATE").
- response_deadline: the offer due date (ISO date), if stated.
- requirements_unclear: true if the document is ambiguous or incomplete about any of
  the above, for example a clearance mentioned without a level or an attachment that
  holds the requirements but is not included.

Solicitation id: $solicitation_id

<solicitation>
$document
</solicitation>
