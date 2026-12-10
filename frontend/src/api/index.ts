import { createApiClient, sessionTokenStore } from './client'
import { createServices } from './services'

let unauthorizedHandler: () => void = () => {}

/** The router registers this so a 401 anywhere returns the user to sign-in. */
export function onUnauthorized(handler: () => void): void {
  unauthorizedHandler = handler
}

export const tokens = sessionTokenStore(window.sessionStorage)

export const client = createApiClient({
  baseUrl: import.meta.env.VITE_API_BASE ?? '',
  tokens,
  onUnauthorized: () => unauthorizedHandler(),
})

export const api = createServices(client)

export { ApiError } from './client'
export type * from './types'
