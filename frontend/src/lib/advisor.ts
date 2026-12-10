// Display and gating rules for the Advisor screen.
//
// Research findings, sources, provenance and advisor answers are written by a
// model reading the open web: every string is untrusted. They are rendered as
// text only (never v-html), and only http(s) URLs ever become links.

import { ApiError } from '../api/client'
import type {
  AdvisorBudget,
  AdvisorCitation,
  AdvisorProposal,
  Effort,
  FindingKind,
  ProposalDecision,
  ProposalStatus,
  Risk,
  RunStatus,
} from '../api/types'
import { formatMoney, toCents } from './money'
import { describeError } from './useAsync'

export const NEVER_APPLIES =
  'Chimera never applies a proposal itself; an accepted proposal is a brief for you to implement.'

export const ADVISOR_OFF_TITLE = 'The advisor is switched off'
export const ADVISOR_OFF_STEPS =
  'To turn it on, set CHIMERA_ADVISOR_ENABLED=true and an Anthropic API key in .env, then run ./scripts/start.sh update.'

// --- links -------------------------------------------------------------------

/** The URL as an href if it is an absolute http(s) URL; otherwise null (shown as text). */
export function safeHttpUrl(value: unknown): string | null {
  if (typeof value !== 'string') return null
  const text = value.trim()
  if (!/^https?:\/\//i.test(text)) return null
  try {
    const url = new URL(text)
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return null
    if (!url.hostname) return null
    return url.href
  } catch {
    return null
  }
}

/** Host and path of a URL, for a compact link label. */
export function linkLabel(href: string): string {
  try {
    const url = new URL(href)
    const path = url.pathname === '/' ? '' : url.pathname
    const label = `${url.hostname}${path}`
    return label.length > 72 ? `${label.slice(0, 71)}…` : label
  } catch {
    return href
  }
}

// --- decisions ---------------------------------------------------------------

/** Mirrors chimera.advisor.findings._TRANSITIONS. */
const TRANSITIONS: Record<ProposalStatus, readonly ProposalDecision[]> = {
  NEW: ['ACCEPTED', 'REJECTED', 'SNOOZED'],
  SNOOZED: ['ACCEPTED', 'REJECTED', 'SNOOZED'],
  ACCEPTED: ['DONE', 'REJECTED'],
  REJECTED: [],
  DONE: [],
}

export function allowedDecisions(status: ProposalStatus): readonly ProposalDecision[] {
  return TRANSITIONS[status]
}

/**
 * Why Accept is disabled, or null when it may be pressed. A proposal that touches
 * a CLAUDE.md invariant needs the explicit acknowledgement (the API answers 422
 * without it).
 */
export function acceptBlocker(
  proposal: Pick<AdvisorProposal, 'status' | 'touches_invariant'>,
  acknowledged: boolean,
): string | null {
  if (!TRANSITIONS[proposal.status].includes('ACCEPTED')) {
    return `This proposal is ${proposal.status.toLowerCase()}, so it cannot be accepted.`
  }
  if (proposal.touches_invariant && !acknowledged) {
    return 'Tick the acknowledgement about the invariants first.'
  }
  return null
}

/** The decision request's snooze date: 09:00 local time on a YYYY-MM-DD date, as ISO. */
export function snoozeUntil(date: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return null
  const d = new Date(`${date}T09:00:00`)
  return Number.isNaN(d.getTime()) ? null : d.toISOString()
}

/** Why a snooze date cannot be sent, or null. */
export function snoozeProblem(date: string, now: Date = new Date()): string | null {
  const iso = snoozeUntil(date)
  if (!iso) return 'Pick the date to bring it back.'
  if (new Date(iso).getTime() <= now.getTime()) return 'Pick a date in the future.'
  return null
}

/** YYYY-MM-DD, `days` from now, in local time (the date input's format). */
export function localDatePlus(days: number, now: Date = new Date()): string {
  const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() + days)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

// --- budget ------------------------------------------------------------------

/** "$0.42"; an estimate under a cent but above zero reads "under $0.01". */
export function formatUsdEstimate(value: string | null | undefined): string {
  if (value === null || value === undefined) return '—'
  const cents = toCents(value)
  if (cents === 0n && /[1-9]/.test(value)) return 'under $0.01'
  return formatMoney(value)
}

export interface BudgetView {
  runsText: string
  runsLeftText: string
  spendText: string
  spendLeftText: string
  /** 0..1 share of the daily ceiling spent, for the meter. */
  spendRatio: number
  spendTone: 'tone-success' | 'tone-warning' | 'tone-danger'
  /** True when no further run can start today. */
  capReached: boolean
  activityText: string
}

/** Today's budget as text. Spend is compared in exact cents, never as floats. */
export function budgetView(b: AdvisorBudget): BudgetView {
  const spent = toCents(b.spend_today_usd) ?? 0n
  const ceiling = toCents(b.daily_spend_ceiling_usd) ?? 0n
  const ratio = ceiling > 0n ? Math.min(1, Number((spent * 1000n) / ceiling) / 1000) : spent > 0n ? 1 : 0
  const remaining = toCents(b.spend_remaining_usd) ?? 0n
  const capReached = b.runs_remaining - b.queued <= 0 || remaining <= 0n
  const active: string[] = []
  if (b.running) active.push(`${b.running} running`)
  if (b.queued) active.push(`${b.queued} queued`)
  return {
    runsText: `${b.runs_today} of ${b.max_runs_per_day} runs`,
    runsLeftText:
      b.runs_remaining === 1 ? '1 run left today' : `${b.runs_remaining} runs left today`,
    spendText: `${formatUsdEstimate(b.spend_today_usd)} of ${formatMoney(b.daily_spend_ceiling_usd)}`,
    spendLeftText: `${formatMoney(b.spend_remaining_usd)} left today`,
    spendRatio: ratio,
    spendTone: ratio >= 1 ? 'tone-danger' : ratio >= 0.8 ? 'tone-warning' : 'tone-success',
    capReached,
    activityText: active.length ? active.join(', ') : 'No runs in progress',
  }
}

// --- errors ------------------------------------------------------------------

function detailOf(body: unknown): string {
  if (body && typeof body === 'object' && 'detail' in body) {
    const detail = (body as { detail: unknown }).detail
    if (typeof detail === 'string') return detail
  }
  return ''
}

/** A 503 from an advisor endpoint because CHIMERA_ADVISOR_ENABLED is off. */
export function isAdvisorOff(err: unknown): boolean {
  return (
    err instanceof ApiError &&
    err.status === 503 &&
    /advisor is off|CHIMERA_ADVISOR_ENABLED/i.test(detailOf(err.body))
  )
}

/** Error copy for an advisor action that blames nothing on the user and says what to do. */
export function advisorErrorMessage(err: unknown): string {
  if (isAdvisorOff(err)) return `${ADVISOR_OFF_TITLE}. ${ADVISOR_OFF_STEPS}`
  if (err instanceof ApiError && err.status === 409) {
    const detail = detailOf(err.body) || err.message
    if (/cap|ceiling/i.test(detail)) {
      return `Today's research budget is used up (${detail}). The budget resets at midnight UTC; scheduled topics run again then.`
    }
    return detail
  }
  if (err instanceof ApiError && err.status === 502) {
    return `The model call failed, so there is no answer this time. Try again in a minute. (${detailOf(err.body) || err.message})`
  }
  return describeError(err)
}

// --- citations ---------------------------------------------------------------

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/** The well-formed citations of an advisor message (model output, so checked). */
export function parseCitations(raw: unknown): AdvisorCitation[] {
  if (!Array.isArray(raw)) return []
  const out: AdvisorCitation[] = []
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue
    const { kind, ref } = item as Record<string, unknown>
    if ((kind === 'finding' || kind === 'proposal' || kind === 'doc') && typeof ref === 'string' && ref.trim()) {
      out.push({ kind, ref: ref.trim() })
    }
  }
  return out
}

/** Where a citation chip leads inside the dashboard, or null when it cannot link. */
export function citationRoute(c: AdvisorCitation): { path: string; query: Record<string, string> } | null {
  if (!UUID_RE.test(c.ref)) return null
  if (c.kind === 'finding') return { path: '/advisor/findings', query: { finding: c.ref.toLowerCase() } }
  if (c.kind === 'proposal') return { path: '/advisor', query: { proposal: c.ref.toLowerCase() } }
  return null
}

export function citationLabel(c: AdvisorCitation): string {
  if (c.kind === 'doc') return `Doc ${c.ref.length > 48 ? `…${c.ref.slice(-47)}` : c.ref}`
  const short = UUID_RE.test(c.ref) ? c.ref.slice(0, 8) : c.ref.slice(0, 24)
  return `${c.kind === 'finding' ? 'Finding' : 'Proposal'} ${short}`
}

// --- labels and tones ----------------------------------------------------------

export const proposalStatusBadge: Record<ProposalStatus, string> = {
  NEW: 'solid tone-warning',
  ACCEPTED: 'tone-accent',
  SNOOZED: 'tone-neutral',
  DONE: 'tone-success',
  REJECTED: 'tone-neutral',
}

export const proposalStatusLabel: Record<ProposalStatus, string> = {
  NEW: 'Needs decision',
  ACCEPTED: 'Accepted: brief ready',
  SNOOZED: 'Snoozed',
  DONE: 'Done',
  REJECTED: 'Rejected',
}

export const runStatusBadge: Record<RunStatus, string> = {
  QUEUED: 'tone-warning',
  RUNNING: 'tone-accent',
  COMPLETED: 'tone-success',
  STOPPED: 'tone-notice',
  FAILED: 'solid tone-danger',
}

export const findingKindLabel: Record<FindingKind, string> = {
  SECURITY: 'Security',
  FACT_CHANGE: 'Fact change',
  NEW_TOOL: 'New tool',
  IMPROVEMENT: 'Improvement',
  DEPRECATION: 'Deprecation',
}

export const riskTone: Record<Risk, string> = {
  LOW: 'text-success',
  MEDIUM: 'text-warning',
  HIGH: 'text-danger',
}

export const effortLabel: Record<Effort, string> = {
  SMALL: 'Small',
  MEDIUM: 'Medium',
  LARGE: 'Large',
}

const STOP_REASONS: Record<string, string> = {
  completed: 'Completed',
  disabled: 'Advisor switched off',
  max_runs_per_day: 'Daily run cap',
  daily_spend_ceiling: 'Daily spend ceiling',
  max_tool_calls_per_run: 'Tool-call cap',
  max_tokens_per_run: 'Token cap',
  max_turns_per_run: 'Turn cap',
  max_findings_per_run: 'Findings cap',
  max_pause_resumes: 'Pause limit',
  model_refusal: 'Model refused',
  output_truncated: 'Output truncated',
  error: 'Error',
}

export function stopReasonLabel(reason: string | null): string {
  if (!reason) return '—'
  return STOP_REASONS[reason] ?? reason.replace(/_/g, ' ')
}

export function cadenceLabel(hours: number | null): string {
  if (hours === null) return 'Only when you run it'
  if (hours % 24 === 0) {
    const days = hours / 24
    return days === 1 ? 'Daily' : days === 7 ? 'Weekly' : `Every ${days} days`
  }
  return hours === 1 ? 'Hourly' : `Every ${hours} hours`
}

const compact = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 })

export function formatTokens(n: number): string {
  return n < 1000 ? String(n) : compact.format(n)
}
