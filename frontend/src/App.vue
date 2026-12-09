<script setup lang="ts">
import { computed, watch } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import { tokens } from './api'
import { flagCount, pendingCount, refreshFlagCount, refreshPendingCount } from './lib/pending'
import { theme, toggleTheme } from './lib/theme'

const route = useRoute()
const router = useRouter()
// Until the first navigation resolves, nothing is matched; render nothing then.
const ready = computed(() => route.matched.length > 0)
const signedIn = computed(() => ready.value && route.name !== 'signin')

const nav = [
  { to: '/approvals', label: 'Approvals' },
  { to: '/opportunities', label: 'Opportunities' },
  { to: '/workloads', label: 'Workloads' },
  { to: '/applications', label: 'Applications' },
  { to: '/entities', label: 'Entities' },
  { to: '/money', label: 'Money' },
  { to: '/swarm', label: 'Swarm' },
  { to: '/presence', label: 'Presence & ledger' },
]

watch(
  () => route.fullPath,
  () => {
    if (signedIn.value && tokens.get()) {
      void refreshPendingCount()
      void refreshFlagCount()
    }
  },
  { immediate: true },
)

function signOut(): void {
  tokens.clear()
  pendingCount.value = null
  flagCount.value = null
  void router.push({ name: 'signin' })
}
</script>

<template>
  <RouterView v-if="ready && !signedIn" />
  <div v-else-if="signedIn" class="page">
    <header class="navbar navbar-expand-md d-print-none">
      <div class="container-xl">
        <RouterLink to="/approvals" class="navbar-brand pe-3 fw-bold text-reset text-decoration-none">
          Chimera <span class="text-secondary fw-normal">Command Center</span>
        </RouterLink>
        <ul class="navbar-nav flex-row flex-wrap me-auto">
          <li v-for="item in nav" :key="item.to" class="nav-item">
            <RouterLink :to="item.to" class="nav-link" active-class="active fw-semibold">
              <span class="nav-link-title">{{ item.label }}</span>
              <span
                v-if="item.to === '/approvals' && pendingCount"
                class="badge bg-red text-red-fg ms-2"
                :title="`${pendingCount} pending`"
              >{{ pendingCount }}</span>
              <span
                v-if="item.to === '/money' && flagCount"
                class="badge bg-red text-red-fg ms-2"
                :title="`${flagCount} unexpected bank transactions`"
              >{{ flagCount }}</span>
            </RouterLink>
          </li>
        </ul>
        <div class="d-flex align-items-center gap-2">
          <button type="button" class="btn btn-sm btn-ghost-secondary" @click="toggleTheme">
            {{ theme === 'dark' ? 'Light' : 'Dark' }} theme
          </button>
          <button type="button" class="btn btn-sm btn-outline-secondary" @click="signOut">Sign out</button>
        </div>
      </div>
    </header>
    <div class="page-wrapper">
      <RouterView />
    </div>
  </div>
</template>
