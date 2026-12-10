# Legal, Contractual and Professional Risks of Job Stacking ("Overemployment") with AI Agents, and Compliance Guardrails for Supporting Software

Not legal advice. Research current as of 2026-12-09. Research budget limited (15 tool calls); some statute texts were not re-fetched in this session and are flagged where so.

## 1. Is holding multiple full-time W-2 jobs illegal in the US? State off-duty protections and typical contract clauses

### Takeaway
Holding several jobs at once is not in itself illegal in any US state; the legal risk comes from (a) breaching contract or policy (exclusivity, disclosure, conflict of interest, confidentiality, IP assignment), which in at-will states lets the employer fire you, and (b) fraud when you certify time you did not work. A handful of states (CA, CO, NY, ND, LA) limit firing for lawful off-duty conduct, but every such law has a conflict-of-interest/business-interest carve-out and does not protect work done during the other employer's paid hours.

### Cited Findings
- Working a second job is lawful in every US state; the real question is whether an employer can prohibit it or fire someone for it, and in most at-will states it can, because an outside-employment policy is a lawful reason for termination. — [HiveDesk glossary, citing Workplace Fairness](https://www.hivedesk.com/glossary/moonlighting); [Workplace Fairness](https://www.workplacefairness.org/off-duty-conduct/)
- Workplace Fairness identifies California, Colorado, Louisiana, New York and North Dakota as having laws protecting employees from termination for lawful outside activities, "any conduct that does not conflict with the employer's business"; each has a conflict-of-interest exception (working for a competitor, using confidential information, or performance impairment can still be grounds for discipline). — [HiveDesk glossary](https://www.hivedesk.com/glossary/moonlighting)
- Colorado's statute allows employer action where the restriction relates to a bona fide occupational requirement or is needed to avoid a conflict of interest. — [HiveDesk glossary](https://www.hivedesk.com/glossary/moonlighting); statute: [C.R.S. 24-34-402.5 (Colorado legislature)](https://leg.colorado.gov/) (text not re-fetched in this session)
- California Labor Code 96(k) lets the Labor Commissioner take assignment of claims for loss of wages from demotion/discharge for "lawful conduct occurring during nonworking hours away from the employer's premises," but courts have read it narrowly. — [HiveDesk glossary](https://www.hivedesk.com/glossary/moonlighting); statute: [Cal. Lab. Code 96 (leginfo)](https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=LAB&sectionNum=96) (not re-fetched)
- New York Labor Law 201-d protects "legal recreational activities," political activities and legal use of consumable products off-hours, with an exception for activity creating a material conflict of interest with the employer's business. — [NY Senate, Labor Law 201-d](https://www.nysenate.gov/legislation/laws/LAB/201-D) (text not re-fetched in this session; a gov-index search attempt failed)
- Nolo (updated 27 Aug 2026): non-compete or exclusivity clauses may prohibit outside work entirely; "charging two employers for the same hours can trigger termination and criminal charges"; many employers require disclosure or ban second jobs; state off-duty laws offer limited, uneven protection. — [Nolo](https://www.nolo.com/legal-encyclopedia/can-my-employer-fire-me-for-working-a-second-job.html)
- Venable (June 2026 employer alert): overemployment is "not inherently improper" but raises timekeeping, confidentiality, performance and conflict-of-interest issues; employers are advised to require written disclosure, periodic certifications or advance approval of outside work; to bar use of company time, equipment, systems, "employer-provided subscriptions, software, and licenses" for another employer; and to define confidential information broadly. Venable notes some jurisdictions, including the District of Columbia, limit an employer's ability to prohibit certain employees from working for another employer, and that state non-compete/off-duty laws may limit blanket bans. — [Venable LLP, "Moonlighting or Two-Timing?" (11 June 2026)](https://www.venable.com/insights/publications/2026/06/moonlighting-or-two-timing-practical-steps-for)
- Venable also flags joint-employment risk where the second job is with an affiliate, staffing agency, contractor or business partner, and recommends consistent enforcement to avoid discrimination/retaliation claims. — [Venable](https://www.venable.com/insights/publications/2026/06/moonlighting-or-two-timing-practical-steps-for)
- California Labor Code 2870: an employment-agreement invention-assignment clause "shall not apply to an invention that the employee developed entirely on his or her own time without using the employer's equipment, supplies, facilities, or trade secret information," except inventions that relate to the employer's business or anticipated R&D, or result from work performed for the employer. — [Cal. Lab. Code 2870 (leginfo)](https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=LAB&sectionNum=2870)
- Courts apply 2870 strictly: in Iconix v. Tokuda, the exception applied only if the work was done "entirely on their own time" and "entirely without use of" employer equipment. — [Iconix, Inc. v. Tokuda (N.D. Cal.)](https://www.courtlistener.com/opinion/2387839/iconix-inc-v-tokuda/); see also [Core Optical Technologies v. Nokia (Fed. Cir. 2024)](https://law.justia.com/cases/federal/appellate-courts/cafc/23-1001/23-1001-2024-05-21.html) interpreting the "entirely-own-time" language.
- California Business & Professions Code 16600 voids most non-competes (relevant to clauses restricting work for others). — [Cal. B&P 16600 (leginfo)](https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=BPC&sectionNum=16600) (not re-fetched; cited in the Fed. Cir. case list at [govinfo](https://www.govinfo.gov/content/pkg/USCOURTS-ca13-19-02323/pdf/USCOURTS-ca13-19-02323-0.pdf))

### Inferences
- For overemployed people the decisive document is the individual employment agreement + handbook (exclusivity, outside-activity disclosure, conflict-of-interest, IP assignment, confidentiality), not criminal law. Off-duty statutes almost never help when the "off-duty" activity is another job performed during the first employer's working hours.
- California 2870 protection is likely lost when work for Employer B is done on Employer A's laptop, during A's paid hours, or using A's paid AI/software licenses, so a tool that mixes resources across engagements can push IP into the wrong employer's hands.
- Outright full-time exclusivity clauses are generally enforceable as conditions of employment in at-will states (breach = termination), even where post-employment non-competes are void.

### Gaps
- Full verified text of NY 201-d, Colo. 24-34-402.5, N.D.C.C. 14-02.4-03, Cal. Lab. Code 98.6 and B&P 16600.5 was not re-fetched in this session; the report writer should treat those statute summaries as background confirmed only via secondary sources.
- No reliable data found on how often US employers include explicit "full-time exclusivity" clauses versus disclosure-only clauses.

## 2. Enforcement: terminations, lawsuits and criminal cases (salaried vs. hourly)

### Takeaway
Criminal cases cluster around false time certifications, mostly in government or government-funded jobs: wire fraud (federal) and grand larceny (state). Private-sector exposure is mostly termination and reputational blow-up (e.g., the 2025 Soham Parekh case). The legal line is certification: billing or attesting to the same hours for two payers is the conduct that gets prosecuted.

### Cited Findings
- US v. Almonor (E.D. Va., Case No. 1:26-cr-45): on 1 April 2026, a human-resources specialist pled guilty to wire fraud for submitting timecards certifying full-time work during overlapping hours (May 2022 to ~April 2025) for a private company, TSA, HUD, ATF, FDA and the Air Force Reserves. She "commonly submitted timecards for full-time work at three positions simultaneously, attesting to having worked 120 hours or more in single 40-hour periods," kept at least three work laptops open "to falsely represent ... that she was online and working full-time solely for each of them," and applied to agencies claiming to be unemployed. Loss of at least $291,905; up to 20 years possible; TSA complaints that she was unreachable triggered the investigation. — [DOJ USAO-EDVA press release](https://www.justice.gov/usao-edva/pr/teleworkaholic-pleads-guilty-claiming-work-multiple-government-jobs-once)
- New York State Inspector General: Mehul Goswami, 39, of Latham, arrested on grand larceny charges for allegedly stealing $50,000 by working a second job (Malta) while on the clock for New York State. — [NY Office of the Inspector General (Saratoga Today repost)](https://ig.ny.gov/news/saratoga-today-swindling-state-man-busted-working-second-job-malta-while-clock-new-york-state)
- A DC police officer was accused of fraud for receiving department pay while working a part-time job at the same time. — [NBC4 Washington (YouTube)](https://www.youtube.com/watch?v=iIWh5aFTlrE) (secondary video; details not verified)
- Soham Parekh (2025): founders reported a Mumbai-based engineer working at 3-4+ startups (many Y Combinator-backed) simultaneously; Playground AI's CEO said "we realized pretty quickly that he was working at multiple companies and let him go." Parekh publicly admitted it. Consequence was termination and public exposure, not prosecution. — [TechCrunch (3 July 2025)](https://techcrunch.com/2025/07/03/who-is-soham-parekh-the-serial-moonlighter-silicon-valley-startups-cant-stop-hiring/); [CNBC (5 July 2025)](https://www.cnbc.com/make-it/2025/07/05/soham-parekh-working-many-tech-jobs-at-once-takes-hustle-culture-to-extreme.html)
- Viral 2026 reports of a 29-year-old arrested for holding 11 remote US jobs while living in Italy/Spain/France (~$925k-$1M) circulate only on Instagram/Facebook; one post notes the "trade secrets" angle "appears to be speculation rather than something prosecutors have publicly alleged." — [Instagram](https://www.instagram.com/p/DcGy-3kDvTd/?hl=en); [Facebook](https://www.facebook.com/100094096938401/posts/-29-year-old-11-remote-jobs-925000-a-year-then-an-arresta-29-year-old-man-report/953089021170987/). UNVERIFIED: no DOJ or reputable news source found.
- Nolo summarizes consequences as "termination, civil penalties, and even criminal charges," with criminal exposure tied to charging two employers for the same hours. — [Nolo](https://www.nolo.com/legal-encyclopedia/can-my-employer-fire-me-for-working-a-second-job.html)
- Overemployment community material (e.g., Overemployed.com, r/overemployed) asserts legality; a Reddit-posted lawyer note says no law makes two jobs illegal but contract breach can lead to suits. These are advocacy/anecdotal sources. — [Overemployed.com](https://overemployed.com/legal-to-work-multiple-remote-jobs/); [r/overemployed](https://www.reddit.com/r/overemployed/comments/vcydkn/some_oe_advice_from_a_lawyer/)

### Inferences
- Salaried, output-based roles: the main risk is contract breach/termination, plus possible fraud claims if the person makes false statements (e.g., "I have no other employment" on onboarding forms or conflict certifications).
- Hourly/timecard roles (and any role requiring certification of hours, including most government and government-contractor jobs): certifying overlapping hours is the conduct prosecuted as wire fraud or larceny. Almonor's "three laptops to look online" detail shows that fake presence is cited by prosecutors as evidence of intent.
- Government employment carries extra risk: there are agency inspectors general, mandatory timecard certifications and outside-employment approval rules.

### Gaps
- No systematic data on the number of private-sector overemployment terminations or civil suits; publicized cases are mostly anecdotal.
- Did not locate a 2023-2025 DOJ case specifically about an IT contractor billing two federal contracts for the same hours (searches surfaced firm-level FCA settlements instead; see section 3).

## 3. Federal contracts: T&M/labor-hour billing, False Claims Act, key personnel

### Takeaway
On time-and-materials (T&M) or labor-hour contracts, the government pays per hour actually worked, so an individual billing overlapping hours to two contracts creates potential False Claims Act liability for the contractor (treble damages plus per-claim penalties) and criminal exposure for the individual. Timecard-fraud FCA settlements are well established.

### Cited Findings
- Consolidated Nuclear Security (CNS) paid $18.4 million to resolve FCA allegations that it "knowingly submitted false claims" to NNSA for hours employees recorded but did not actually work at the Pantex plant; CNS got credit for self-reporting. DOJ: "Government contractors who misrepresent hours will be held accountable." — [National Law Review](https://natlawreview.com/article/no-time-fraud-government-contractor-pay-184-million-false-timecard-submissions); [Crowell & Moring](https://www.crowell.com/en/insights/client-alerts/false-claims-act-settlement-illustrates-value-of-disclosure-and-cooperation); [Feldesman](https://www.feldesman.com/federal-contractors-timecard-fraud-results-in-18-4-million-false-claims-act-settlement/)
- Labor mischarging (false hours, wrong labor categories, cross-charging between contracts) is a standard FCA/qui tam theory; red flags include missing timesheet support and transfers of labor between contracts. — [Vertex, False Claims Act 101](https://vertexeng.com/insights/false-claims-act-101/); [McCabe Law, cross-charging](https://whistleblowerlaw.com/cross-charging/); [VSG Law](https://www.vsg-law.com/whistleblower-lawyer-tips/fight-labor-mischarging-fraud-using-qui-tam-law/)
- FCA civil penalties are statutorily "not less than $5,000 and not more than $10,000" per claim, adjusted upward for inflation (plus treble damages). — [HourTimesheet DCAA guide](https://www.hourtimesheet.com/2025/08/21/dcaa-after-hours-time-corrections-fraud-vs-administrative-error-compliance/); statute: [31 U.S.C. 3729](https://www.law.cornell.edu/uscode/text/31/3729) (not re-fetched)
- The Almonor plea involved federal agencies, a private company and military orders together, showing that overlapping government time certifications are prosecuted. — [DOJ USAO-EDVA](https://www.justice.gov/usao-edva/pr/teleworkaholic-pleads-guilty-claiming-work-multiple-government-jobs-once)

### Inferences
- An individual subcontractor or employee on a T&M/labor-hour contract who bills overlapping hours exposes their employer to FCA liability; the employer will likely self-report (as CNS did) and refer the individual.
- Key-personnel clauses (which typically require a named person to be available at a committed level of effort and need government approval for substitution) make undisclosed parallel full-time commitments especially risky. This is not verified against FAR text in this session.
- Software must treat any engagement flagged "government" or "hourly/T&M" as a hard no-overlap zone.

### Gaps
- FAR 52.232-7 (Payments under T&M and Labor-Hour Contracts) and key-personnel clause text were not fetched; the writer should cite them at [acquisition.gov FAR 52.232-7](https://www.acquisition.gov/far/52.232-7) only as a pointer.
- No individual-level FCA case found specific to a contractor employee double-billing two separate federal contracts during 2023-2026.

## 4. Using AI on employer/client work: confidentiality, IP, disclosure, data protection

### Takeaway
The two biggest AI-specific risks are (1) sending employer/client confidential data or trade secrets to third-party LLM APIs against policy (which breaches confidentiality duties and can weaken trade-secret status), and (2) IP: purely AI-generated output is not copyrightable in the US, so deliverables an employer or client expects to own may be partly unprotectable. Employer AI acceptable-use policies vary from outright bans to approved-tool lists.

### Cited Findings
- Samsung (2023): engineers pasted confidential source code and meeting notes into ChatGPT (reportedly three incidents in ~20 days); Samsung banned generative AI on company devices and warned that disclosing company information to generative AI tools could lead to termination. — [Indian Express](https://indianexpress.com/article/technology/artificial-intelligence/samsung-bans-employees-from-using-generative-ai-8587999/); [AdGuard](https://adguard.com/en/blog/samsung-chatgpt-leak-privacy.html); [Program Business](https://programbusiness.com/news/samsung-employees-allegedly-leak-proprietary-information-via-chatgpt/)
- Venable advises that conflict-of-interest policies prohibit using employer "subscriptions, software, and licenses" for another employer, and that confidentiality policies broadly define confidential information and prohibit disclosure to third parties in connection with outside employment. — [Venable](https://www.venable.com/insights/publications/2026/06/moonlighting-or-two-timing-practical-steps-for)
- US Copyright Office, Part 2 report (Copyrightability, January 2025): generative AI outputs "can be protected by copyright only where a human author has determined sufficient expressive elements"; using AI to assist, or including AI material in a larger human-authored work, does not bar copyrightability; if content is entirely AI-generated it cannot be protected; no case for new legislation. — [Library of Congress press release (29-30 Jan 2025)](https://www.loc.gov/item/prn-25-010/copyright-office-releases-part-2-of-artificial-intelligence-report/2025-01-29/); [Copyright Office NewsNet 1060](https://www.copyright.gov/newsnet/2025/1060.html); [Full report PDF](https://www.copyright.gov/ai/Copyright-and-Artificial-Intelligence-Part-2-Copyrightability-Report.pdf)
- Copyright registration guidance requires applicants to disclose more than de minimis AI-generated material, with registration covering only the human author's contribution. — [Part 2 report PDF](https://www.copyright.gov/ai/Copyright-and-Artificial-Intelligence-Part-2-Copyrightability-Report.pdf)

### Inferences
- An AI agent that pulls context from Employer A's repo/Slack into a shared prompt cache, vector store or memory used for Employer B is a cross-employer trade-secret leak, not just a policy breach. Per-engagement isolation is the key control.
- Because purely AI-generated deliverables may not be copyrightable, contracts promising "work made for hire"/full IP assignment may be partly hollow; undisclosed heavy AI use could raise misrepresentation issues in professional-services contracts that warrant originality or personal performance.
- GDPR applies when processing EU employers'/clients' personal data; sending it to an LLM provider without a data processing agreement or a lawful transfer mechanism is likely a breach by the controller (the employer). The employee who does this without authorization breaches the employer's instructions (Art. 29 GDPR principle). Not verified with primary text in this session.

### Gaps
- Did not retrieve specific state rules on AI-use disclosure to clients (e.g., state bar guidance for lawyers, or the Colorado AI Act) in this session.
- No primary source fetched for GDPR articles or EDPB LLM guidance; writer should treat the GDPR inference as unverified.
- No quantitative data found on the share of employers with AI acceptable-use policies.

## 5. Activity/presence monitoring: faking "active" status vs. honest status

### Takeaway
Simulating activity (mouse jigglers, keystroke simulators, multiple laptops kept "online") is treated by employers as misconduct and by prosecutors as evidence of fraudulent intent. Wells Fargo fired more than a dozen employees in 2024 and reported it to FINRA, which creates a permanent industry record. Honest, calendar-based status is the defensible design.

### Cited Findings
- Wells Fargo fired more than a dozen wealth- and investment-management employees in May 2024; FINRA disclosures said they were "discharged after review of allegations involving simulation of keyboard activity creating impression of active work." — [Bloomberg (13 June 2024)](https://www.bloomberg.com/news/articles/2024-06-13/wells-fires-over-a-dozen-for-simulation-of-keyboard-activity); [Banking Dive](https://www.bankingdive.com/news/wells-fires-employees-faking-productivity-finra/719033/)
- Mouse jigglers sell for $4-$40 on Amazon. — [Banking Dive](https://www.bankingdive.com/news/wells-fires-employees-faking-productivity-finra/719033/); [Finextra](https://www.finextra.com/newsarticle/44305/wells-fargo-fires-employees-for-simulating-keyboard-activity)
- In Almonor, prosecutors described keeping three work laptops open "to falsely represent to her employers that she was online and working full-time solely for each of them." — [DOJ USAO-EDVA](https://www.justice.gov/usao-edva/pr/teleworkaholic-pleads-guilty-claiming-work-multiple-government-jobs-once)

### Inferences
- A product feature that automatically keeps Slack/Teams "green," auto-replies as if the human were present, or makes up activity would directly match the conduct cited in terminations and prosecutions. It would also expose the vendor to reputational (and possibly aiding/abetting) risk.
- In FINRA-regulated roles, termination disclosures (Form U5) follow the person, so fake-activity tools carry career-long consequences in financial services.

### Gaps
- No case law found on the legality of employee-side activity simulators themselves (they are lawful to sell; the misconduct is the deception).

## 6. International: EU, Germany, UK, Canada

### Takeaway
In the EU, working-time limits (48-hour average week, 11-hour daily rest) protect the worker, and Germany expressly adds up hours across employers, so stacking two full-time jobs is generally incompatible with German law. The UK and Canada rely on contract terms and implied duties of fidelity/good faith; the UK makes exclusivity clauses unenforceable for zero-hours (and some low-paid) workers.

### Cited Findings
- EU Working Time Directive 2003/88/EC: 11 consecutive hours daily rest, 48-hour maximum average week, 4 weeks paid leave. — [Timesheet.io explainer](https://timesheet.io/en/blog/eu-working-time-directive-explained); [EUR-Lex 2003/88/EC](https://eur-lex.europa.eu/eli/dir/2003/88/oj) (not re-fetched)
- CJEU, Academia de Studii Economice din București (C-585/19, 2021): where a worker has several contracts with the same employer, the minimum daily rest applies to the contracts "taken as a whole." — [CJEU press release](https://curia.europa.eu/jcms/upload/docs/application/pdf/2021-03/cp210041en.pdf); [Practical Law](https://uk.practicallaw.thomsonreuters.com/w-030-2266); [L&E Global](https://leglobal.law/2021/04/30/eu-cjeu-rules-on-working-time-limits-in-case-of-multiple-employment-contracts/)
- The European Commission's updated interpretative communication on the WTD discusses this case and multiple contracts. — [VOW.be](https://www.vow.be/en/node/373). Academic analysis of rest periods vs. second jobs: [Kártyás, ERA Forum 2025](https://link.springer.com/article/10.1007/s12027-025-00850-y)
- Germany: Section 2(1) of the Working Hours Act (ArbZG) requires that working hours with several employers be added together; employers are jointly responsible for compliance with maximum hours and 11-hour rest; employers can require notification (Anzeige) of secondary employment and prohibit specific activities that harm their interests, but cannot ban all secondary work. Secondary employment can also cause social-insurance back-payments. — [Kliemt blog](https://kliemt.blog/2019/02/04/nebentaetigkeit-vorsicht-falle/); [anwalt.de](https://www.anwalt.de/rechtstipps/hauptjob-und-nebenjob-welche-arbeitszeit-zaehlt-280401.html); [diepersonaler.de](https://diepersonaler.de/nebentaetigkeit-zweiter-job-abmahnung/); [arbeitsrecht.co](https://arbeitsrecht.co/nebentaetigkeit/)
- UK: exclusivity clauses (barring work for another employer, or without consent) are unlawful/unenforceable in certain contracts (zero-hours and qualifying low-income workers). — [ACAS](https://www.acas.org.uk/employment-contracts-and-the-law/exclusivity-clauses); [Nelsons](https://www.nelsonslaw.co.uk/employment-contracts-regarding-second-jobs/)
- UK: holding a competing second job breaches the implied duty of fidelity, even without an express clause. — [Partners Law, "Overemployment: a new challenge for employers"](https://www.partnerslaw.co.uk/news/overemployment-a-new-challenge-for-employers); [Judge Law](https://judgelaw.co.uk/employment-law/side-hustles-and-employment-contracts-uk/)
- Canada: employment is governed by contract plus implied employee duties (fidelity/good faith) under common law. — [Thomson Reuters Practical Law Canada](https://ca.practicallaw.thomsonreuters.com/w-048-2024); [Aird & Berlis](https://www.airdberlis.com/insights/publications/publication/what-u.k.-employers-should-know-about-canadian-employment-law)

### Inferences
- For EU (especially German) employment, two full-time contracts (80h/week) would exceed the 48h cap once aggregated. A tool should warn when total committed hours across EU-law engagements exceed 48h/week average.
- B2B/contractor setups in the EU are exposed to misclassification ("false self-employment") scrutiny when the contractor works full-time under one client's direction; not researched in depth here.

### Gaps
- Netherlands secondary-employment rules, UK Working Time Regulations opt-out mechanics, and Canadian provincial specifics were not researched due to tool budget.
- EU contractor misclassification (e.g., Germany's Scheinselbständigkeit) not covered with sources.

## 7. Tax and benefits with multiple employers

### Takeaway
The 401(k)/403(b) elective-deferral limit (402(g)) is per person across all employers ($24,500 for 2026, with higher catch-ups), so separate payrolls cannot police it and the individual must. Multiple W-2s also tend to under-withhold unless W-4s are adjusted.

### Cited Findings
- 2026 402(g) elective deferral limit rose from $23,500 to $24,500; age-50 catch-up from $7,500 to $8,000. — [IRS Notice 2025-67](https://www.irs.gov/pub/irs-drop/n-25-67.pdf); [IRS 401(k) contribution limits](https://www.irs.gov/retirement-plans/plan-participant-employee/retirement-topics-401k-and-profit-sharing-plan-contribution-limits)
- "The 402(g) limit is an individual limit and not a plan limit, so you must aggregate all elective deferrals contributed to all the plans in which you participate during the taxable year." — [IRS, Consequences of excess deferrals](https://www.irs.gov/retirement-plans/consequences-to-a-participant-who-makes-excess-annual-salary-deferrals); [IRS, more than one plan](https://www.irs.gov/retirement-plans/how-much-salary-can-you-defer-if-youre-eligible-for-more-than-one-retirement-plan)
- Higher catch-up for ages 60-63 under SECURE 2.0 is $11,250 for 2026. — [IRS 403(b) limits](https://www.irs.gov/retirement-plans/plan-participant-employee/retirement-topics-403b-contribution-limits)
- All income from multiple jobs must be reported to the IRS. — [Nolo](https://www.nolo.com/legal-encyclopedia/can-my-employer-fire-me-for-working-a-second-job.html)

### Inferences
- Each employer withholds Social Security tax up to the wage base separately, so overemployed people often over-pay SS (refundable on the return) while under-withholding income tax; a tool can surface this but should not give tax advice.
- Health coverage enrollment in multiple employer plans is usually allowed but can cause coordination-of-benefits issues and possibly employer-side ACA reporting noise; not verified here.

### Gaps
- ACA employer-mandate interactions and W-4 "multiple jobs" step guidance were not fetched; the writer can point to [IRS Tax Withholding Estimator](https://www.irs.gov/individuals/tax-withholding-estimator) as a pointer only.

## 8. Design guardrails for software that supports multi-engagement work with AI agents

### Takeaway
Based on the enforcement record (time certification fraud, fake presence, confidential-data leakage, conflicts), the guardrails that matter most are: hard prevention of overlapping billed/certified hours, honest presence status, strict per-engagement data isolation (including AI context/memory), per-engagement policy settings drawn from the actual contract, conflict-of-interest checks, and disclosure tooling. These are inferences from the cited sources, not legal requirements of any one statute.

### Cited Findings (basis for each guardrail)
- Overlapping certified hours are what gets prosecuted (Almonor: 120 hours certified in 40-hour periods). — [DOJ USAO-EDVA](https://www.justice.gov/usao-edva/pr/teleworkaholic-pleads-guilty-claiming-work-multiple-government-jobs-once); [NY OIG](https://ig.ny.gov/news/saratoga-today-swindling-state-man-busted-working-second-job-malta-while-clock-new-york-state)
- Hours misrepresentation on government contracts produces FCA liability. — [National Law Review](https://natlawreview.com/article/no-time-fraud-government-contractor-pay-184-million-false-timecard-submissions)
- Simulated activity leads to firing and FINRA disclosure. — [Bloomberg](https://www.bloomberg.com/news/articles/2024-06-13/wells-fires-over-a-dozen-for-simulation-of-keyboard-activity)
- Employers increasingly require disclosure/certification of outside work and prohibit cross-use of resources and licenses. — [Venable](https://www.venable.com/insights/publications/2026/06/moonlighting-or-two-timing-practical-steps-for)
- Confidential data pasted into public LLMs caused corporate bans. — [Indian Express](https://indianexpress.com/article/technology/artificial-intelligence/samsung-bans-employees-from-using-generative-ai-8587999/)
- IP protection depends on human authorship and on not using employer resources (CA 2870). — [LOC/Copyright Office](https://www.loc.gov/item/prn-25-010/copyright-office-releases-part-2-of-artificial-intelligence-report/2025-01-29/); [Cal. Lab. Code 2870](https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=LAB&sectionNum=2870)
- Working hours aggregate across employers in Germany/EU. — [anwalt.de](https://www.anwalt.de/rechtstipps/hauptjob-und-nebenjob-welche-arbeitszeit-zaehlt-280401.html)
- 402(g) is per person across plans. — [IRS](https://www.irs.gov/retirement-plans/consequences-to-a-participant-who-makes-excess-annual-salary-deferrals)

### Inferences (recommended guardrails)
1. **Per-engagement policy profile (required on setup):** pay basis (salaried/output, hourly W-2, T&M/labor-hour, fixed-fee), government/contractor flag, exclusivity clause (Y/N), outside-work disclosure obligation, AI-use policy (banned / approved tools only / allowed with disclosure), data residency (EU/GDPR), IP-assignment scope, jurisdiction. Block features that would violate the declared policy (e.g., no AI routing for an engagement whose policy bans AI).
2. **No double-billing, enforced:** a single time ledger across all engagements; any hour may be billed/certified to at most one hourly/T&M/government engagement; refuse timesheet exports that overlap; flag certifications over a configured weekly cap; keep an audit log the user can show.
3. **Honest presence:** status derived only from real calendar blocks and actual human activity; no auto-"active" heartbeats, no mouse/keyboard simulation, no AI replies posing as the live human without a label; clear "away/focus" states instead.
4. **Per-client data boundaries:** separate credentials, workspaces, AI context windows, vector stores, agent memory and logs per engagement; never share prompts/caches across engagements; prefer each employer's approved/enterprise LLM tenant (zero-retention, DPA in place) and never use one employer's paid licenses for another; detect secrets/PII before outbound LLM calls.
5. **Conflict-of-interest checks:** on adding an engagement, compare industry/competitor lists, customers, and product areas against existing engagements; warn about competitor overlap, which off-duty statutes do not protect and which breaches UK/Canada fidelity duties.
6. **Disclosure tooling:** templates for outside-activity disclosure to employers and AI-use disclosure to clients; record when disclosure was made/approved.
7. **IP hygiene:** tag artifacts by engagement and by human vs. AI authorship; keep human-contribution notes (relevant to copyrightability and to CA 2870 "own time/own equipment" questions).
8. **Hours and jurisdiction checks:** weekly aggregate-hours warnings (e.g., >48h average for EU engagements; German aggregation rule).
9. **Tax/benefit nudges (informational only):** cross-employer 402(g) tracker; reminder to review withholding with multiple W-2s.
10. **Honest-use framing:** the product should state that it does not hide employment from employers and should refuse to generate false statements (e.g., "I have no other employment").

### Gaps
- No published industry standard or regulator guidance specific to "overemployment tooling" was found; guardrails above are synthesized from enforcement patterns and employer-side counsel advice.
