import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createApiClient, sessionTokenStore } from '../src/api/client'
import { createServices } from '../src/api/services'
import { submissionBlocker, SubmissionNotConfirmedError } from '../src/lib/submission'

const APP_ID = '3f2b8c1e-4d5a-4b6c-8d7e-9f0a1b2c3d4e'

const markSubmitted = vi.fn()
vi.mock('../src/api', () => ({
  api: { markSubmitted: (...args: unknown[]) => markSubmitted(...args) },
}))

describe('submissionBlocker', () => {
  it('blocks until the user confirms', () => {
    expect(submissionBlocker({ applicationId: APP_ID, userConfirmed: false })).toMatch(/yourself/)
    expect(submissionBlocker({ applicationId: APP_ID, userConfirmed: true })).toBeNull()
  })

  it('needs a real application id', () => {
    expect(submissionBlocker({ applicationId: 'abc', userConfirmed: true })).toMatch(/UUID/)
  })
})

describe('markSubmitted service', () => {
  function services() {
    sessionStorage.clear()
    const tokens = sessionTokenStore(sessionStorage)
    tokens.set('t')
    const fetch = vi.fn(async () => new Response(JSON.stringify({ application_id: APP_ID, status: 'SUBMITTED' })))
    return { api: createServices(createApiClient({ fetch: fetch as unknown as typeof globalThis.fetch, tokens })), fetch }
  }

  it('never calls the API without confirmation', async () => {
    const { api, fetch } = services()
    await expect(api.markSubmitted({ applicationId: APP_ID, userConfirmed: false })).rejects.toBeInstanceOf(
      SubmissionNotConfirmedError,
    )
    expect(fetch).not.toHaveBeenCalled()
  })

  it('sends confirmed: true only after confirmation', async () => {
    const { api, fetch } = services()
    await api.markSubmitted({ applicationId: APP_ID, userConfirmed: true })
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe(`/applications/${APP_ID}/submitted`)
    expect(init.method).toBe('POST')
    expect(JSON.parse(init.body as string)).toEqual({ confirmed: true })
  })
})

describe('SubmissionConfirmForm', () => {
  beforeEach(() => {
    markSubmitted.mockReset()
    markSubmitted.mockResolvedValue({ application_id: APP_ID, status: 'SUBMITTED' })
  })

  async function mountForm() {
    const { default: Form } = await import('../src/components/SubmissionConfirmForm.vue')
    return mount(Form)
  }

  it('keeps the button disabled until the user ticks the confirmation', async () => {
    const wrapper = await mountForm()
    const button = wrapper.get('[data-test="record"]')
    await wrapper.get('[data-test="application-id"]').setValue(APP_ID)
    expect(button.attributes('disabled')).toBeDefined()
    await wrapper.get('form').trigger('submit')
    expect(markSubmitted).not.toHaveBeenCalled()

    await wrapper.get('[data-test="confirm"]').setValue(true)
    expect(button.attributes('disabled')).toBeUndefined()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(markSubmitted).toHaveBeenCalledWith({ applicationId: APP_ID, userConfirmed: true })
    expect(wrapper.text()).toContain('submitted')
  })

  it('clears the confirmation when the application id changes', async () => {
    const wrapper = await mountForm()
    await wrapper.get('[data-test="application-id"]').setValue(APP_ID)
    await wrapper.get('[data-test="confirm"]').setValue(true)
    await wrapper.get('[data-test="application-id"]').setValue('aaaaaaaa-4d5a-4b6c-8d7e-9f0a1b2c3d4e')
    expect((wrapper.get('[data-test="confirm"]').element as HTMLInputElement).checked).toBe(false)
    expect(wrapper.get('[data-test="record"]').attributes('disabled')).toBeDefined()
  })
})
