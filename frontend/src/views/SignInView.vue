<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, ApiError, tokens } from '../api'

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
  <div class="page page-center">
    <div class="container container-tight py-4">
      <div class="text-center mb-4">
        <h1 class="h2 mb-1">Chimera Command Center</h1>
        <div class="text-secondary">Review and approve before anything is sent.</div>
      </div>
      <form class="card card-md" autocomplete="off" @submit.prevent="signIn">
        <div class="card-body">
          <h2 class="h3 mb-3">Sign in with the API token</h2>
          <div v-if="expired && !error && !unconfigured" class="alert alert-info">
            Your session ended or the token was rejected. Sign in again.
          </div>
          <div v-if="unconfigured" class="alert alert-warning" role="alert">
            <div class="alert-title">The server has no API token set</div>
            The API refuses every call until <code>CHIMERA_API_TOKEN</code> is set in its
            environment. Add it to <code>.env</code>, restart the API, then sign in with that value.
          </div>
          <div v-if="error" class="alert alert-danger" role="alert">{{ error }}</div>
          <div class="mb-3">
            <label class="form-label" for="token">API token</label>
            <input
              id="token"
              v-model="token"
              type="password"
              class="form-control"
              placeholder="The value of CHIMERA_API_TOKEN"
              autocomplete="current-password"
              required
              autofocus
            />
            <div class="form-text">
              Kept in this browser tab only (session storage) and sent as a bearer token on every call.
            </div>
          </div>
          <button type="submit" class="btn btn-primary w-100" :disabled="busy || !token.trim()">
            <span v-if="busy" class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>
            Sign in
          </button>
        </div>
      </form>
    </div>
  </div>
</template>
