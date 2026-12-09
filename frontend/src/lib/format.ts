// Display helpers. Badge classes are literal strings so the CSS build keeps them.

import type {
  AIUsePolicy,
  ApprovalStatus,
  ComplianceLevel,
  DataClass,
  OpportunityStatus,
  PresenceStatus,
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

export const approvalStatusBadge: Record<ApprovalStatus, string> = {
  PENDING: 'bg-yellow-lt',
  APPROVED: 'bg-green-lt',
  EDITED: 'bg-teal-lt',
  REJECTED: 'bg-red-lt',
  EXPIRED: 'bg-secondary-lt',
}

export const opportunityStatusBadge: Record<OpportunityStatus, string> = {
  NEW: 'bg-blue-lt',
  SHORTLISTED: 'bg-green-lt',
  DISCARDED: 'bg-secondary-lt',
  APPLYING: 'bg-purple-lt',
  CONVERTED: 'bg-teal-lt',
}

export const workloadStatusBadge: Record<WorkloadStatus, string> = {
  SOURCED: 'bg-secondary-lt',
  APPLYING: 'bg-blue-lt',
  INTERVIEWING: 'bg-purple-lt',
  ACTIVE: 'bg-green-lt',
  PAUSED: 'bg-yellow-lt',
  ENDED: 'bg-secondary-lt',
  REJECTED: 'bg-red-lt',
}

export const dataClassBadge: Record<DataClass, string> = {
  PUBLIC: 'bg-secondary-lt',
  FCI: 'bg-orange-lt',
  CUI: 'bg-red-lt',
}

export const aiPolicyBadge: Record<AIUsePolicy, string> = {
  UNKNOWN: 'bg-red-lt',
  ALLOWED: 'bg-green-lt',
  APPROVED_TOOLS_ONLY: 'bg-yellow-lt',
  PROHIBITED: 'bg-secondary-lt',
}

export const presenceBadge: Record<PresenceStatus, string> = {
  BUSY: 'bg-red text-red-fg',
  ACTIVE: 'bg-green text-green-fg',
  AWAY: 'bg-secondary text-secondary-fg',
}

export const complianceLevelBadge: Record<ComplianceLevel, string> = {
  ok: 'bg-green-lt',
  alert: 'bg-yellow-lt',
  over_limit: 'bg-red-lt',
  unknown: 'bg-secondary-lt',
}

/** Confidence bar colour: below 50% red, below 80% yellow, else green. */
export function confidenceBar(value: number | null): string {
  if (value === null) return 'bg-secondary'
  if (value < 0.5) return 'bg-red'
  if (value < 0.8) return 'bg-yellow'
  return 'bg-green'
}

export function fitScoreClass(value: number | null): string {
  if (value === null) return 'text-secondary'
  if (value >= 70) return 'text-green'
  if (value >= 40) return 'text-yellow'
  return 'text-red'
}
