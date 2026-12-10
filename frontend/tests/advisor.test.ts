import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { ApiError, createApiClient, sessionTokenStore } from '../src/api/client'
import { createServices } from '../src/api/services'
import type { AdvisorBudget, AdvisorFinding, AdvisorProposal } from '../src/api/types'
import AdvisorFindingDetail from '../src/components/AdvisorFindingDetail.vue'
import {
  acceptBlocker,
  advisorErrorMessage,
  allowedDecisions,
  budgetView,
  cadenceLabel,
  citationLabel,
  citationRoute,
  formatUsdEstimate,
  isAdvisorOff,
  parseCitations,
  safeHttpUrl,
  snoozeProblem,
  snoozeUntil,
} from '../src/lib/advisor'

const api = {
  listAdvisorProposals: vi.fn(),
  getAdvisorProposal: vi.fn(),
  decideProposal: vi.fn(),
  getProposalBrief: vi.fn(),
  getAdvisorBudget: vi.fn(),
}
vi.mock('../src/api', () => ({ api: new Proxy({}, { get: (_, key: string) => api[key as keyof typeof api] }) }))

const PROPOSAL_ID = '0b9f6c8e-4c1d-4b8f-9a77-3e2d1c0b9a87'
const FINDING_ID = '5a4b3c2d-1e0f-4a9b-8c7d-6e5f4a3b2c1d'

function budget(over: Partial<AdvisorBudget> = {}): AdvisorBudget {
  return {
    enabled: true,
    day: '2026-12-10',
    runs_today: 2,
    max_runs_per_day: 5,
    runs_remaining: 3,
    spend_today_usd: '1.2500',
    daily_spend_ceiling_usd: '5.00',
    spend_remaining_usd: '3.7500',
    max_tool_calls_per_run: 40,
    max_tokens_per_run: 400000,
    running: 1,
    queued: 0,
    ...over,
  }
}

function finding(over: Partial<AdvisorFinding> = {}): AdvisorFinding {
  return {
    id: FINDING_ID,
    kind: 'SECURITY',
    title: 'pypdf CVE allows a crafted PDF to loop forever',
    summary: 'A crafted file makes the parser spin. <img src=x onerror="alert(1)">',
    sources: ['https://github.com/py-pdf/pypdf/security/advisories/GHSA-x', 'javascript:alert(1)', 'data:text/html,hi'],
    confidence: 0.82,
    affected: ['pyproject.toml'],
    proposed_change: 'Bump pypdf to the fixed release.',
    effort: 'SMALL',
    risk: 'LOW',
    verification_steps: ['Run make check'],
    touches_invariant: false,
    invariant_refs: [],
    provenance: { repository: 'javascript:alert(1)', package: 'pypdf', license: 'BSD-3-Clause', maintainers: ['py-pdf'] },
    redactions: 0,
    topic_id: null,
    first_run_id: null,
    last_run_id: null,
    seen_count: 1,
    last_seen_at: '2026-12-09T10:00:00Z',
    created_at: '2026-12-09T10:00:00Z',
    proposal_id: PROPOSAL_ID,
    proposal_status: 'NEW',
    ...over,
  }
}

function proposal(over: Partial<AdvisorProposal> = {}): AdvisorProposal {
  return {
    id: PROPOSAL_ID,
    finding_id: FINDING_ID,
    status: 'NEW',
    origin: 'USER',
    promoted_by: 'Sam',
    touches_invariant: true,
    invariant_refs: ['govcon_gate_fails_closed'],
    needs_tool_review: false,
    provenance: null,
    decided_by: null,
    decided_at: null,
    decision_note: null,
    snoozed_until: null,
    has_brief: false,
    created_at: '2026-12-09T11:00:00Z',
    finding: finding({ touches_invariant: true, invariant_refs: ['govcon_gate_fails_closed'] }),
    ...over,
  }
}

describe('acceptBlocker', () => {
  it('blocks Accept on an invariant-touching proposal until it is acknowledged', () => {
    const p = proposal({ touches_invariant: true })
    expect(acceptBlocker(p, false)).toMatch(/acknowledgement/)
    expect(acceptBlocker(p, true)).toBeNull()
  })

  it('needs no acknowledgement when no invariant is touched', () => {
    expect(acceptBlocker(proposal({ touches_invariant: false }), false)).toBeNull()
  })

  it('refuses states that cannot become ACCEPTED, whatever the acknowledgement', () => {
    for (const status of ['ACCEPTED', 'DONE', 'REJECTED'] as const) {
      expect(acceptBlocker(proposal({ status }), true), status).toMatch(/cannot be accepted/)
    }
    expect(acceptBlocker(proposal({ status: 'SNOOZED', touches_invariant: false }), false)).toBeNull()
  })
})

describe('allowedDecisions', () => {
  it('mirrors the server transitions', () => {
    expect(allowedDecisions('NEW')).toEqual(['ACCEPTED', 'REJECTED', 'SNOOZED'])
    expect(allowedDecisions('SNOOZED')).toEqual(['ACCEPTED', 'REJECTED', 'SNOOZED'])
    expect(allowedDecisions('ACCEPTED')).toEqual(['DONE', 'REJECTED'])
    expect(allowedDecisions('DONE')).toEqual([])
    expect(allowedDecisions('REJECTED')).toEqual([])
  })
})

describe('budgetView', () => {
  it('describes runs and spend as text, keeping money as decimal strings', () => {
    const v = budgetView(budget())
    expect(v.runsText).toBe('2 of 5 runs')
    expect(v.runsLeftText).toBe('3 runs left today')
    expect(v.spendText).toBe('$1.25 of $5.00')
    expect(v.spendLeftText).toBe('$3.75 left today')
    expect(v.spendRatio).toBeCloseTo(0.25)
    expect(v.spendTone).toBe('tone-success')
    expect(v.capReached).toBe(false)
    expect(v.activityText).toBe('1 running')
  })

  it('warns near the ceiling and marks the cap reached at it', () => {
    expect(budgetView(budget({ spend_today_usd: '4.10', spend_remaining_usd: '0.90' })).spendTone).toBe('tone-warning')
    const full = budgetView(budget({ spend_today_usd: '5.0001', spend_remaining_usd: '0' }))
    expect(full.spendRatio).toBe(1)
    expect(full.spendTone).toBe('tone-danger')
    expect(full.capReached).toBe(true)
  })

  it('counts queued runs against the remaining runs, as the server does', () => {
    expect(budgetView(budget({ runs_remaining: 1, queued: 1 })).capReached).toBe(true)
    expect(budgetView(budget({ runs_remaining: 1, queued: 0 })).runsLeftText).toBe('1 run left today')
    expect(budgetView(budget({ running: 0, queued: 2 })).activityText).toBe('2 queued')
    expect(budgetView(budget({ running: 0, queued: 0 })).activityText).toBe('No runs in progress')
  })

  it('handles a zero ceiling without dividing by zero', () => {
    expect(budgetView(budget({ daily_spend_ceiling_usd: '0', spend_today_usd: '0' })).spendRatio).toBe(0)
  })
})

describe('formatUsdEstimate', () => {
  it('shows cents, and says when a non-zero cost rounds below a cent', () => {
    expect(formatUsdEstimate('0.4200')).toBe('$0.42')
    expect(formatUsdEstimate('0.0031')).toBe('under $0.01')
    expect(formatUsdEstimate('0')).toBe('$0.00')
    expect(formatUsdEstimate('0.0000')).toBe('$0.00')
    expect(formatUsdEstimate(null)).toBe('—')
  })
})

describe('safeHttpUrl', () => {
  it('links only absolute http(s) URLs', () => {
    expect(safeHttpUrl('https://example.com/a?b=1')).toBe('https://example.com/a?b=1')
    expect(safeHttpUrl(' http://example.com ')).toBe('http://example.com/')
    for (const bad of ['javascript:alert(1)', 'JAVASCRIPT:alert(1)', 'data:text/html,x', '//evil.com', '/advisor', 'ftp://x.org', 'https://', 'vbscript:x', 42, null]) {
      expect(safeHttpUrl(bad), String(bad)).toBeNull()
    }
  })
})

describe('citations', () => {
  it('keeps only well-formed citations from model output', () => {
    const raw = [
      { kind: 'finding', ref: FINDING_ID },
      { kind: 'proposal', ref: PROPOSAL_ID },
      { kind: 'doc', ref: 'docs/GUIDE.md' },
      { kind: 'script', ref: 'x' },
      { kind: 'finding' },
      'nonsense',
    ]
    expect(parseCitations(raw)).toEqual([
      { kind: 'finding', ref: FINDING_ID },
      { kind: 'proposal', ref: PROPOSAL_ID },
      { kind: 'doc', ref: 'docs/GUIDE.md' },
    ])
    expect(parseCitations('x')).toEqual([])
  })

  it('links findings and proposals by id, and never builds a route from other text', () => {
    expect(citationRoute({ kind: 'finding', ref: FINDING_ID })).toEqual({ path: '/advisor/findings', query: { finding: FINDING_ID } })
    expect(citationRoute({ kind: 'proposal', ref: PROPOSAL_ID })).toEqual({ path: '/advisor', query: { proposal: PROPOSAL_ID } })
    expect(citationRoute({ kind: 'proposal', ref: '../../approvals' })).toBeNull()
    expect(citationRoute({ kind: 'doc', ref: 'docs/GUIDE.md' })).toBeNull()
  })

  it('labels chips with the kind and a short id', () => {
    expect(citationLabel({ kind: 'finding', ref: FINDING_ID })).toBe('Finding 5a4b3c2d')
    expect(citationLabel({ kind: 'proposal', ref: PROPOSAL_ID })).toBe('Proposal 0b9f6c8e')
    expect(citationLabel({ kind: 'doc', ref: 'CLAUDE.md' })).toBe('Doc CLAUDE.md')
  })
})

describe('advisor errors', () => {
  it('recognises the advisor-off 503 apart from a server without an API token', () => {
    const off = new ApiError('x', 503, 'server-unconfigured', { detail: 'the advisor is off; set CHIMERA_ADVISOR_ENABLED=true' })
    const noToken = new ApiError('x', 503, 'server-unconfigured', { detail: 'CHIMERA_API_TOKEN is not set' })
    expect(isAdvisorOff(off)).toBe(true)
    expect(isAdvisorOff(noToken)).toBe(false)
    expect(advisorErrorMessage(off)).toMatch(/CHIMERA_ADVISOR_ENABLED=true.*\.env.*start\.sh update/)
  })

  it('explains the daily cap on a 409', () => {
    const cap = new ApiError("today's research run cap is reached", 409, 'http', { detail: "today's research run cap is reached" })
    expect(advisorErrorMessage(cap)).toMatch(/budget is used up.*midnight UTC/)
  })
})

describe('snooze', () => {
  it('needs a future date and sends it as an ISO time', () => {
    const now = new Date('2026-12-10T12:00:00')
    expect(snoozeProblem('', now)).toMatch(/Pick the date/)
    expect(snoozeProblem('2026-12-09', now)).toMatch(/future/)
    expect(snoozeProblem('2026-12-17', now)).toBeNull()
    expect(snoozeUntil('2026-12-17')).toBe(new Date('2026-12-17T09:00:00').toISOString())
  })
})

describe('cadenceLabel', () => {
  it('names common cadences', () => {
    expect(cadenceLabel(null)).toBe('Only when you run it')
    expect(cadenceLabel(24)).toBe('Daily')
    expect(cadenceLabel(168)).toBe('Weekly')
    expect(cadenceLabel(72)).toBe('Every 3 days')
    expect(cadenceLabel(6)).toBe('Every 6 hours')
  })
})

describe('advisor services', () => {
  function setup(response: Response) {
    sessionStorage.clear()
    const tokens = sessionTokenStore(sessionStorage)
    tokens.set('t')
    const fetch = vi.fn(async () => response)
    return { fetch, api: createServices(createApiClient({ fetch: fetch as unknown as typeof globalThis.fetch, tokens })) }
  }

  it('posts a decision with the acknowledgement flag', async () => {
    const { fetch, api: services } = setup(new Response(JSON.stringify(proposal({ status: 'ACCEPTED' }))))
    await services.decideProposal(PROPOSAL_ID, { decision: 'ACCEPTED', decided_by: 'Sam', acknowledge_invariants: true })
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe(`/advisor/proposals/${PROPOSAL_ID}/decision`)
    expect(JSON.parse(init.body as string)).toEqual({ decision: 'ACCEPTED', decided_by: 'Sam', acknowledge_invariants: true })
  })

  it('returns the brief as text even when it parses as JSON', async () => {
    const { api: services } = setup(new Response('["not", "json to render"]', { headers: { 'Content-Type': 'text/markdown' } }))
    expect(await services.getProposalBrief(PROPOSAL_ID)).toBe('[\n  "not",\n  "json to render"\n]')
  })

  it('surfaces the advisor-off 503 from Run now', async () => {
    const { api: services } = setup(new Response(JSON.stringify({ detail: 'the advisor is off; set CHIMERA_ADVISOR_ENABLED=true' }), { status: 503 }))
    const err = await services.startAdvisorRun(FINDING_ID, 'Sam').catch((e: unknown) => e)
    expect(isAdvisorOff(err)).toBe(true)
  })
})

describe('AdvisorFindingDetail', () => {
  it('renders untrusted text as text and links only http(s) sources, without referrer', () => {
    const wrapper = mount(AdvisorFindingDetail, { props: { finding: finding() } })
    const links = wrapper.findAll('a')
    expect(links.map((a) => a.attributes('href'))).toEqual(['https://github.com/py-pdf/pypdf/security/advisories/GHSA-x'])
    expect(links[0]!.attributes('rel')).toBe('noopener noreferrer')
    expect(wrapper.html()).not.toContain('href="javascript')
    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.text()).toContain('<img src=x onerror="alert(1)">')
    expect(wrapper.text()).toContain('javascript:alert(1)')
  })
})

describe('AdvisorProposalsView', () => {
  beforeEach(() => {
    sessionStorage.clear()
    for (const fn of Object.values(api)) fn.mockReset()
    api.getAdvisorBudget.mockResolvedValue(budget())
  })
  afterEach(() => {
    document.body.innerHTML = ''
  })

  async function mountView(p: AdvisorProposal) {
    api.listAdvisorProposals.mockResolvedValue([p])
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/advisor', component: { template: '<div />' } }, { path: '/advisor/findings', component: { template: '<div />' } }] })
    await router.push('/advisor')
    const { default: View } = await import('../src/views/advisor/AdvisorProposalsView.vue')
    const wrapper = mount(View, { global: { plugins: [router] }, attachTo: document.body })
    await flushPromises()
    return wrapper
  }

  it('keeps Accept disabled until the invariant acknowledgement is ticked, then sends it', async () => {
    const wrapper = await mountView(proposal())
    expect(wrapper.text()).toContain('never applies a proposal itself')
    expect(wrapper.find('[data-test="invariant-band"]').text()).toContain('govcon_gate_fails_closed')
    const accept = wrapper.find('[data-test="accept-proposal"]')
    expect(accept.attributes('disabled')).toBeDefined()

    await wrapper.find('[data-test="ack-invariants"] input').setValue(true)
    expect(accept.attributes('disabled')).toBeUndefined()

    await accept.trigger('click')
    await flushPromises()
    const name = document.querySelector<HTMLInputElement>('[data-test="decider-name"]')!
    name.value = 'Sam'
    name.dispatchEvent(new Event('input'))
    await flushPromises()
    api.decideProposal.mockResolvedValue(proposal({ status: 'ACCEPTED', has_brief: true, decided_by: 'Sam' }))
    api.getProposalBrief.mockResolvedValue('# Brief\n<script>alert(1)</script>')
    document.querySelector<HTMLButtonElement>('[data-test="confirm-decision"]')!.click()
    await flushPromises()

    expect(api.decideProposal).toHaveBeenCalledWith(PROPOSAL_ID, expect.objectContaining({
      decision: 'ACCEPTED',
      decided_by: 'Sam',
      acknowledge_invariants: true,
    }))
    const brief = wrapper.find('[data-test="proposal-brief"] pre')
    expect(brief.text()).toContain('<script>alert(1)</script>')
    expect(brief.find('script').exists()).toBe(false)
    wrapper.unmount()
  })

  it('needs no acknowledgement for a proposal that touches no invariant', async () => {
    const wrapper = await mountView(proposal({ touches_invariant: false, invariant_refs: [], finding: finding() }))
    expect(wrapper.find('[data-test="invariant-band"]').exists()).toBe(false)
    expect(wrapper.find('[data-test="accept-proposal"]').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })
})
