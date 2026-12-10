# Compliant Programmatic Access to Job Postings and Government Solicitations, and ToS Governing Automated Applications

Research date: 2026-12-09. Method note: open.gsa.gov, developers.greenhouse.io and developer.usajobs.gov could not be fetched directly from this sandbox (DNS blocked). The GSA and Greenhouse pages were retrieved through Firecrawl scrape instead. The USAJOBS rate-limit page and the LinkedIn User Agreement could not be retrieved at all. Items marked "secondary" come from vendor blogs, scraper marketplaces (Apify) or law-firm commentary rather than the source's own documentation.

## 1. SAM.gov: Get Opportunities Public API (v2) and Entity Management API

### Takeaway
SAM.gov is the cleanest legitimate source. Get Opportunities v2 needs a free API key, a mandatory posted-date window of 1 year or less, and up to 1,000 records per page. It exposes NAICS, set-aside code, response deadline, POCs and `resourceLinks` (attachment URLs). The Entity Management API (v1-v4; v4 added Dec 2024) lets a user verify their own UEI/CAGE, registration expiration, NAICS list and SBA certifications from Public-sensitivity data with a personal or non-federal system-account key. Daily quotas are low: 10/day for a non-federal user with no SAM role, 1,000/day for a user with a role or a non-federal system account. So the platform must cache, use bulk extracts, or have each user supply their own key. The GSA docs show no 2025-2026 changes to the Opportunities API. Its changelog stops in 2021, which makes it possibly stale.

### Cited Findings
**Get Opportunities API (v2)**
- Endpoints: production `https://api.sam.gov/opportunities/v2/search`; alpha `https://api-alpha.sam.gov/opportunities/v2/search`. The page's examples also use `https://api.sam.gov/prod/opportunities/v2/search`. — [GSA Open Technology: Get Opportunities Public API](https://open.gsa.gov/api/get-opportunities-public-api/)
- The API returns only the latest active version of each notice. Active notices are updated daily and archived notices weekly. Full version history and bulk files are on SAM.gov Data Services (Active and Archived Contract Opportunities CSVs). — [GSA Open Technology](https://open.gsa.gov/api/get-opportunities-public-api/)
- An API key is required. Daily requests are "limited based on the federal or non-federal or general roles". Keys are generated on the SAM.gov "Account Details" page after re-entering the account password. — [GSA Open Technology](https://open.gsa.gov/api/get-opportunities-public-api/)
- Required params: `api_key`, `postedFrom` and `postedTo` (MM/dd/yyyy, range of 1 year or less). `limit` max is 1000 (default 1); `offset` is a page index. — [GSA Open Technology](https://open.gsa.gov/api/get-opportunities-public-api/)
- Filter params:
  - `ptype` (procurement type): u=J&A, p=presolicitation, a=award, r=sources sought, s=special notice, o=solicitation, g=surplus sale, k=combined synopsis/solicitation, i=intent to bundle. f and l are retired.
  - Others: `solnum`, `noticeid`, `title`, `state`, `zip`, `organizationCode`, `organizationName`, `typeOfSetAside`, `ncode` (NAICS, 6 digits or fewer), `ccode` (PSC/classification), `rdlfrom`/`rdlto` (response-deadline range).
  - `status` (active/inactive/archived/cancelled/deleted) is still marked "Coming Soon". `deptname` and `subtier` are deprecated.
  - Source: [GSA Open Technology](https://open.gsa.gov/api/get-opportunities-public-api/)
- Response fields:
  - Notice data: `noticeId`, `title`, `solicitationNumber`, `fullParentPathName`/`Code`, `postedDate`, `type`/`baseType`, `archiveType`/`archiveDate`, `setAside`/`setAsideCode`, `reponseDeadLine` (sic), `naicsCode`, `classificationCode`, `active`.
  - Award and contact data: `award` (amount, date, awardee name/UEI/location), `pointOfContact` (name, email, phone), `officeAddress`, `placeOfPerformance`.
  - Links: `description` (a link; "to download the description, user should append the public API Key"), `additionalInfoLink`, `uiLink`, `links`, and `resourceLinks` ("Direct URL to download attachments in the opportunity").
  - Source: [GSA Open Technology](https://open.gsa.gov/api/get-opportunities-public-api/)
- Set-aside codes: SBA, SBP, 8A, 8AN, HZC, HZS, SDVOSBC, SDVOSBS, WOSB, WOSBSS, EDWOSB, EDWOSBSS, LAS, IEE, ISBEE, BICiv, VSA, VSS. Only one set-aside value is accepted per query. — [GSA Open Technology](https://open.gsa.gov/api/get-opportunities-public-api/)
- Error behaviour: a range over 1 year returns "Date range must be 1 year(s) apart"; limit over 1000 is rejected; a missing key returns "No api_key was supplied". — [GSA Open Technology](https://open.gsa.gov/api/get-opportunities-public-api/)
- The page's change log ends at v1.97 (06/11/2021, "Added inactive in status"). No 2022-2026 entries. — [GSA Open Technology](https://open.gsa.gov/api/get-opportunities-public-api/)
- Attachments: the separate Opportunity Management API v3 (`api.sam.gov/prod/opportunity/v3/`) documents downloading an attachment in its original file type, downloading all attachments as a zip, and getting attachment metadata by resource ID. That API is for notice-posting (government/system) users, not the public search API. — [GSA Opportunities API](https://open.gsa.gov/api/opportunities-api) (via search summary)
- Unofficial tools show public attachment download links of the form `sam.gov/api/prod/opps/v3/opportunities/resources/files/{resourceId}/download`. Not confirmed in official docs. — secondary: [Apify SAM.gov scraper listings](https://apify.com/graylabs/sam-gov-opportunities)
- Downloading the Data Services CSV extract of active opportunities (updated daily) reportedly does not count against API rate limits. Keys must be updated every 90 days per SAM.gov terms. — secondary: [govtrove](https://govtrove.com/blog/sam-gov-data-services-csv-api-explained.html); [Edgrapi](https://edgrapi.com/blog/sam-gov-api-rate-limits)
- A GitHub issue on GSA's own repo reports that GSA doesn't document when the daily counter resets. — [GSA/open-gsa-redesign issue #1666](https://github.com/GSA/open-gsa-redesign/issues/1666)

**Entity Management API**
- Endpoints: `https://api.sam.gov/entity-information/v1|v2|v3|v4/entities`, plus alpha equivalents. v4 was created 12/06/2024 to expose the "Exceeds Domestic Threshold" field in Reps & Certs. That is the latest changelog entry. — [GSA Open Technology: Entity Management API](https://open.gsa.gov/api/entity-api/)
- Sensitivity tiers:
  - **Public**: name, UEI, registration details, addresses, business types, PSC, NAICS, POC names. Available with an individual (personal) key or a non-federal or federal system account with "Read Public".
  - **FOUO/CUI**: hierarchy, security levels, POC email/phone. Federal System Account only.
  - **Sensitive/CUI**: banking, TIN. Federal System Account only, via POST with Basic Auth plus an `x-api-key` header.
  - Source: [GSA Entity API](https://open.gsa.gov/api/entity-api/)
- Default daily rate limits:

  | Account type | Key type | Requests/day |
  | --- | --- | --- |
  | Non-federal user, no SAM role | Personal | 10 |
  | Non-federal user with a role | Personal | 1,000 |
  | Federal user | Personal | 1,000 |
  | Non-federal system account | System | 1,000 |
  | Federal system account | System | 10,000 |

  Source: [GSA Entity API](https://open.gsa.gov/api/entity-api/). A 2023 SAM user guide says only federal system accounts may request increases. — [SAM User Guide (state.gov copy)](https://www.state.gov/wp-content/uploads/2025/05/SAM-User-Guide.pdf) (via search summary)
- Personal key: get it from `sam.gov/workspace/profile/account-details` ("Public API Key"; a one-time password is emailed). — [GSA Entity API](https://open.gsa.gov/api/entity-api/)
- Non-federal system accounts: must be requested, approved, given permissions, and registered with the IP addresses the system calls from. — [GSA Entity API](https://open.gsa.gov/api/entity-api/)
- Synchronous search returns 10 records per page, with a cap of the first 10,000 records. Adding `format=JSON|CSV` turns it into an asynchronous Extract API with a cap of 1,000,000 records. Search supports AND (&), OR (~), NOT (!) and free-text `q`. — [GSA Entity API](https://open.gsa.gov/api/entity-api/)
- Useful public fields and params:
  - `registrationExpirationDate`: a query param in v2+ (`expirationDate` in v1).
  - `primaryNaics` and `naicsList` (naicsCode, description, sbaSmallBusiness flag).
  - `businessTypes.businessTypeList`.
  - `sbaBusinessTypeList` (sbaBusinessTypeCode/Desc, certificationEntryDate, certificationExitDate).
  - Also query by `ueiSAM` and `cageCode`.
  - Source: [GSA Entity API](https://open.gsa.gov/api/entity-api/)

### Inferences
- For the opportunity feed, nightly ingestion from the Data Services bulk CSV plus incremental `postedFrom=yesterday` API calls is the most quota-efficient design. A single non-federal system account at 1,000/day with limit=1000 covers the daily new-notice volume comfortably.
- For per-user registration verification, the user's own entity is usually public data. A user who is an entity administrator has a SAM role, so their personal key gets 1,000/day. Either have users paste their own key (stored encrypted, rotated every 90 days) or use a platform system account limited to "Read Public".
- Users who opted out of public display will not be visible with Public-level access. Handle that with a manual-entry fallback.
- SBA certification status (8(a), HUBZone, WOSB) appears in `sbaBusinessTypeList` with entry/exit dates. SBA's certify.sba.gov remains the authoritative source; not researched here.

### Gaps
- No primary GSA confirmation of any 2025-2026 change to the Opportunities API (e.g., a v3 public search, new key rules, or a new quota). The page changelog is dated 2021, so it may be stale. Verify on open.gsa.gov and the SAM.gov release notes.
- The Opportunities page itself gives no numeric rate limits. The figures above come from the Entity API page and are assumed to apply to the shared api.sam.gov key system.
- The exact auth needed to download `resourceLinks` files (whether `api_key` must be appended) is not stated for attachments. It is stated only for `description`.

## 2. State and local e-procurement: APIs or feeds

### Takeaway
Apart from SAM.gov, official programmatic access to state and local solicitations is rare. OpenGov Procurement has a documented key-based datasets API, but access is gated. Texas ESBD, Cal eProcure and NYS Contract Reporter show no documented public developer API, only community scrapers. NYS Contract Reporter's terms say it is to be accessed interactively with a web browser. Bonfire (Euna), BidNet Direct and Periscope S2G showed no public developer API. The compliant path is email notifications, official bulk data, or licensed aggregators (e.g., GovSpend, Deltek, BidPrime), whose pricing was not researched.

### Cited Findings
- **OpenGov Procurement**: official datasets API at an `api.procurement.opengov.com` gateway, with the key in an `x-api-key` header and GET endpoints for solicitations, contracts and contract documents. Keys come from a guide or OpenGov support. — [apis.io: OpenGov Datasets API](https://apis.io/apis/opengov/opengov-datasets-api/) (secondary index of the official docs). A third-party review says access is "gated", with partial coverage or paid tiers. — [supergood.ai](https://supergood.ai/api-report-card/opengov)
- **OpenGov for vendors**: the portal gives vendors free notification of bid solicitations. — [constructionbids.ai](https://constructionbids.ai/resources/how-to-use-opengov-procurement) (secondary)
- **Texas ESBD**: only third-party Apify scrapers found (from $5 per 1,000 results). One claims to use ESBD's "official public JSON API", but no official documentation was found. — [Apify TX ESBD](https://apify.com/j0401/sled-tx-procurement)
- **Cal eProcure**: DGS offers SCRPRS/CSCR historical contract searches (2015 onward) on the portal. No official API or export was documented. A community scraper drives the PeopleSoft UI with Playwright. — [DGS: SCPRS/CSCR Historical Contracts Data](https://www.dgs.ca.gov/PD/Resources/Page-Content/Procurement-Division-Resources-List-Folder/SCPRS-CSCR-Historical-Contracts-Data); [Apify Cal eProcure scraper](https://apify.com/jungle_synthesizer/cal-eprocure-california-contracts-scraper)
- **NYS Contract Reporter**:
  - The terms say it "is to be accessed interactively using a web browser" and bar copying, distributing or creating derivative works of its software.
  - Notices are free to the public by statute (NY Econ. Dev. Law §142), but registration is required.
  - Sources: [NYSCR](https://www.nyscr.ny.gov/contracts.cfm) (via search summary); [NY Senate: COM §142](https://nysenate.gov/legislation/laws/COM/142)
- **Bonfire (Euna), BidNet Direct, Periscope S2G**: no official developer API documentation surfaced, only a third-party Bonfire scraper. — [Apify Bonfire scraper](https://apify.com/gallant_illustration/bonfire-procurement-scraper.md)

### Inferences
- Treat state and local portals as "link-out and notify" sources rather than ingestion sources, unless a licensed data vendor is used or the agency grants API access (OpenGov).
- Scraping NYSCR appears to conflict with its browser-only clause.

### Gaps
- Official terms of use for Texas ESBD, Cal eProcure, BidNet Direct, Periscope S2G and Bonfire were not retrieved.
- Licensed SLED-bid data vendors and their costs were not researched.

## 3. Job boards: LinkedIn, Wellfound, Indeed

### Takeaway
None of the three offers a self-serve job-search API to a third-party aggregator:
- **LinkedIn**: the Job Posting API is closed to new partners, and Apply Connect needs a Talent Solutions partner agreement. Its User Agreement and help pages ban bots, crawlers and browser extensions that scrape or automate activity.
- **hiQ v. LinkedIn**: ended in December 2022 with a stipulated $500k judgment and a permanent injunction against hiQ. The court had earlier upheld LinkedIn's anti-scraping contract terms.
- **Indeed**: the public Publisher job-search API is retired. Current Indeed APIs are employer and partner-side.
- **Wellfound**: has no public jobs API, and the old AngelList API is reportedly dead.

### Cited Findings
**LinkedIn**
- LinkedIn is "not currently accepting new partnerships for the Job Posting API" and points to Apply Connect. Apply Connect requires requesting access through the Talent Solutions Partner Request Form. — [Microsoft Learn: Job Posting API overview](https://learn.microsoft.com/en-us/linkedin/talent/job-postings/api/overview); [Apply Connect](https://learn.microsoft.com/en-us/linkedin/talent/apply-connect)
- Talent API notes:
  - Partners must create one application per customer account.
  - Easy Apply integration is fully deprecated and renamed "LinkedIn Apply".
  - Unversioned v2 API deprecation deadlines are extended to July 2028.
  - Sources: [LinkedIn Talent release notes](https://learn.microsoft.com/en-us/linkedin/talent/release-notes); [Apply Connect](https://learn.microsoft.com/en-us/linkedin/talent/apply-connect)
- These are employer and ATS-side integrations (posting jobs and receiving applicants). They do not give a candidate-side aggregator access. — [Microsoft Learn: LinkedIn Talent](https://learn.microsoft.com/en-us/linkedin/talent/)
- LinkedIn does not permit third-party software, "including crawlers, bots, browser plug-ins, or browser extensions", that scrapes, modifies the appearance of, or automates activity on its website. — [LinkedIn Help: Prohibited software and extensions](https://www.linkedin.com/help/linkedin/answer/a1341387)
- Automated activity violates the User Agreement, LinkedIn restricts accounts that use it, and it "may be a violation of privacy legislation in specific jurisdictions". — [LinkedIn Help: Automated activity](https://www.linkedin.com/help/linkedin/answer/90586)
- User Agreement §8.2 "Don'ts" bans developing or using crawlers, plug-ins and add-ons to scrape or copy profiles and data, and bots or unauthorized automation. A third party reports that the version effective Nov 3, 2025 extends the scraping ban to "any means", including manual work. — [ConductAtlas provision record](https://conductatlas.com/platform/linkedin/linkedin-user-agreement/prohibition-on-scraping-and-automated-data-collection/) (secondary; the primary [User Agreement](https://www.linkedin.com/legal/user-agreement) could not be fetched)
- **hiQ v. LinkedIn outcome**:
  - Nov 2022: LinkedIn won summary judgment on breach of contract; the User Agreement's anti-scraping and fake-account terms were held enforceable.
  - Dec 6, 2022: stipulated consent judgment. $500,000 against hiQ; hiQ stipulated that LinkedIn could establish CFAA, California-law and trespass liability based on scraping and fake accounts; permanent injunction plus destruction of scraped data and code.
  - Sources: [LinkedIn newsroom](https://news.linkedin.com/2022/november/court-order-affirms-linkedin-s-legal-positions-against-hiq-in-da); [Proskauer New Media & Technology Law blog](https://newmedialaw.proskauer.com/2022/12/08/hiq-and-linkedin-reach-proposed-settlement-in-landmark-scraping-case/); [stipulation PDF](https://s3.documentcloud.org/documents/23429042/hiq-stip.pdf)
  - The stipulation has no precedential value. The Ninth Circuit's view that scraping public data likely isn't "without authorization" under the CFAA (post-Van Buren) remains, but contract claims survive. — [Morgan Lewis](https://www.morganlewis.com/blogs/sourcingatmorganlewis/2022/12/linkedin-v-hiq-landmark-data-scraping-suit-provides-guidance-to-data-scrapers-and-web-operators); [ZwillGen](https://www.zwillgen.com/alternative-data/hiq-v-linkedin-wrapped-up-web-scraping-lessons-learned/)
- LinkedIn reportedly banned Apollo.io and Seamless.ai company pages in March 2025 for unauthorized automation and scraping. — secondary, via search summary of auto-apply blogs; not verified with a primary source

**Indeed**
- The public Publisher job-search API is retired. Sources disagree on whether that happened in 2023 or 2024. Official docs.indeed.com APIs (Sponsored Jobs, Job Sync, Indeed Apply, Disposition Sync) are employer, ATS and partner integrations. — [docs.indeed.com release notes](https://docs.indeed.com/release-notes); secondary: [jobspipe.dev](https://jobspipe.dev/blog/indeed-publisher-api); [100hires](https://100hires.com/indeed-api.html)
- Indeed's terms forbid scraping. — secondary: [100hires](https://100hires.com/indeed-api.html)

**Wellfound (formerly AngelList Talent)**
- Wellfound spun out from AngelList in Nov 2022 as AL Talent, Inc. — [Wellfound About](https://wellfound.com/about)
- Its Jobs Terms govern the jobs service and reserve the right to discontinue access. — [Wellfound Jobs Terms](https://wellfound.com/terms/jobs)
- No official public jobs API was found. The legacy `api.angel.co` reportedly returns 404. Wellfound uses anti-bot protections. — secondary: [jobspipe.dev](https://jobspipe.dev/blog/wellfound-api); [ScrapFly](https://scrapfly.io/blog/how-to-scrape-wellfound-aka-angellist/)

### Inferences
- LinkedIn, Indeed and Wellfound should be deep-link-only sources: the user browses there and the platform tracks the URL the user saves. No scraping, and no extension that automates activity on linkedin.com.
- LinkedIn's ban covers extensions that "modify the appearance" of or "automate activity" on its site. Even a human-triggered autofill extension operating on linkedin.com Easy Apply carries account-restriction risk for the user. Best practice is to exclude linkedin.com, indeed.com and wellfound.com from content-script injection.

### Gaps
- The full current LinkedIn User Agreement text (Nov 2025 version) was not fetched directly.
- Wellfound General Terms scraping language was not retrieved.
- Indeed's exact Publisher API retirement date was not confirmed from an Indeed source.

## 4. ATS public job-board APIs (Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Workday)

### Takeaway
Greenhouse, Lever, Ashby, SmartRecruiters and Workable all expose unauthenticated public GET endpoints for published postings. These are the best legal backbone for job sourcing, because the employer chose to publish the data. Application submission via API (Greenhouse POST, Lever POST) requires the employer's secret key, so a candidate-side platform cannot submit through these APIs. Users must apply on the employer's hosted form. Workday has no public job-board API, and its site terms bar robots and scraping.

### Cited Findings
**Greenhouse Job Board API**
- Base URL `https://boards-api.greenhouse.io/v1/boards/{board_token}/...`: list jobs, single job (with `questions=true`), offices, departments, board info. GETs are unauthenticated; JSONP is supported. — [Greenhouse Job Board API](https://developers.greenhouse.io/job-board.html)
- "Only the application submission endpoint (`POST https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs/{id}`) requires Basic Auth." It uses the employer's Base64-encoded Job Board API key. The docs warn that the key is secret, so form posts must be proxied through your own servers. — [Greenhouse Job Board API](https://developers.greenhouse.io/job-board.html)
- The job-post payload can include `include_ai_disclaimer`, `ai_disclaimer` and `ai_opt_out_request_url` (the employer's Talent Matching AI notice). Application fields include `first_name`, `last_name`, `email`, `phone`, resume/cover letter (multipart), `question_{id}`, `employments[]`, `demographic_answers[]` and `mapped_url_token` (`gh_src` referral source). — [Greenhouse Job Board API](https://developers.greenhouse.io/job-board.html)
- Greenhouse states it does not use AI to score or auto-reject applications. Employer-enabled Talent Matching produces a match score, and candidates can opt out per job. — [MyGreenhouse FAQ](https://my.greenhouse.com/faq); [Greenhouse Talent Matching FAQ](https://support.greenhouse.io/hc/en-us/articles/41131886674075-Talent-Matching-FAQ)
- Greenhouse "Real Talent" reportedly includes fraud and spam detection and optional CLEAR identity verification against bot-driven mass applications. — secondary: [culturro.com](https://culturro.com/hr-software/ai-sourcing-screening/greenhouse/)

**Lever Postings API**
- `GET https://api.lever.co/v0/postings/{SITE}` (EU: `api.eu.lever.co`). No key is needed. Params: `skip`, `limit`, `location`, `commitment`, `team`, `department`, `level`, `mode=json|html|iframe`, `group`. Only `published` postings are exposed, and the docs acknowledge published postings may be scraped by third parties. — [Lever postings-api (GitHub)](https://github.com/lever/postings-api)
- Apply: `POST https://api.lever.co/v0/postings/{SITE}/{POSTING-ID}?key=APIKEY`. The key is generated by the employer's Super Admin. Required fields are name and email. Returns 429 above 2 application POSTs/sec. CORS is only allowed from the company's own domains. Lever recommends sending candidates to its hosted application form. It de-duplicates candidates by email. — [Lever postings-api](https://github.com/lever/postings-api)

**Ashby**
- `GET https://api.ashbyhq.com/posting-api/job-board/{JOB_BOARD_NAME}?includeCompensation=true`, no auth.
  - Fields: title, location, secondaryLocations, department, team, isListed, isRemote, workplaceType, descriptionHtml/Plain, publishedAt, employmentType, address, jobUrl, applyUrl, compensation tiers.
  - Unlisted jobs (`isListed=false`) "should only be available via direct link".
  - Doc updated Oct 2026.
  - Source: [Ashby Job Postings API](https://developers.ashbyhq.com/docs/public-job-posting-api)
- The public posting API is read-only. It returns `applyUrl` to Ashby's hosted form. — [Ashby Job Postings API](https://developers.ashbyhq.com/docs/public-job-posting-api)

**SmartRecruiters**
- Public Posting API: `GET https://api.smartrecruiters.com/v1/companies/{companyIdentifier}/postings` and `/postings/{postingId}`, active postings only. — [SmartRecruiters Posting API](https://developers.smartrecruiters.com/docs/posting-api); [list postings reference](https://developers.smartrecruiters.com/reference/v1listpostings.md)
- Third parties report no key is needed. — secondary: [Apify](https://apify.com/memo23/smartrecruiters-scraper)

**Workable**
- Help center documents `https://www.workable.com/api/accounts/{subdomain}?details=true` for published jobs. — [Workable Help](https://help.workable.com/hc/en-us/articles/115012771647)
- The widget endpoint `apply.workable.com/api/v1/widget/accounts/{slug}` is widely used without a key. — secondary: [dev.to](https://dev.to/zsevic/integration-with-workable-public-jobs-api-3nk4)

**Workday**
- No public job-board API was found.
- Workday's site terms prohibit "data mining, robots or similar data gathering or extraction methods designed to scrape or extract data from our Sites". They also prohibit building or using applications that interact with the Sites without prior written consent, and circumventing robots.txt.
- Workday career-site cookies identify and mitigate automated traffic ("malicious bots").
- Sources: [Workday Online Terms of Service](https://workday.com/en-us/legal/site-terms.html); [ConductAtlas: Workday provisions](https://conductatlas.com/platform/workday/workday-terms-of-use/prohibition-on-scraping-or-data-extraction/); [Workday cookie details](https://community-content.workday.com/en-us/public/learn/resources/workday-cookie-details.html?lang=en-us)
- Note that Workday's site terms govern workday.com. Applicability to customer tenants (`*.myworkdayjobs.com`) is unclear; see Gaps.

### Inferences
- Recommended sourcing: maintain a registry of employer board tokens (Greenhouse token, Lever site, Ashby board name, SmartRecruiters company ID, Workable subdomain) and poll their public GET endpoints politely with caching. Always store and display the canonical `applyUrl`/`absolute_url`.
- Never call Greenhouse or Lever POST endpoints. They require employer secrets and would amount to submission. That matches the platform's "never auto-submit" rule.
- Respect `isListed=false` (Ashby) by not surfacing direct-link-only jobs in search.
- Workday and iCIMS/Taleo jobs should be link-out only. Sourcing them in bulk would mean scraping, which Workday's terms forbid.

### Gaps
- Greenhouse, Lever and Ashby candidate-facing terms on automated form filling were not located. The developer docs above contain no candidate-automation clause.
- iCIMS and Oracle Taleo terms were not retrieved.
- Workday tenant-level (myworkdayjobs.com) terms were not retrieved.
- No published numeric GET rate limits were found for Greenhouse, Ashby, SmartRecruiters or Workable.

## 5. Aggregators and licensed feeds (USAJOBS, Adzuna, remote-job feeds, Google Jobs, Coresignal/TheirStack)

### Takeaway
Free, sanctioned feeds:
- **USAJOBS**: free key, sent in headers.
- **Adzuna**: free registration for `app_id`/`app_key`, multi-country.
- **Remote boards**: Remotive, RemoteOK, Himalayas and We Work Remotely publish APIs or RSS with attribution, link-back and (for some) anti-redistribution terms.

Google's public Jobs search API is gone. JobPosting structured data still drives Google's job search experience and can be parsed from employer pages. Paid licensed data: TheirStack (from about $19/mo for 1,500 credits, 1 credit per job) and Coresignal (about $49-$5,000/mo).

### Cited Findings
- **USAJOBS**:
  - Search endpoint `https://data.usajobs.gov/api/search`.
  - Headers: `Host: data.usajobs.gov`, `User-Agent: <email used to request key>`, `Authorization-Key: <key>`. Keys are free and requested at developer.usajobs.gov.
  - Sources: [USAJOBS Authentication guide](https://developer.usajobs.gov/Guides/Authentication); [API Reference: GET /api/Search](https://developer.usajobs.gov/API-Reference/GET-api-Search); [API Terms](https://developer.usajobs.gov/guides/terms-of-use)
  - The official Rate Limiting guide exists, but its figures were not retrievable. A third party says no hard numeric limit is published. — [USAJOBS Guides](https://developer.usajobs.gov/guides/)
- **Adzuna**:
  - Root `https://api.adzuna.com/v1/api`, e.g., `/jobs/gb/search/1?app_id=..&app_key=..`. Register for `app_id`/`app_key`.
  - Endpoints: search, historical salary, histogram, regional, top companies, categories, version. Output in JSON, JSONP, XML (unfinalised) or XLSX.
  - Source: [Adzuna API overview](https://developer.adzuna.com/overview)
  - Quotas and commercial terms were not captured.
- **Remotive**: public API with its own terms. — [Remotive API](https://remotive.com/remote-jobs/api); [GitHub remotive-com/remote-jobs-api](https://github.com/remotive-com/remote-jobs-api). Secondary sources say listings are delayed 24h and that its terms forbid redistributing its jobs to other services. Conflicting reports. — [Apify aggregator listings](https://apify.com/dataloft/remote-jobs-aggregator)
- **Himalayas**: free public JSON API, no key, with attribution requirements; reportedly restricts submission to third-party job platforms. — [Himalayas Remote Jobs API docs](https://himalayas.app/docs/remote-jobs-api); [README](https://raw.githubusercontent.com/Himalayas-App/remote-jobs-api/main/README.md)
- **We Work Remotely**: API terms page covers attribution, branding, commercial use, automation, "API only", "be gentle" and termination. — [WWR API Terms & Guidelines](https://weworkremotely.com/api-terms-and-guidelines) (section headings seen; body not retrieved)
- **RemoteOK**: public API requires attribution ("mention Remote OK and link to originalUrl") and no use of its logo. — secondary: [Apify RemoteOK feed](https://apify.com/retrainmap/remoteok-jobs)
- **Google**:
  - JobPosting structured data is still documented as the way for postings to appear in Google's job search experience. — [Google Search Central: JobPosting](https://developers.google.com/search/docs/data-types/job-posting)
  - JobPosting was not among the types phased out in June 2025. — [Google Search Central blog, June 12 2025](https://developers.google.com/search/blog/2025/06/simplifying-search-results)
  - Cloud Talent Solution (an employer-side search engine for your own jobs) v2 ended April 2020; v3/v4 exist. — [CTS release notes](https://docs.cloud.google.com/talent-solution/docs/release-notes)
  - A public "Google Jobs API" for third-party search reportedly shut down in 2021. — secondary: [Scrapfly](https://scrapfly.io/blog/posts/guide-to-google-jobs-api-and-alternatives)
- **TheirStack**:
  - 1 credit per job and 3 per company.
  - Pricing: about $19/mo for 1,500 API credits up to 5M credits/mo, with 350 free credits/mo per the current English page. Older pages show $59/mo for 1,500.
  - Sources: [TheirStack pricing](https://www.theirstack.com/en/pricing); [credits docs](https://theirstack.com/en/docs/pricing/credits); [blog: jobs up to 3x cheaper](https://theirstack.com/en/blog/jobs-are-now-up-to-3x-cheaper)
- **Coresignal**:
  - Plans: Mini $49/mo to Elite $5,000/mo; 20% off annual.
  - Jobs API trial: 200 Collect + 400 Search credits for 7 days.
  - Sources: [Coresignal pricing](https://coresignal.com/pricing); [docs pricing](https://docs.coresignal.com/pricing); [Coresignal Jobs Data API](https://www.coresignal.com/solutions/jobs-data-api)

### Inferences
- A licensed vendor (TheirStack, Coresignal) shifts the scraping-legality risk to the vendor contractually. Still review their ToS on redistribution to end users and their own sourcing practices. Some vendors' datasets include LinkedIn-derived data, which carries reputational and legal risk.
- For remote boards, show attribution and link-back, don't re-syndicate raw feeds, and honour any delay (Remotive).

### Gaps
- Adzuna rate limits and commercial-use terms were not captured.
- USAJOBS numeric limits were not captured.
- The text of the Remotive, Himalayas and WWR terms was not retrieved; only headings or secondary paraphrases were.
- Other vendors (e.g., Bright Data and JobsPikr) were not researched.

## 6. ATS/board ToS on bots and automated form-filling; how Simplify, LazyApply and AIApply operate; assistive vs automated

### Takeaway
- **Assistive autofill a human triggers and reviews** is the industry-tolerated model. Simplify Copilot maps fields from the user's profile, and the user reviews and clicks submit.
- **Automated submission**: auto-submitting bots such as LazyApply, especially on LinkedIn Easy Apply, violate LinkedIn's rules and lead to account restrictions.
- **Site terms**: Workday's terms bar robots and unconsented applications interacting with its sites. Bot-detection cookies and identity verification (Greenhouse plus CLEAR, reported) are the enforcement layer.
- **Legal action**: no public lawsuits against candidate-side autofill tools were found.

### Cited Findings
- **Simplify Copilot**: it uses the user's Simplify profile (experience, education, skills, contact info, resumes), detects supported application forms automatically, and fills matching fields. The user reviews before submitting. — [Simplify Help: Installing and setting up Copilot](https://help.simplify.jobs/articles/1749022-installing-and-setting-up-copilot); [Simplify Copilot](https://simplify.jobs/copilot)
- **Simplify coverage**: supports Workday, Greenhouse and others, "100+" portals. Reviews report Workday performance issues. — [Chrome Web Store listing](https://chromewebstore.google.com/detail/simplify-copilot-autofill/pbanhockgagggenencehbnadejlgchfc); [Firefox add-on](https://addons.mozilla.org/addon/simplify-jobs/)
- **Simplify does not apply for you**. — secondary: [Adzuna blog](https://www.adzuna.co.uk/blog/?p=24409)
- **LazyApply** auto-fills and submits without manual confirmation, which triggers LinkedIn detection. It appears on lists of LinkedIn-blacklisted plugins. — secondary, competitor blogs: [scale.jobs](https://scale.jobs/blog/lazyapply-risk-profile-banned-linkedin); [Resumly](https://resumly.ai/answers/is-auto-apply-safe). The claimed "70-85% ban rate within 30 days" is unsourced and unreliable.
- **AIApply** markets LinkedIn Easy Apply automation with guidance on "not losing your account", which implies acknowledged risk. — [AIApply blog](https://aiapply.co/blog/automate-linkedin-easy-apply)
- **LinkedIn**: restricts accounts for automated activity, and bans third-party extensions that automate activity. — [LinkedIn Help 90586](https://www.linkedin.com/help/linkedin/answer/90586); [LinkedIn Help a1341387](https://www.linkedin.com/help/linkedin/answer/a1341387)
- **Workday terms**: bar robots and scraping, unconsented applications interacting with the sites, and robots.txt circumvention. Bot-mitigation cookies are deployed on career sites. — [Workday Terms](https://workday.com/en-us/legal/site-terms.html); [Workday cookie details](https://community-content.workday.com/en-us/public/learn/resources/workday-cookie-details.html?lang=en-us)
- **Greenhouse CEO** (Apr 2025) described recruiting as an AI "arms race" (mass AI applications vs AI screening). — [Fortune](https://fortune.com/2025/04/09/greenhouse-ceo-daniel-chait-job-recruiting-ai-arms-race-ghost-jobs/)

### Inferences
Design rules for the form-filling module:
1. Run fills only on an explicit per-page user action.
2. Fill only fields visible to the user, and never click final submit.
3. Never solve or bypass CAPTCHAs; hand control back to the user.
4. Don't create ATS accounts on the user's behalf or store their ATS passwords server-side.
5. Rate-limit and never run headless or background sessions.
6. Exclude linkedin.com, indeed.com and wellfound.com from automation.
7. Make AI-generated answers user-editable and truthful. Fabricated answers raise misrepresentation risk.
- Under Workday's literal terms, even a user-triggered extension is arguably an "application that interacts with our Sites". The legal risk is mainly to the user's account and the vendor's relationship, not criminal. hiQ shows contract claims are enforceable even where CFAA claims are weak.

### Gaps
- Candidate-facing terms of Greenhouse (MyGreenhouse), Lever, iCIMS and Taleo on autofill and bots were not retrieved.
- No documented enforcement actions or lawsuits by ATS vendors against Simplify, LazyApply or AIApply were found.
- No primary data on CAPTCHA deployment per ATS was found.

## 7. International: EU job boards with APIs (EURES) and multilingual considerations

### Takeaway
EURES (run by the European Labour Authority) has no documented public developer API for third parties. Its "input API" is a member-state data-exchange interface. The portal's internal search JSON is widely scraped (about 2-2.6M vacancies across ~30 countries per vendors), but that is unsanctioned. Adzuna's API covers multiple EU countries and is the simplest sanctioned multi-country source found.

### Cited Findings
- The EURES input API and the NCO input API are for exchanging vacancies and CVs between the Commission and national employment services, not for public developers. — [Latvian State Employment Agency document](https://www.nva.gov.lv/lv/media/1456/download) (via search summary)
- Third-party actors read EURES' internal public search endpoints without keys. They cite about 2M+ vacancies and a `Crawl-delay: 10` in europa.eu robots.txt. — secondary: [Apify EURES scrapers](https://apify.com/gazidev/eures-jobs); [Apify bibian](https://apify.com/bibian/eures-jobs-scraper)
- EURES publishes vacancy insights (aggregate statistics) publicly. — [EURES job vacancies insights](https://eures.europa.eu/living-and-working/job-vacancies-insights_en)
- Adzuna's API is country-scoped by path (e.g., `/jobs/gb/...`) and supports many markets. — [Adzuna API overview](https://developer.adzuna.com/overview)
- Lever has a separate EU data-residency endpoint (`api.eu.lever.co`). — [Lever postings-api](https://github.com/lever/postings-api)

### Inferences
- For EU coverage: use Adzuna plus ATS public endpoints (including Lever EU), and request formal data access from ELA/EURES or national public employment services rather than scraping.
- GDPR applies to any candidate data the platform processes (CVs, autofill profiles). Data-residency choices matter, since Lever offers an EU endpoint.
- Multilingual: Greenhouse job posts carry a `language` field, and Ashby and others return free-text descriptions in the employer's language. Plan language detection and translation, and keep autofill answers in the form's language.

### Gaps
- EURES/europa.eu terms of use for automated access were not retrieved.
- National public-employment-service APIs were not researched (e.g., Germany's Bundesagentur für Arbeit Jobsuche API, France Travail's API catalogue).
- EU AI Act obligations for AI-assisted application tools were not researched in this pass.
