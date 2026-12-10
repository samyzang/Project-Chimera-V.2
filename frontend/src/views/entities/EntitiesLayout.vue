<script setup lang="ts">
import { RouterLink, RouterView, useRoute } from 'vue-router'

const route = useRoute()

const tabs = [
  { to: '/entities', label: 'Register', exact: true },
  { to: '/entities/actions', label: 'Action queue', exact: false },
  { to: '/entities/plan', label: 'Plan for an opportunity', exact: false },
  { to: '/entities/calendar', label: 'Compliance calendar', exact: false },
  { to: '/entities/agreements', label: 'Intercompany agreements', exact: false },
]

// A prefix match, so /entities/plan/<id> still marks the plan tab; Register matches exactly.
function isActive(t: { to: string; exact: boolean }): boolean {
  return t.exact ? route.path === t.to : route.path === t.to || route.path.startsWith(`${t.to}/`)
}
</script>

<template>
  <header class="page-head mb-3">
    <div class="page-head-text">
      <h1 class="page-title">Entities</h1>
      <p class="page-lede">
        Your legal entities, what they owe and what Chimera has prepared. Chimera prepares; you
        approve, sign, file and verify.
      </p>
    </div>
  </header>
  <nav aria-label="Entities sections">
    <ul class="tabs glass-panel">
      <li v-for="t in tabs" :key="t.to">
        <RouterLink
          :to="t.to"
          class="tab"
          :class="{ active: isActive(t) }"
          :aria-current="isActive(t) ? 'page' : undefined"
          active-class=""
          exact-active-class=""
        >{{ t.label }}</RouterLink>
      </li>
    </ul>
  </nav>
  <RouterView />
</template>
