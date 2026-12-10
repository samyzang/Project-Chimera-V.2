// Display helpers. Status tones map to the pill and meter tones in DESIGN.md.

import type {
  AIUsePolicy,
  ApplicationStatus,
  ApprovalStatus,
  ComplianceLevel,
  DataClass,
  EntityActionStatus,
  EntityStatus,
  OpportunityStatus,
  PlanDecision,
  PresenceStatus,
  TransferRuleStatus,
  TransferStatus,
  WorkloadStatus,
} from '../api/types'

const dateTime = new Intl.DateTimeFormat(undefined, {
  year: 'numeric',
  month: 'short',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
})
const dateOnly = new Intl.DateTimeFormat(undefined, {
  year: 'numeric',
  month: 'short',
  day: 'numeric',
})

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? value : dateTime.format(d)
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return '—'
  // Plain dates (YYYY-MM-DD) are calendar dates; don't shift them by timezone.
  const d = /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(`${value}T00:00:00`) : new Date(value)
  return Number.isNaN(d.getTime()) ? value : dateOnly.format(d)
}

export function relativeTime(value: string | null | undefined, now: Date = new Date()): string {
  if (!value) return '—'
  const diffMs = new Date(value).getTime() - now.getTime()
  const mins = Math.round(diffMs / 60000)
  const abs = Math.abs(mins)
  const unit = abs < 60 ? `${abs} min` : abs < 48 * 60 ? `${Math.round(abs / 60)} h` : `${Math.round(abs / 1440)} d`
  if (abs < 1) return 'just now'
  return mins < 0 ? `${unit} ago` : `in ${unit}`
}

export function formatPercent(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  return `${Math.round(value * 100)}%`
}

export function formatNumber(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined) return '—'
  return value.toFixed(digits)
}

export function humanize(value: string): string {
  return value.replace(/_/g, ' ').toLowerCase().replace(/^\w/, (c) => c.toUpperCase())
}

const KIND_LABELS: Record<string, string> = {
  FORM: 'Form a new entity',
  FOREIGN_QUALIFY: 'Foreign qualification',
}

/** Label for an entity action or deadline kind, keeping acronyms such as EIN, SAM and DBA. */
export function kindLabel(value: string): string {
  return KIND_LABELS[value] ?? humanize(value).replace(/\b(ein|sam|dba|llc)\b/gi, (w) => w.toUpperCase())
}

export const approvalStatusBadge: Record<ApprovalStatus, string> = {
  PENDING: 'tone-warning',
  APPROVED: 'tone-success',
  EDITED: 'tone-success',
  REJECTED: 'tone-danger',
  EXPIRED: 'tone-neutral',
}

export const opportunityStatusBadge: Record<OpportunityStatus, string> = {
  NEW: 'tone-info',
  SHORTLISTED: 'tone-success',
  DISCARDED: 'tone-neutral',
  APPLYING: 'tone-accent',
  CONVERTED: 'tone-success',
}

export const workloadStatusBadge: Record<WorkloadStatus, string> = {
  SOURCED: 'tone-neutral',
  APPLYING: 'tone-info',
  INTERVIEWING: 'tone-accent',
  ACTIVE: 'tone-success',
  PAUSED: 'tone-warning',
  ENDED: 'tone-neutral',
  REJECTED: 'tone-danger',
}

export const dataClassBadge: Record<DataClass, string> = {
  PUBLIC: 'tone-neutral',
  FCI: 'tone-notice',
  CUI: 'tone-danger',
}

export const aiPolicyBadge: Record<AIUsePolicy, string> = {
  UNKNOWN: 'tone-danger',
  ALLOWED: 'tone-success',
  APPROVED_TOOLS_ONLY: 'tone-warning',
  PROHIBITED: 'tone-neutral',
}

export const presenceBadge: Record<PresenceStatus, string> = {
  BUSY: 'tone-danger solid',
  ACTIVE: 'tone-success solid',
  AWAY: 'tone-neutral solid',
}

export const complianceLevelBadge: Record<ComplianceLevel, string> = {
  ok: 'tone-success',
  alert: 'tone-warning',
  over_limit: 'tone-danger',
  unknown: 'tone-neutral',
}

export const applicationStatusBadge: Record<ApplicationStatus, string> = {
  DRAFTING: 'tone-neutral',
  AWAITING_REVIEW: 'tone-warning',
  SUBMITTED: 'tone-success',
  WITHDRAWN: 'tone-neutral',
  REJECTED: 'tone-danger',
  OFFER: 'tone-success',
}

export const entityStatusBadge: Record<EntityStatus, string> = {
  PROPOSED: 'tone-info',
  APPROVED: 'tone-accent',
  FILING: 'tone-accent',
  FORMED: 'tone-success',
  ACTIVE: 'tone-success',
  DISSOLVING: 'tone-notice',
  DISSOLVED: 'tone-neutral',
  REJECTED: 'tone-neutral',
}

export const actionStatusBadge: Record<EntityActionStatus, string> = {
  PROPOSED: 'tone-warning',
  APPROVED: 'tone-info',
  REJECTED: 'tone-neutral',
  SUBMITTED: 'tone-accent',
  WAITING_ON_HUMAN_STEP: 'tone-notice',
  COMPLETED: 'tone-success',
  FAILED: 'tone-danger',
  CANCELLED: 'tone-neutral',
}

export const transferStatusBadge: Record<TransferStatus, string> = {
  PROPOSED: 'tone-warning',
  APPROVED: 'tone-info',
  SENT: 'tone-accent',
  SETTLED: 'tone-success',
  FAILED: 'tone-danger',
  REJECTED: 'tone-neutral',
  CANCELLED: 'tone-neutral',
}

export const ruleStatusBadge: Record<TransferRuleStatus, string> = {
  PROPOSED: 'tone-warning',
  ACTIVE: 'tone-success',
  PAUSED: 'tone-neutral',
}

export const planDecisionBadge: Record<PlanDecision, string> = {
  NO_ENTITY_NEEDED: 'tone-neutral',
  REUSE: 'tone-success',
  DBA: 'tone-info',
  FOREIGN_QUALIFY: 'tone-accent',
  NEW_ENTITY: 'tone-notice',
  BLOCKED: 'tone-danger',
}

/** Today's calendar date in UTC (YYYY-MM-DD), the day the API uses for deadlines. */
export function utcToday(now: Date = new Date()): string {
  return now.toISOString().slice(0, 10)
}

/** Whole days from `today` to a YYYY-MM-DD date; negative when it is past. */
export function daysUntil(date: string, today: string = utcToday()): number {
  return Math.round((Date.parse(`${date}T00:00:00Z`) - Date.parse(`${today}T00:00:00Z`)) / 86_400_000)
}

/** Confidence bar colour: below 50% red, below 80% yellow, else green. */
export function confidenceBar(value: number | null): string {
  if (value === null) return ''
  if (value < 0.5) return 'tone-danger'
  if (value < 0.8) return 'tone-warning'
  return 'tone-success'
}

export function fitScoreClass(value: number | null): string {
  if (value === null) return 'text-secondary'
  if (value >= 70) return 'text-success'
  if (value >= 40) return 'text-warning'
  return 'text-danger'
}
