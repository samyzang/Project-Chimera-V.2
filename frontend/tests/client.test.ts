import { describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  SERVER_UNCONFIGURED_MESSAGE,
  TOKEN_KEY,
  createApiClient,
  errorMessage,
  sessionTokenStore,
} from '../src/api/client'

function jsonResponse(status: number, body: unknown): Response {
  return new Response(body === null ? '' : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function setup(response: Response | (() => Promise<Response>)) {
  sessionStorage.clear()
  const tokens = sessionTokenStore(sessionStorage)
  const fetch = vi.fn(typeof response === 'function' ? response : async () => response)
  const onUnauthorized = vi.fn()
  const client = createApiClient({ fetch: fetch as unknown as typeof globalThis.fetch, tokens, onUnauthorized })
  return { client, fetch, tokens, onUnauthorized }
}

describe('API client auth', () => {
  it('keeps the token in sessionStorage, not localStorage', () => {
    const { tokens } = setup(jsonResponse(200, {}))
    tokens.set('abc')
    expect(sessionStorage.getItem(TOKEN_KEY)).toBe('abc')
    expect(localStorage.getItem(TOKEN_KEY)).toBeNull()
  })

  it('sends the bearer token on every call, at the root path', async () => {
    const { client, fetch, tokens } = setup(jsonResponse(200, { items: [] }))
    tokens.set('devtoken')
    await client.get('/approvals', { status: 'PENDING', workload_id: undefined })
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe('/approvals?status=PENDING')
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer devtoken')
  })

  it('does not call the API without a token and asks for sign-in', async () => {
    const { client, fetch, onUnauthorized } = setup(jsonResponse(200, {}))
    await expect(client.get('/presence')).rejects.toMatchObject({ kind: 'unauthorized' })
    expect(fetch).not.toHaveBeenCalled()
    expect(onUnauthorized).toHaveBeenCalledOnce()
  })

  it('clears the token and returns to sign-in on 401', async () => {
    const { client, tokens, onUnauthorized } = setup(
      jsonResponse(401, { detail: 'missing or wrong API token' }),
    )
    tokens.set('stale')
    const err = await client.get('/presence').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).status).toBe(401)
    expect(tokens.get()).toBeNull()
    expect(onUnauthorized).toHaveBeenCalledOnce()
  })

  it('explains a 503 as a server without CHIMERA_API_TOKEN, keeping the token', async () => {
    const { client, tokens, onUnauthorized } = setup(
      jsonResponse(503, { detail: 'CHIMERA_API_TOKEN is not set; ...' }),
    )
    tokens.set('devtoken')
    const err = (await client.get('/presence').catch((e: unknown) => e)) as ApiError
    expect(err.kind).toBe('server-unconfigured')
    expect(err.message).toBe(SERVER_UNCONFIGURED_MESSAGE)
    expect(err.message).toContain('CHIMERA_API_TOKEN')
    expect(onUnauthorized).not.toHaveBeenCalled()
    expect(tokens.get()).toBe('devtoken')
  })

  it('surfaces the API detail message on other errors', async () => {
    const { client, tokens } = setup(jsonResponse(409, { error: 'conflict', detail: 'approval is APPROVED' }))
    tokens.set('t')
    await expect(client.post('/approvals/x/decision', { action: 'approve' })).rejects.toThrow(
      'approval is APPROVED',
    )
  })

  it('reports network failures plainly', async () => {
    const { client, tokens } = setup(async () => {
      throw new TypeError('Failed to fetch')
    })
    tokens.set('t')
    await expect(client.get('/presence')).rejects.toMatchObject({ kind: 'network', status: 0 })
  })
})

describe('errorMessage', () => {
  it('reads FastAPI validation errors', () => {
    const body = { detail: [{ loc: ['body', 'edited_output'], msg: 'Field required' }] }
    expect(errorMessage(body, 422)).toBe('edited_output: Field required')
  })

  it('reads nested detail objects and constraint names', () => {
    const body = {
      detail: { error: 'policy_constraint', constraint: 'cui_never_on_commercial_llm', detail: 'the policy violates an engagement rule' },
    }
    expect(errorMessage(body, 422)).toBe(
      'the policy violates an engagement rule (rule: cui_never_on_commercial_llm)',
    )
  })

  it('reads compliance reasons', () => {
    expect(errorMessage({ error: 'compliance_violation', reasons: ['NAICS not covered'] }, 422)).toBe(
      'NAICS not covered',
    )
  })
})
