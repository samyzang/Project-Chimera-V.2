// Types mirroring the FastAPI schemas in src/chimera/api/ (schemas.py and each router).
// Datetimes arrive as ISO strings; UUIDs as strings.

export type Uuid = string
export type IsoDateTime = string
export type IsoDate = string
/** A Python Decimal, serialised by the API as a string such as "1250.00".
 *  Display it with formatMoney; never turn it into a float for arithmetic. */
export type DecimalString = string

// --- enums (chimera.core.enums) ---------------------------------------------

export const EMPLOYMENT_TYPES = ['W2', 'CONTRACT', 'GOVCON'] as const
export type EmploymentType = (typeof EMPLOYMENT_TYPES)[number]

export const WORKLOAD_STATUSES = [
  'SOURCED',
  'APPLYING',
  'INTERVIEWING',
  'ACTIVE',
  'PAUSED',
  'ENDED',
  'REJECTED',
] as const
export type WorkloadStatus = (typeof WORKLOAD_STATUSES)[number]

export const APPLICATION_STATUSES = [
  'DRAFTING',
  'AWAITING_REVIEW',
  'SUBMITTED',
  'WITHDRAWN',
  'REJECTED',
  'OFFER',
] as const
export type ApplicationStatus = (typeof APPLICATION_STATUSES)[number]

export type TaskStatus =
  | 'PENDING'
  | 'RUNNING'
  | 'AWAITING_APPROVAL'
  | 'NEEDS_HUMAN'
  | 'APPROVED'
  | 'REJECTED'
  | 'EXECUTED'
  | 'FAILED'

export const DATA_CLASSES = ['PUBLIC', 'FCI', 'CUI'] as const
export type DataClass = (typeof DATA_CLASSES)[number]

export const PAY_BASES = ['SALARIED', 'HOURLY', 'FIXED_PRICE', 'TIME_AND_MATERIALS'] as const
export type PayBasis = (typeof PAY_BASES)[number]

export const AI_USE_POLICIES = ['UNKNOWN', 'ALLOWED', 'APPROVED_TOOLS_ONLY', 'PROHIBITED'] as const
export type AIUsePolicy = (typeof AI_USE_POLICIES)[number]

export const OPPORTUNITY_STATUSES = [
  'NEW',
  'SHORTLISTED',
  'DISCARDED',
  'APPLYING',
  'CONVERTED',
] as const
export type OpportunityStatus = (typeof OPPORTUNITY_STATUSES)[number]

export const APPROVAL_STATUSES = ['PENDING', 'APPROVED', 'EDITED', 'REJECTED', 'EXPIRED'] as const
export type ApprovalStatus = (typeof APPROVAL_STATUSES)[number]

export type PresenceStatus = 'BUSY' | 'ACTIVE' | 'AWAY'

// --- approvals (api/approvals.py, core/hitl.py) -------------------------------

export interface ApprovalItem {
  approval_id: Uuid
  task_id: Uuid
  workload_id: Uuid
  company: string
  node_id: string
  status: ApprovalStatus
  draft: string | null
  recipient: string | null
  action: string | null
  confidence: number | null
  needs_human: boolean
  reason: string | null
  /** The swarm itself raised the flag: a hard flag the review gate never clears. */
  swarm_flagged: boolean
  swarm_reason: string | null
  created_at: IsoDateTime
  expires_at: IsoDateTime | null
  /** clarification: `draft` is the swarm's question, answered through /answer. */
  purpose: ApprovalPurpose
}

export type ApprovalPurpose = 'review' | 'clarification'

export interface ApprovalList {
  items: ApprovalItem[]
}

/** chimera.core.hitl.ApprovalDecision: the body of POST /approvals/{id}/decision. */
export type ApprovalDecision =
  | { action: 'approve'; note?: string | null; minutes_spent?: number }
  | { action: 'edit'; edited_output: string; note?: string | null; minutes_spent?: number }
  | { action: 'reject'; note?: string | null; minutes_spent?: number }

export interface DecisionResponse {
  approval_id: Uuid
  task_id: Uuid
  status: ApprovalStatus
  task_status: TaskStatus
  decided_at: IsoDateTime
  material_edit: boolean | null
  resume_queued: boolean
}

/** chimera.api.schemas.AnswerRequest: the body of POST /approvals/{id}/answer. */
export interface AnswerRequest {
  answer: string
  answered_by: string
  minutes_spent: number
}

export interface AnswerResponse {
  approval_id: Uuid
  task_id: Uuid
  status: ApprovalStatus
  task_status: TaskStatus
  rerun_task_id: Uuid
  answered_at: IsoDateTime
  rerun_queued: boolean
}

// --- opportunities (api/opportunities.py) ------------------------------------

export interface ComplianceDecision {
  solicitation_id?: string
  eligible?: boolean
  reasons?: string[]
  flags?: string[]
  manual_review?: boolean
  quarantined?: boolean
  [key: string]: unknown
}

export interface Opportunity {
  id: Uuid
  source: string
  url: string | null
  title: string
  organization: string | null
  employment_type: EmploymentType
  status: OpportunityStatus
  language: string
  location: string | null
  response_deadline: IsoDateTime | null
  fit_score: number | null
  score_breakdown: Record<string, unknown> | null
  compliance_decision: ComplianceDecision | null
  discard_reason: string | null
  manual_review: boolean
}

export interface SourcingQueued {
  queued: boolean
}

// --- workloads and LLC profiles (api/workloads.py, api/ledger.py) -------------

export interface Workload {
  id: Uuid
  company: string
  role: string
  employment_type: EmploymentType
  status: WorkloadStatus
  timezone: string
  data_class: DataClass
  pay_basis: PayBasis
  ai_use_policy: AIUsePolicy
  allow_cloud_llm: boolean
  disclosure_required: boolean
  llc_profile_id: Uuid | null
}

/** GET /workloads/{id}: every operating and policy field (api/workloads.py WorkloadOut). */
export interface WorkloadDetail extends Workload {
  government_funded: boolean
  exclusivity_clause: boolean
  approved_ai_tools: string[]
  jurisdiction: string
  core_hours: Record<string, unknown>
  expected_weekly_hours: number | null
  competitors: string[]
  compensation_amount: DecimalString | null
  compensation_unit: CompensationUnit | null
  currency: string
  retirement_deferral_ytd: DecimalString
  retirement_deferral_year: number | null
  subcontract_paid_total: DecimalString | null
  subcontract_paid_to_others: DecimalString | null
}

export type CompensationUnit = 'hour' | 'year' | 'fixed' | 'month'

export interface WorkloadCreate {
  company: string
  role: string
  employment_type: EmploymentType
  status?: WorkloadStatus
  opportunity_id?: Uuid | null
  llc_profile_id?: Uuid | null
  compensation_amount?: string | null
  compensation_unit?: CompensationUnit | null
  currency?: string
  timezone?: string
  language?: string
  expected_weekly_hours?: number | null
  competitors?: string[]
  source_url?: string | null
  data_class?: DataClass | null
  pay_basis?: PayBasis
  government_funded?: boolean
  exclusivity_clause?: boolean
  disclosure_required?: boolean
  ai_use_policy?: AIUsePolicy
  approved_ai_tools?: string[]
  allow_cloud_llm?: boolean
  jurisdiction?: string
}

/** Operating details only; policy fields change through the policy endpoint. */
export interface WorkloadUpdate {
  status?: WorkloadStatus
  timezone?: string
  expected_weekly_hours?: number | null
  competitors?: string[]
  compensation_amount?: string | null
  retirement_deferral_ytd?: string | null
  retirement_deferral_year?: number | null
  subcontract_paid_total?: string | null
  subcontract_paid_to_others?: string | null
}

export interface WorkloadPolicy {
  id: Uuid
  employment_type: EmploymentType
  data_class: DataClass
  pay_basis: PayBasis
  government_funded: boolean
  exclusivity_clause: boolean
  disclosure_required: boolean
  ai_use_policy: AIUsePolicy
  approved_ai_tools: string[]
  allow_cloud_llm: boolean
  jurisdiction: string
}

export type WorkloadPolicyUpdate = Partial<Omit<WorkloadPolicy, 'id' | 'employment_type'>>

export interface CredentialRecord {
  verified: boolean
  expires: IsoDate | null
}

export interface SamEntityStatus {
  registration_active: boolean
  active_exclusion: boolean
  checked_on: IsoDate
  source?: string
}

export interface LLCProfileIn {
  entity_name: string
  uei: string
  cage_code: string
  sam_expiration_date: IsoDate
  naics_codes: string[]
  verified_set_asides: string[]
  credentials: Record<string, CredentialRecord>
  sam_status: SamEntityStatus | null
}

export interface LLCProfile {
  id: Uuid
  entity_name: string
  uei: string
  cage_code: string
  sam_expiration_date: IsoDate
  naics_codes: string[]
  verified_set_asides: string[]
  /** Credentials by key, plus the SAM status under SAM_STATUS_KEY. */
  active_clearances: Record<string, unknown>
}

/** chimera.acquisition.compliance.SAM_STATUS_KEY */
export const SAM_STATUS_KEY = 'SAM_ENTITY_STATUS'

// --- applications (api/applications.py) -------------------------------------

export interface DraftRequest {
  workload_id: Uuid
  opportunity_id: Uuid
}

export interface DraftQueued {
  workload_id: Uuid
  opportunity_id: Uuid
  queued: boolean
}

export interface SubmissionRecorded {
  application_id: Uuid
  status: ApplicationStatus
}

export interface ApplicationSummary {
  id: Uuid
  workload_id: Uuid
  status: ApplicationStatus
  ats_portal_url: string | null
  regional_format: string | null
  user_verified_submission: boolean
  submitted_at: IsoDateTime | null
  notes: string | null
  created_at: IsoDateTime
  has_draft: boolean
}

export interface ApplicationDetail extends ApplicationSummary {
  /** chimera.application.drafter.ApplicationDraft, stored as JSON. Older rows may differ,
   *  so every part is optional and the view falls back to raw JSON. */
  draft_content: ApplicationDraftContent | null
}

// chimera.application.formats / guard
export interface DraftClaim {
  text: string
  fact_ids: string[]
  denies_outside_work?: boolean
}

export interface ResumeExperience {
  title: string
  company: string
  start: string
  end?: string | null
  location?: string | null
  bullets?: string[]
}

export interface ResumeDocument {
  full_name: string
  email: string
  phone?: string | null
  location?: string | null
  links?: string[]
  summary?: string[]
  experience?: ResumeExperience[]
  education?: { degree: string; institution: string; year?: number | null }[]
  skills?: string[]
  certifications?: string[]
  languages?: { language: string; level: string }[]
}

export interface CoverLetterDocument {
  full_name: string
  email: string
  phone?: string | null
  organization?: string | null
  role: string
  paragraphs: string[]
}

export interface ApplicationDraftContent {
  opportunity?: {
    title?: string
    organization?: string | null
    location?: string | null
    language?: string
    url?: string | null
    employment_type?: EmploymentType
    text?: string
  }
  format?: string
  resume?: ResumeDocument
  cover_letter?: CoverLetterDocument
  claims?: DraftClaim[]
  [key: string]: unknown
}

// --- swarm (api/swarm.py, api/routes.py) ------------------------------------

export interface DryRunReport {
  scenarios: number
  covered: string[]
  uncovered: string[]
  errors: string[]
}

export interface SwarmVersion {
  id: Uuid
  version: number
  is_active: boolean
  blueprint_approved: boolean
  template_id: string | null
  template_version: number | null
  created_at: IsoDateTime
  dry_run: DryRunReport | null
  mermaid: string
}

export interface RecompileResponse {
  workload_id: Uuid
  job_id: string
  status: 'queued'
}

// --- presence (api/presence.py) ---------------------------------------------

export interface Presence {
  status: PresenceStatus
  since: IsoDateTime | null
  until: IsoDateTime | null
  basis: string
}

// --- ledger and compliance (api/ledger.py, schemas.py) -----------------------

export interface TimeEntry {
  id: Uuid
  workload_id: Uuid
  started_at: IsoDateTime
  ended_at: IsoDateTime
  billable: boolean
  certified: boolean
  description: string | null
  hours: number
}

export interface TimeEntryList {
  items: TimeEntry[]
  total_hours: number
}

export interface TimeEntryCreate {
  workload_id: Uuid
  started_at: IsoDateTime
  ended_at: IsoDateTime
  billable?: boolean | null
  certified?: boolean
  description?: string | null
}

export interface Timesheet {
  workload_id: Uuid
  company: string
  period_from: IsoDateTime
  period_to: IsoDateTime
  entries: TimeEntry[]
  total_hours: number
}

export type ComplianceLevel = 'ok' | 'alert' | 'over_limit' | 'unknown'

export interface CompliancePanel {
  as_of: IsoDate
  sam_registrations: {
    llc_profile_id: Uuid
    entity_name: string
    uei: string
    sam_expiration_date: IsoDate
    days_left: number
    alert: boolean
  }[]
  subcontracting: {
    workload_id: Uuid
    company: string
    paid_total: number | null
    paid_to_others: number | null
    percent: number | null
    alert_percent: number
    limit_percent: number
    level: ComplianceLevel
  }[]
  retirement_deferrals: {
    year: number
    total_ytd: number
    limit: number | null
    remaining: number | null
    level: ComplianceLevel
    note: string
  }
  eu_working_time: {
    eu_workload_ids: Uuid[]
    reference_weeks: number
    average_weekly_hours: number
    limit_hours: number
    warning: boolean
  }
  unknown_ai_policy: { workload_id: Uuid; company: string; role: string }[]
}

export interface PortfolioItem {
  workload_id: Uuid
  company: string
  role: string
  employment_type: EmploymentType
  status: WorkloadStatus
  timezone: string
  automatability_score: number | null
  tasks_handled: number
  human_hours: number
  automation_roi: number | null
  swarm_health: 'healthy' | 'degraded' | 'missing'
  disclosure_required: boolean
  disclosure_missing: boolean
}

export interface Portfolio {
  workloads: PortfolioItem[]
}

// --- entities (api/entities.py, chimera.entities) -----------------------------

export const ENTITY_TYPES = ['LLC', 'CORPORATION', 'PARTNERSHIP'] as const
export type EntityType = (typeof ENTITY_TYPES)[number]

export const TAX_CLASSIFICATIONS = ['DISREGARDED', 'PARTNERSHIP', 'S_CORP', 'C_CORP'] as const
export type TaxClassification = (typeof TAX_CLASSIFICATIONS)[number]

export const ENTITY_STATUSES = [
  'PROPOSED',
  'APPROVED',
  'FILING',
  'FORMED',
  'ACTIVE',
  'DISSOLVING',
  'DISSOLVED',
  'REJECTED',
] as const
export type EntityStatus = (typeof ENTITY_STATUSES)[number]
/** The statuses POST /entities accepts for an entity the user already owns. */
export const REGISTERABLE_ENTITY_STATUSES = ['ACTIVE', 'FORMED', 'DISSOLVING'] as const

export type EntityOrigin = 'EXTERNAL' | 'CHIMERA'

export const BUSINESS_REASONS = [
  'LIABILITY_SEGREGATION',
  'CLIENT_REQUIRES_SEPARATE_ENTITY',
  'NO_ENTITY_YET',
] as const
export type BusinessReason = (typeof BUSINESS_REASONS)[number]

export const ENTITY_ACTION_KINDS = [
  'FORM',
  'DBA',
  'FOREIGN_QUALIFY',
  'ANNUAL_REPORT',
  'REGISTERED_AGENT',
  'EIN',
  'TAX_ELECTION',
  'OPEN_BANK_ACCOUNT',
  'SAM_REGISTRATION',
  'DISSOLVE',
] as const
export type EntityActionKind = (typeof ENTITY_ACTION_KINDS)[number]

export const ENTITY_ACTION_STATUSES = [
  'PROPOSED',
  'APPROVED',
  'REJECTED',
  'SUBMITTED',
  'WAITING_ON_HUMAN_STEP',
  'COMPLETED',
  'FAILED',
  'CANCELLED',
] as const
export type EntityActionStatus = (typeof ENTITY_ACTION_STATUSES)[number]
/** chimera.entities.enums.OPEN_ACTION_STATUSES */
export const OPEN_ENTITY_ACTION_STATUSES: readonly EntityActionStatus[] = [
  'PROPOSED',
  'APPROVED',
  'SUBMITTED',
  'WAITING_ON_HUMAN_STEP',
]

export type DeadlineKind =
  | 'ANNUAL_REPORT'
  | 'FRANCHISE_TAX'
  | 'REGISTERED_AGENT_RENEWAL'
  | 'FEDERAL_RETURN'
  | 'SAM_RENEWAL'
  | 'STATE_VERIFY'

export type PlanDecision =
  | 'NO_ENTITY_NEEDED'
  | 'REUSE'
  | 'DBA'
  | 'FOREIGN_QUALIFY'
  | 'NEW_ENTITY'
  | 'BLOCKED'

export interface LegalEntity {
  id: Uuid
  legal_name: string
  entity_type: EntityType
  tax_classification: TaxClassification
  formation_state: string
  foreign_qualified_states: string[]
  dba_names: string[]
  status: EntityStatus
  origin: EntityOrigin
  business_reason: BusinessReason | null
  reason_text: string | null
  govcon_intended: boolean
  opportunity_id: Uuid | null
  ein: string | null
  ein_verified_at: IsoDateTime | null
  ein_verified_by: string | null
  provider: string | null
  provider_order_id: string | null
  formed_on: IsoDate | null
  annual_receipts: DecimalString | null
  employee_count: number | null
  size_figures_as_of: IsoDate | null
  size_verified_at: IsoDateTime | null
  size_verified_by: string | null
  llc_profile_id: Uuid | null
  register_reviewed_at: IsoDateTime | null
  register_reviewed_by: string | null
  created_at: IsoDateTime
}

export interface EntityIn {
  legal_name: string
  entity_type: EntityType
  tax_classification: TaxClassification
  formation_state: string
  foreign_qualified_states: string[]
  dba_names: string[]
  status: EntityStatus
  formed_on: IsoDate | null
  ein: string | null
  govcon_intended: boolean
  llc_profile_id: Uuid | null
}

export interface EntityStanding {
  entity_id: Uuid
  in_good_standing: boolean
  reasons: string[]
}

export interface SizeIn {
  annual_receipts: DecimalString
  employee_count: number
  as_of: IsoDate
  verified_by: string
}

export interface AggregateSize {
  annual_receipts: DecimalString
  employee_count: number
  entity_ids: Uuid[]
  oldest_figures_as_of: IsoDate
  register_reviewed_at: IsoDateTime
}

export interface AggregateSizeResult {
  available: boolean
  size: AggregateSize | null
  blockers: string[]
}

/** One checklist item of what only the human may do (entities/human_steps.py). */
export interface HumanStep {
  id: string
  text: string
  done_at: IsoDateTime | null
  done_by: string | null
}

export interface EntityAction {
  id: Uuid
  entity_id: Uuid
  opportunity_id: Uuid | null
  kind: EntityActionKind
  status: EntityActionStatus
  payload: Record<string, unknown>
  cost_estimate: DecimalString | null
  annual_cost: DecimalString | null
  human_steps: HumanStep[]
  approved_by: string | null
  approved_at: IsoDateTime | null
  rejected_by: string | null
  provider: string | null
  provider_ref: string | null
  submitted_at: IsoDateTime | null
  completed_at: IsoDateTime | null
  error: string | null
  ein_day: IsoDate | null
  created_at: IsoDateTime
}

/** api/entities.py ApproveIn. legal_name is required to approve a FORM action. */
export interface ApproveActionIn {
  approved_by: string
  legal_name?: string | null
}

export interface ApproveActionOut {
  action: EntityAction
  submit_queued: boolean
}

export interface PlannedAction {
  kind: EntityActionKind
  entity_id: Uuid | null
  summary: string
  state: string | null
  name: string | null
  cost_estimate: DecimalString | null
  annual_cost: DecimalString | null
  follow_on: boolean
}

export interface EntityPlan {
  opportunity_id: Uuid
  decision: PlanDecision
  entity_id: Uuid | null
  entity_name: string | null
  business_reason: BusinessReason | null
  reason_text: string | null
  target_state: string | null
  reasons: string[]
  assumptions: string[]
  warnings: string[]
  recommendation: string | null
  actions: PlannedAction[]
  cost_estimate: DecimalString | null
  annual_carrying_cost: DecimalString | null
  timeline_days: number | null
  sam_lead_time_ok: boolean | null
}

/** chimera.entities.planner.PlanRequest (query for GET, body for POST). */
export interface PlanRequest {
  reason?: string | null
  reason_text?: string | null
  dba_name?: string | null
  entity_id?: Uuid | null
}

export interface ProposedPlan {
  plan: EntityPlan
  actions: EntityAction[]
}

export interface ComplianceDeadline {
  id: Uuid
  entity_id: Uuid
  kind: DeadlineKind
  jurisdiction: string
  due_date: IsoDate
  done_at: IsoDateTime | null
  done_by: string | null
  description: string | null
  source: string
}

export interface IntercompanyAgreement {
  id: Uuid
  entity_id: Uuid
  counterparty_entity_id: Uuid
  signed_on: IsoDate
  recorded_by: string
  expires_on: IsoDate | null
  document_ref: string | null
}

export interface AgreementIn {
  counterparty_entity_id: Uuid
  signed_on: IsoDate
  recorded_by: string
  expires_on?: IsoDate | null
  document_ref?: string | null
}

export interface AgreementDraftQuery {
  counterparty_entity_id: Uuid
  services?: string
  fee_basis?: string
  signer_name?: string
}

// --- treasury (api/treasury.py, chimera.treasury.enums) -----------------------

export const BANK_PROVIDERS = ['MERCURY', 'MANUAL'] as const
export type BankProviderKind = (typeof BANK_PROVIDERS)[number]

export const ACCOUNT_PURPOSES = ['OPERATING', 'TAX_RESERVE', 'PAYROLL', 'SAM_REMITTANCE'] as const
export type AccountPurpose = (typeof ACCOUNT_PURPOSES)[number]

export const TRANSFER_RULE_KINDS = ['PERCENT_OF_DEPOSIT', 'SWEEP_ABOVE_BALANCE'] as const
export type TransferRuleKind = (typeof TRANSFER_RULE_KINDS)[number]

export type TransferRuleStatus = 'PROPOSED' | 'ACTIVE' | 'PAUSED'

export const TRANSFER_STATUSES = [
  'PROPOSED',
  'APPROVED',
  'SENT',
  'SETTLED',
  'FAILED',
  'REJECTED',
  'CANCELLED',
] as const
export type TransferStatus = (typeof TRANSFER_STATUSES)[number]

export type TransferOrigin = 'RULE' | 'REQUEST'

export const TRANSFER_CHARACTERS = [
  'OWN_ACCOUNT',
  'OWNER_DRAW',
  'INTERCOMPANY',
  'THIRD_PARTY',
  'TAX_PAYMENT',
  'PAYROLL',
] as const
export type TransferCharacter = (typeof TRANSFER_CHARACTERS)[number]

export const PAYMENT_RAILS = ['INTERNAL', 'ACH', 'WIRE', 'RTP'] as const
export type PaymentRail = (typeof PAYMENT_RAILS)[number]

export interface BankAccount {
  id: Uuid
  entity_id: Uuid
  provider: BankProviderKind
  purpose: AccountPurpose
  external_account_id: string | null
  last4: string | null
  /** The NAME of the env var holding the entity's own token; never the token. */
  token_env: string | null
  verified_at: IsoDateTime | null
  verified_by: string | null
}

export interface AccountIn {
  entity_id: Uuid
  provider: BankProviderKind
  purpose: AccountPurpose
  external_account_id: string | null
  last4: string | null
  token_env: string | null
}

export interface Payee {
  id: Uuid
  entity_id: Uuid
  name: string
  provider_recipient_id: string
  first_seen_at: IsoDateTime
  details_changed_at: IsoDateTime | null
  active: boolean
  linked_account_id: Uuid | null
  linked_by: string | null
}

export interface TransferRule {
  id: Uuid
  entity_id: Uuid
  from_account_id: Uuid
  to_account_id: Uuid
  kind: TransferRuleKind
  /** PERCENT_OF_DEPOSIT: {percent}; SWEEP_ABOVE_BALANCE: {keep_balance}. Decimal strings. */
  parameters: Record<string, unknown>
  per_transfer_cap: DecimalString
  monthly_cap: DecimalString
  status: TransferRuleStatus
  description: string | null
  approved_by: string | null
  approved_at: IsoDateTime | null
}

export interface RuleIn {
  entity_id: Uuid
  from_account_id: Uuid
  to_account_id: Uuid
  kind: TransferRuleKind
  parameters: Record<string, string>
  per_transfer_cap: DecimalString
  monthly_cap: DecimalString
  description?: string | null
}

export interface Transfer {
  id: Uuid
  entity_id: Uuid
  from_account_id: Uuid
  to_account_id: Uuid | null
  payee_id: Uuid | null
  amount: DecimalString
  status: TransferStatus
  origin: TransferOrigin
  character: TransferCharacter
  rail: PaymentRail
  rule_id: Uuid | null
  within_rule_limits: boolean
  source_transaction_id: string | null
  idempotency_key: string
  requested_by: string | null
  approved_by: string | null
  approved_at: IsoDateTime | null
  rejected_by: string | null
  external_id: string | null
  sent_at: IsoDateTime | null
  settled_at: IsoDateTime | null
  reason: string | null
  error: string | null
  created_at: IsoDateTime
}

export interface TransferRequestIn {
  entity_id: Uuid
  from_account_id: Uuid
  amount: DecimalString
  character: TransferCharacter
  rail: PaymentRail
  to_account_id?: Uuid | null
  payee_id?: Uuid | null
  requested_by: string
  reason?: string | null
}

export interface OwnerDrawIn {
  entity_id: Uuid
  from_account_id: Uuid
  payee_id: Uuid
  amount: DecimalString
  rail: PaymentRail
  requested_by: string
  reason?: string | null
}

export interface ApproveTransferOut {
  transfer: Transfer
  execution_queued: boolean
}

export interface BankFlag {
  id: Uuid
  bank_account_id: Uuid
  entity_id: Uuid
  external_id: string
  /** Negative means money left the account. */
  amount: DecimalString
  status: string
  kind: string | null
  counterparty_name: string | null
  posted_at: IsoDateTime | null
  flag_reason: string | null
}
