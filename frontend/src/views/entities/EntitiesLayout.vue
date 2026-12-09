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
  <div class="page-header d-print-none">
    <div class="container-xl">
      <h2 class="page-title">Entities</h2>
      <div class="text-secondary mt-1">
        Your legal entities, what they owe and what Chimera has prepared. Chimera prepares; you
        approve, sign, file and verify.
      </div>
      <ul class="nav nav-tabs mt-3 border-bottom-0">
        <li v-for="t in tabs" :key="t.to" class="nav-item">
          <RouterLink
            :to="t.to"
            class="nav-link"
            :class="{ active: isActive(t) }"
            active-class=""
            exact-active-class=""
          >{{ t.label }}</RouterLink>
        </li>
      </ul>
    </div>
  </div>
  <div class="page-body mt-0">
    <div class="container-xl">
      <RouterView />
    </div>
  </div>
</template>
