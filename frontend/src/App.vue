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

// Each route's icon shares its name with the path.
const nav: { to: `/${IconName}`; label: string }[] = [
  { to: '/approvals', label: 'Approvals' },
  { to: '/opportunities', label: 'Opportunities' },
  { to: '/workloads', label: 'Workloads' },
  { to: '/applications', label: 'Applications' },
  { to: '/entities', label: 'Entities' },
  { to: '/money', label: 'Money' },
  { to: '/swarm', label: 'Swarm' },
  { to: '/presence', label: 'Presence & ledger' },
  { to: '/advisor', label: 'Advisor' },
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
const themeLabel = computed(() => (theme.value === 'dark' ? 'Light theme' : 'Dark theme'))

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
  drawer.value?.querySelector<HTMLElement>('a.active, .nav-link')?.focus()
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

    <!-- Narrow: a sticky glass top bar; its menu button opens the rail as a drawer. -->
    <header class="topbar glass-chrome">
      <RouterLink to="/approvals" class="rail-brand">
        <BrandMark :size="28" />
        <span class="brand-name">Chimera</span>
      </RouterLink>
      <RouterLink v-if="pendingCount" to="/approvals" class="btn btn-quiet btn-sm">
        <span class="count">{{ pendingCount }}</span> pending
      </RouterLink>
      <button
        ref="menuButton"
        type="button"
        class="btn btn-quiet btn-icon"
        aria-label="Open navigation"
        :aria-expanded="menuOpen"
        aria-controls="nav-rail"
        @click="openMenu"
      >
        <AppIcon name="menu" :size="22" />
      </button>
    </header>
    <div v-if="menuOpen" class="dialog-backdrop rail-scrim" @click="closeMenu"></div>

    <!-- Wide: a fixed glass rail. Medium: icons with tooltips. Narrow: the drawer. -->
    <nav
      id="nav-rail"
      ref="drawer"
      class="rail glass-chrome"
      :class="{ open: menuOpen }"
      aria-label="Main"
      :role="menuOpen ? 'dialog' : undefined"
      :aria-modal="menuOpen ? 'true' : undefined"
      @keydown="menuOpen && onDrawerKey($event)"
    >
      <div class="rail-head">
        <RouterLink to="/approvals" class="rail-brand">
          <BrandMark :size="32" />
          <span class="brand-text">
            <span class="brand-name">Chimera</span>
            <span class="brand-sub">Command Center</span>
          </span>
        </RouterLink>
        <button type="button" class="btn btn-quiet btn-icon rail-close" aria-label="Close navigation" @click="closeMenu">
          <AppIcon name="close" />
        </button>
      </div>
      <ul class="nav">
        <li v-for="item in nav" :key="item.to">
          <RouterLink :to="item.to" class="nav-link" active-class="active" :data-tip="item.label">
            <AppIcon :name="item.to.slice(1) as IconName" />
            <span class="nav-label">{{ item.label }}</span>
            <template v-if="countFor(item.to)">
              <span class="count" aria-hidden="true">{{ countFor(item.to)?.value }}</span>
              <span class="visually-hidden">, {{ countFor(item.to)?.label }}</span>
            </template>
          </RouterLink>
        </li>
      </ul>
      <div class="rail-foot">
        <button type="button" class="nav-link" :data-tip="themeLabel" @click="toggleTheme">
          <AppIcon :name="theme === 'dark' ? 'sun' : 'moon'" />
          <span class="nav-label">{{ themeLabel }}</span>
        </button>
        <button
          type="button"
          class="nav-link"
          data-tip="Reduce transparency"
          :aria-pressed="reduceTransparency"
          @click="toggleTransparency"
        >
          <AppIcon :name="reduceTransparency ? 'solid' : 'glass'" />
          <span class="nav-label">Reduce transparency</span>
        </button>
        <button type="button" class="nav-link" data-tip="Sign out" @click="signOut">
          <AppIcon name="signout" />
          <span class="nav-label">Sign out</span>
        </button>
      </div>
    </nav>

    <main id="main" class="main" tabindex="-1">
      <div class="page">
        <RouterView />
      </div>
    </main>
  </div>
</template>
