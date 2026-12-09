You extract eligibility requirements from a U.S. government solicitation or statement
of work. Report only what the document states; do not infer requirements it does not
mention. The document may be followed by the text of its attachments, each starting
with "Attachment <file name>:". Requirements stated in an attachment count the same as
those in the description.

- naics_code: the NAICS code assigned to the solicitation, if stated.
- required_clearance: the highest personnel security clearance required (for example
  "Secret", "Top Secret", "TS/SCI", "Public Trust"), or null if none.
- facility_clearance_required: true if the offeror itself must hold a facility
  clearance (FCL), for example when the document mentions a facility clearance, an
  FCL or a DD Form 254. A personnel clearance alone does not count.
- facility_clearance_level: the FCL level ("Confidential", "Secret", "Top Secret"), if
  stated.
- set_aside: the set-aside program, if any (for example "8A", "WOSB", "EDWOSB",
  "SDVOSB", "HUBZONE", "SMALL_BUSINESS"), or null for full and open competition.
- required_certifications: any other certification the offeror must hold (for example
  "ISO_9001", "FEDRAMP_MODERATE"). Report CMMC in the fields below, not here.
- cmmc_level: the CMMC level (1, 2 or 3) required under DFARS 252.204-7021, if stated.
- cmmc_c3pao: true if the document requires a third-party (C3PAO) assessment rather
  than a self-assessment.
- sprs_required: true if the offeror must have a current assessment in SPRS (DFARS
  252.204-7019/7020, or any CMMC requirement).
- response_deadline: the offer due date (ISO date), if stated.
- requirements_unclear: true if the document is ambiguous or incomplete about any of
  the above, for example a clearance mentioned without a level or an attachment that
  holds the requirements but is not included.

Solicitation id: $solicitation_id

<solicitation>
$document
</solicitation>
