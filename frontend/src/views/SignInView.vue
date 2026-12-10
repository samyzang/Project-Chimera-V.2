<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, ApiError, tokens } from '../api'
import AppIcon from '../components/AppIcon.vue'
import BrandMark from '../components/BrandMark.vue'

const route = useRoute()
const router = useRouter()
const token = ref('')
const busy = ref(false)
const error = ref<string | null>(null)
const unconfigured = ref(false)
const expired = computed(() => route.query.expired === '1')

async function signIn(): Promise<void> {
  const value = token.value.trim()
  if (!value) return
  busy.value = true
  error.value = null
  unconfigured.value = false
  tokens.set(value)
  try {
    // Any protected, read-only call checks the token.
    await api.getPresence()
    const next = typeof route.query.next === 'string' && route.query.next.startsWith('/')
      ? route.query.next
      : '/approvals'
    await router.replace(next)
  } catch (err) {
    tokens.clear()
    if (err instanceof ApiError && err.kind === 'server-unconfigured') {
      unconfigured.value = true
    } else if (err instanceof ApiError && err.kind === 'unauthorized') {
      error.value = 'That token was rejected. Check CHIMERA_API_TOKEN on the server.'
    } else {
      error.value = err instanceof Error ? err.message : String(err)
    }
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="auth">
    <form class="auth-card glass-chrome" autocomplete="off" @submit.prevent="signIn">
      <div class="d-flex align-items-center gap-3 mb-4">
        <BrandMark :size="44" />
        <div>
          <h1 class="h3">Chimera Command Center</h1>
          <p class="text-secondary small mb-0">Review and approve before anything is sent.</p>
        </div>
      </div>

      <div v-if="expired && !error && !unconfigured" class="notice tone-info" role="status">
        <AppIcon name="info" class="notice-icon" />
        <div class="notice-content">Your session ended or the token was rejected. Sign in again.</div>
      </div>
      <div v-if="unconfigured" class="notice tone-warning" role="alert">
        <AppIcon name="alert" class="notice-icon" />
        <div class="notice-content">
          <span class="notice-title">The server has no API token set</span>
          The API refuses every call until <code>CHIMERA_API_TOKEN</code> is set in its
          environment. Add it to <code>.env</code>, restart the API, then sign in with that value.
        </div>
      </div>
      <div v-if="error" class="notice tone-danger" role="alert">
        <AppIcon name="alert" class="notice-icon" />
        <div class="notice-content">{{ error }}</div>
      </div>

      <div class="mb-4">
        <label class="field-label" for="token">API token</label>
        <input
          id="token"
          v-model="token"
          type="password"
          class="input"
          placeholder="The value of CHIMERA_API_TOKEN"
          autocomplete="current-password"
          aria-describedby="token-hint"
          required
          autofocus
        />
        <p id="token-hint" class="field-hint">
          Kept in this browser tab only (session storage) and sent as a bearer token on every call.
        </p>
      </div>
      <button type="submit" class="btn btn-primary w-100" :disabled="busy || !token.trim()" :aria-busy="busy">
        <span v-if="busy" class="spinner" aria-hidden="true"></span>
        Sign in
      </button>
    </form>
  </main>
</template>
