/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Optional origin of the API when it is not the page's own origin. */
  readonly VITE_API_BASE?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}

import 'vue-router'

declare module 'vue-router' {
  interface RouteMeta {
    public?: boolean
    title?: string
  }
}

export {}
