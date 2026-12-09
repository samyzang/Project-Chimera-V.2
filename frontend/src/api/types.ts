// Types mirroring the FastAPI schemas in src/chimera/api/ (schemas.py and each router).
// Datetimes arrive as ISO strings; UUIDs as strings.

export type Uuid = string
export type IsoDateTime = string
export type IsoDate = string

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

export type ApplicationStatus =
  | 'DRAFTING'
  | 'AWAITING_REVIEW'
  | 'SUBMITTED'
  | 'WITHDRAWN'
  | 'REJECTED'
  | 'OFFER'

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
  created_at: IsoDateTime
  expires_at: IsoDateTime | null
}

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
