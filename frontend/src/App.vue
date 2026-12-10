<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import { tokens } from './api'
import AppIcon, { type IconName } from './components/AppIcon.vue'
import BrandMark from './components/BrandMark.vue'
import { trapTab } from './lib/focus'
import { flagCount, pendingCount, refreshFlagCount, refreshPendingCount } from './lib/pending'
import { reduceTransparency, theme, toggleTheme, toggleTransparency } from './lib/theme'

const route = useRoute()
const router = useRouter()
// Until the first navigation resolves, nothing is matched; render nothing then.
const ready = computed(() => route.matched.length > 0)
const signedIn = computed(() => ready.value && route.name !== 'signin')

const nav: { to: string; label: string; icon: IconName }[] = [
  { to: '/approvals', label: 'Approvals', icon: 'approvals' },
  { to: '/opportunities', label: 'Opportunities', icon: 'opportunities' },
  { to: '/workloads', label: 'Workloads', icon: 'workloads' },
  { to: '/applications', label: 'Applications', icon: 'applications' },
  { to: '/entities', label: 'Entities', icon: 'entities' },
  { to: '/money', label: 'Money', icon: 'money' },
  { to: '/swarm', label: 'Swarm', icon: 'swarm' },
  { to: '/presence', label: 'Presence & ledger', icon: 'presence' },
]

function countFor(to: string): { value: number; label: string } | null {
  if (to === '/approvals' && pendingCount.value) {
    return { value: pendingCount.value, label: `${pendingCount.value} pending` }
  }
  if (to === '/money' && flagCount.value) {
    return { value: flagCount.value, label: `${flagCount.value} unexpected bank transactions` }
  }
  return null
}

const menuOpen = ref(false)
const themeLabel = computed(() => (theme.value === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'))
const glassLabel = computed(() => (reduceTransparency.value ? 'Turn glass back on' : 'Reduce transparency'))

watch(
  () => route.fullPath,
  () => {
    menuOpen.value = false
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

// Phone nav drawer: focus moves in on open, is trapped, and returns to the menu button.
const menuButton = ref<HTMLButtonElement | null>(null)
const drawer = ref<HTMLElement | null>(null)

async function openMenu(): Promise<void> {
  menuOpen.value = true
  await nextTick()
  drawer.value?.querySelector<HTMLElement>('a.active, a, button')?.focus()
}

function closeMenu(): void {
  menuOpen.value = false
  void nextTick(() => menuButton.value?.focus())
}

function onDrawerKey(event: KeyboardEvent): void {
  if (event.key === 'Escape') closeMenu()
  else if (drawer.value) trapTab(event, drawer.value)
}
</script>

<template>
  <div class="ambient" aria-hidden="true"></div>
  <RouterView v-if="ready && !signedIn" />
  <div v-else-if="signedIn" class="app with-rail">
    <a class="skip-link" href="#main">Skip to main content</a>

    <!-- Wide and medium: a fixed glass rail. -->
    <nav class="rail glass-chrome" aria-label="Main">
      <RouterLink to="/approvals" class="rail-brand" aria-label="Chimera Command Center, go to Approvals">
        <BrandMark :size="32" />
        <span class="brand-text">
          <span class="brand-name">Chimera</span>
          <span class="brand-sub">Command Center</span>
        </span>
      </RouterLink>
      <ul class="nav">
        <li v-for="item in nav" :key="item.to">
          <RouterLink
            :to="item.to"
            class="nav-link"
            active-class="active"
            :data-tip="item.label"
            data-tip-side="right"
          >
            <AppIcon :name="item.icon" />
            <span class="nav-label">{{ item.label }}</span>
            <span v-if="countFor(item.to)" class="count" :aria-label="countFor(item.to)?.label">{{ countFor(item.to)?.value }}</span>
          </RouterLink>
        </li>
      </ul>
      <div class="rail-foot">
        <button type="button" class="nav-link" :data-tip="themeLabel" data-tip-side="right" :aria-label="themeLabel" @click="toggleTheme">
          <AppIcon :name="theme === 'dark' ? 'sun' : 'moon'" />
          <span class="nav-label">{{ theme === 'dark' ? 'Light theme' : 'Dark theme' }}</span>
        </button>
        <button
          type="button"
          class="nav-link"
          :data-tip="glassLabel"
          data-tip-side="right"
          :aria-label="glassLabel"
          :aria-pressed="reduceTransparency"
          @click="toggleTransparency"
        >
          <AppIcon :name="reduceTransparency ? 'solid' : 'glass'" />
          <span class="nav-label">Reduce transparency</span>
        </button>
        <button type="button" class="nav-link" data-tip="Sign out" data-tip-side="right" aria-label="Sign out" @click="signOut">
          <AppIcon name="signout" />
          <span class="nav-label">Sign out</span>
        </button>
      </div>
    </nav>

    <!-- Narrow: a sticky glass top bar and a nav drawer. -->
    <header class="topbar glass-chrome">
      <RouterLink to="/approvals" class="rail-brand" aria-label="Chimera Command Center, go to Approvals">
        <BrandMark :size="28" />
        <span class="brand-name">Chimera</span>
      </RouterLink>
      <RouterLink v-if="pendingCount" to="/approvals" class="btn btn-quiet btn-sm" :aria-label="`${pendingCount} pending approvals`">
        <span class="count">{{ pendingCount }}</span> pending
      </RouterLink>
      <button
        ref="menuButton"
        type="button"
        class="btn btn-quiet btn-icon"
        aria-label="Open navigation"
        :aria-expanded="menuOpen"
        aria-controls="nav-drawer"
        @click="openMenu"
      >
        <AppIcon name="menu" :size="22" />
      </button>
    </header>

    <template v-if="menuOpen">
      <div class="dialog-backdrop" @click="closeMenu"></div>
      <nav
        id="nav-drawer"
        ref="drawer"
        class="drawer glass-chrome"
        aria-label="Main"
        role="dialog"
        aria-modal="true"
        @keydown="onDrawerKey"
      >
        <div class="drawer-head">
          <span class="d-flex align-items-center gap-2">
            <BrandMark :size="28" />
            <span class="brand-name">Chimera</span>
          </span>
          <button type="button" class="btn btn-quiet btn-icon" aria-label="Close navigation" @click="closeMenu">
            <AppIcon name="close" />
          </button>
        </div>
        <ul class="nav">
          <li v-for="item in nav" :key="item.to">
            <RouterLink :to="item.to" class="nav-link" active-class="active">
              <AppIcon :name="item.icon" />
              <span class="nav-label">{{ item.label }}</span>
              <span v-if="countFor(item.to)" class="count" :aria-label="countFor(item.to)?.label">{{ countFor(item.to)?.value }}</span>
            </RouterLink>
          </li>
        </ul>
        <div class="rail-foot">
          <button type="button" class="nav-link" @click="toggleTheme">
            <AppIcon :name="theme === 'dark' ? 'sun' : 'moon'" />
            <span class="nav-label">{{ theme === 'dark' ? 'Light theme' : 'Dark theme' }}</span>
          </button>
          <button type="button" class="nav-link" :aria-pressed="reduceTransparency" @click="toggleTransparency">
            <AppIcon :name="reduceTransparency ? 'solid' : 'glass'" />
            <span class="nav-label">Reduce transparency</span>
          </button>
          <button type="button" class="nav-link" @click="signOut">
            <AppIcon name="signout" />
            <span class="nav-label">Sign out</span>
          </button>
        </div>
      </nav>
    </template>

    <main id="main" class="main" tabindex="-1">
      <div class="page">
        <RouterView />
      </div>
    </main>
  </div>
</template>
