import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ApprovalItem } from '../src/api/types'
import { createApiClient, sessionTokenStore } from '../src/api/client'
import { createServices } from '../src/api/services'
import ClarificationAnswerForm from '../src/components/ClarificationAnswerForm.vue'
import { answerBlocker, answerRequestBody } from '../src/lib/answer'

const answer = vi.fn()
vi.mock('../src/api', () => ({
  api: { answer: (...args: unknown[]) => answer(...args) },
}))

const APPROVAL_ID = '6b1d3c1e-0b5a-4b6c-8d7e-9f0a1b2c3d4e'

describe('answerRequestBody', () => {
  it('builds the AnswerRequest body: trimmed answer, named answerer, minutes', () => {
    expect(answerRequestBody({ answer: '  Use the March invoice.  ', answeredBy: ' Sam ', minutesSpent: 2.34 })).toEqual({
      answer: 'Use the March invoice.',
      answered_by: 'Sam',
      minutes_spent: 2.3,
    })
  })

  it('falls back to "owner" and to zero minutes', () => {
    expect(answerRequestBody({ answer: 'Yes', answeredBy: '   ', minutesSpent: Number.NaN })).toEqual({
      answer: 'Yes',
      answered_by: 'owner',
      minutes_spent: 0,
    })
    expect(answerRequestBody({ answer: 'Yes', answeredBy: 'x', minutesSpent: -4 }).minutes_spent).toBe(0)
  })

  it('has exactly the three fields the API accepts', () => {
    const body = answerRequestBody({ answer: 'a', answeredBy: 'b', minutesSpent: 1 })
    expect(Object.keys(body).sort()).toEqual(['answer', 'answered_by', 'minutes_spent'])
  })
})

describe('answerBlocker', () => {
  it('needs an answer within the API limits', () => {
    expect(answerBlocker({ answer: '   ', answeredBy: 'owner' })).toMatch(/Write your answer/)
    expect(answerBlocker({ answer: 'x'.repeat(8001), answeredBy: 'owner' })).toMatch(/8000/)
    expect(answerBlocker({ answer: 'ok', answeredBy: 'n'.repeat(121) })).toMatch(/120/)
    expect(answerBlocker({ answer: 'ok', answeredBy: '' })).toBeNull()
  })
})

describe('answer service', () => {
  it('posts the body to /approvals/{id}/answer', async () => {
    sessionStorage.clear()
    const tokens = sessionTokenStore(sessionStorage)
    tokens.set('t')
    const fetch = vi.fn(async () => new Response(JSON.stringify({ rerun_queued: true })))
    const api = createServices(createApiClient({ fetch: fetch as unknown as typeof globalThis.fetch, tokens }))
    await api.answer(APPROVAL_ID, { answer: 'Yes', answered_by: 'Sam', minutes_spent: 1 })
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe(`/approvals/${APPROVAL_ID}/answer`)
    expect(init.method).toBe('POST')
    expect(JSON.parse(init.body as string)).toEqual({ answer: 'Yes', answered_by: 'Sam', minutes_spent: 1 })
  })
})

describe('ClarificationAnswerForm', () => {
  const item: ApprovalItem = {
    approval_id: APPROVAL_ID,
    task_id: 't',
    workload_id: 'w',
    company: 'Acme',
    node_id: 'clarify',
    status: 'PENDING',
    draft: 'Which invoice should I reference?',
    recipient: null,
    action: null,
    confidence: null,
    needs_human: true,
    reason: null,
    swarm_flagged: false,
    swarm_reason: null,
    created_at: '2026-12-09T10:00:00Z',
    expires_at: null,
    purpose: 'clarification',
  }

  beforeEach(() => {
    answer.mockReset()
    sessionStorage.clear()
  })

  it('does not send until there is an answer, then sends the exact body', async () => {
    answer.mockResolvedValue({ rerun_queued: true, rerun_task_id: 'r' })
    const wrapper = mount(ClarificationAnswerForm, { props: { item, minutes: 3 } })
    const send = wrapper.get('[data-test="send-answer"]')
    expect(send.attributes('disabled')).toBeDefined()
    await wrapper.get('[data-test="answer-form"]').trigger('submit')
    expect(answer).not.toHaveBeenCalled()

    await wrapper.get('[data-test="answer-text"]').setValue('  The March one.  ')
    expect(send.attributes('disabled')).toBeUndefined()
    await wrapper.get('[data-test="answer-form"]').trigger('submit')
    await flushPromises()
    expect(answer).toHaveBeenCalledWith(APPROVAL_ID, {
      answer: 'The March one.',
      answered_by: 'owner',
      minutes_spent: 3,
    })
    expect(wrapper.emitted('answered')?.[0]).toEqual([{ rerun_queued: true, rerun_task_id: 'r' }])
  })

  it('shows the API detail when the answer is refused', async () => {
    answer.mockRejectedValue(new Error('approval is APPROVED'))
    const wrapper = mount(ClarificationAnswerForm, { props: { item, minutes: 0 } })
    await wrapper.get('[data-test="answer-text"]').setValue('Yes')
    await wrapper.get('[data-test="answer-form"]').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('approval is APPROVED')
    expect(wrapper.emitted('answered')).toBeUndefined()
  })
})
