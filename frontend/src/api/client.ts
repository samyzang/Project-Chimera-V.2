// HTTP client for the Chimera API.
//
// The API mounts every route at the root (no /api prefix) and protects all of
// them except /health with `Authorization: Bearer <token>` (api/deps.py,
// require_api_token). The token lives in sessionStorage only, so it is gone
// when the tab closes.

export const TOKEN_KEY = 'chimera.apiToken'

export const SERVER_UNCONFIGURED_MESSAGE =
  'The API server has no CHIMERA_API_TOKEN set, so it refuses every call. ' +
  'Set CHIMERA_API_TOKEN in the server environment (.env) and restart the API.'

export type ApiErrorKind = 'unauthorized' | 'server-unconfigured' | 'network' | 'http'

export class ApiError extends Error {
  readonly status: number
  readonly kind: ApiErrorKind
  readonly body: unknown

  constructor(message: string, status: number, kind: ApiErrorKind, body: unknown = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.kind = kind
    this.body = body
  }
}

export interface TokenStore {
  get(): string | null
  set(token: string): void
  clear(): void
}

export function sessionTokenStore(storage: Storage): TokenStore {
  return {
    get: () => storage.getItem(TOKEN_KEY),
    set: (token) => storage.setItem(TOKEN_KEY, token),
    clear: () => storage.removeItem(TOKEN_KEY),
  }
}

type QueryValue = string | number | boolean | null | undefined
export type Query = Record<string, QueryValue>

export interface RequestOptions {
  body?: unknown
  query?: Query
}

export interface ClientOptions {
  baseUrl?: string
  fetch?: typeof fetch
  tokens: TokenStore
  /** Called after a 401 (or a call with no token) once the token is cleared. */
  onUnauthorized?: () => void
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function validationMessage(items: unknown[]): string {
  return items
    .map((item) => {
      if (!isRecord(item)) return String(item)
      const loc = Array.isArray(item.loc) ? item.loc.filter((p) => p !== 'body').join('.') : ''
      const msg = typeof item.msg === 'string' ? item.msg : JSON.stringify(item)
      return loc ? `${loc}: ${msg}` : msg
    })
    .join('; ')
}

/** Turn any of the API's error bodies into one readable sentence. */
export function errorMessage(body: unknown, status: number): string {
  if (typeof body === 'string' && body.trim()) return body.trim()
  if (!isRecord(body)) return `Request failed (HTTP ${status})`
  const { detail, reasons, error, constraint } = body
  let text: string | null = null
  if (typeof detail === 'string') text = detail
  else if (Array.isArray(detail)) text = validationMessage(detail)
  else if (isRecord(detail)) text = errorMessage(detail, status)
  if (Array.isArray(reasons) && reasons.length) {
    const joined = reasons.map(String).join('; ')
    text = text ? `${text}: ${joined}` : joined
  }
  if (!text && typeof error === 'string') text = error.replace(/_/g, ' ')
  if (!text) text = `Request failed (HTTP ${status})`
  if (typeof constraint === 'string' && !text.includes(constraint)) {
    text = `${text} (rule: ${constraint})`
  }
  return text
}

function buildUrl(baseUrl: string, path: string, query?: Query): string {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== null && value !== undefined && value !== '') params.set(key, String(value))
  }
  const qs = params.toString()
  return `${baseUrl}${path}${qs ? `?${qs}` : ''}`
}

async function readBody(response: Response): Promise<unknown> {
  const text = await response.text()
  if (!text) return null
  try {
    return JSON.parse(text) as unknown
  } catch {
    return text
  }
}

export interface ApiClient {
  request<T>(method: string, path: string, options?: RequestOptions): Promise<T>
  get<T>(path: string, query?: Query): Promise<T>
  post<T>(path: string, body?: unknown): Promise<T>
  patch<T>(path: string, body: unknown): Promise<T>
  put<T>(path: string, body: unknown): Promise<T>
  tokens: TokenStore
}

export function createApiClient(options: ClientOptions): ApiClient {
  const baseUrl = options.baseUrl ?? ''
  const doFetch = options.fetch ?? ((input, init) => globalThis.fetch(input, init))
  const { tokens } = options

  function unauthorized(message: string, body: unknown = null): ApiError {
    tokens.clear()
    options.onUnauthorized?.()
    return new ApiError(message, 401, 'unauthorized', body)
  }

  async function request<T>(method: string, path: string, opts: RequestOptions = {}): Promise<T> {
    const token = tokens.get()
    if (!token) throw unauthorized('Sign in with the API token to continue.')
    const headers: Record<string, string> = {
      Accept: 'application/json',
      Authorization: `Bearer ${token}`,
    }
    let payload: string | undefined
    if (opts.body !== undefined) {
      headers['Content-Type'] = 'application/json'
      payload = JSON.stringify(opts.body)
    }
    let response: Response
    try {
      response = await doFetch(buildUrl(baseUrl, path, opts.query), {
        method,
        headers,
        body: payload,
      })
    } catch (err) {
      const reason = err instanceof Error ? err.message : String(err)
      throw new ApiError(`Could not reach the API: ${reason}`, 0, 'network')
    }
    const body = await readBody(response)
    if (response.status === 401) {
      throw unauthorized('The API rejected the token. Sign in again.', body)
    }
    if (response.status === 503) {
      throw new ApiError(SERVER_UNCONFIGURED_MESSAGE, 503, 'server-unconfigured', body)
    }
    if (!response.ok) {
      throw new ApiError(errorMessage(body, response.status), response.status, 'http', body)
    }
    return body as T
  }

  return {
    request,
    get: (path, query) => request('GET', path, { query }),
    post: (path, body) => request('POST', path, { body }),
    patch: (path, body) => request('PATCH', path, { body }),
    put: (path, body) => request('PUT', path, { body }),
    tokens,
  }
}
