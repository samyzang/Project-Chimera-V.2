import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { onUnauthorized, tokens } from './api'

const routes: RouteRecordRaw[] = [
  { path: '/', redirect: '/approvals' },
  {
    path: '/signin',
    name: 'signin',
    component: () => import('./views/SignInView.vue'),
    meta: { public: true, title: 'Sign in' },
  },
  {
    path: '/approvals',
    name: 'approvals',
    component: () => import('./views/ApprovalsView.vue'),
    meta: { title: 'Approvals' },
  },
  {
    path: '/opportunities',
    name: 'opportunities',
    component: () => import('./views/OpportunitiesView.vue'),
    meta: { title: 'Opportunities' },
  },
  {
    path: '/workloads',
    name: 'workloads',
    component: () => import('./views/WorkloadsView.vue'),
    meta: { title: 'Workloads' },
  },
  {
    path: '/applications',
    name: 'applications',
    component: () => import('./views/ApplicationsView.vue'),
    meta: { title: 'Applications' },
  },
  {
    path: '/swarm',
    name: 'swarm',
    component: () => import('./views/SwarmView.vue'),
    meta: { title: 'Swarm' },
  },
  {
    path: '/presence',
    name: 'presence',
    component: () => import('./views/PresenceLedgerView.vue'),
    meta: { title: 'Presence and ledger' },
  },
  { path: '/:pathMatch(.*)*', redirect: '/approvals' },
]

export const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes,
})

router.beforeEach((to) => {
  if (!to.meta.public && !tokens.get()) {
    return { name: 'signin', query: to.fullPath !== '/' ? { next: to.fullPath } : {} }
  }
  return true
})

router.afterEach((to) => {
  const title = typeof to.meta.title === 'string' ? to.meta.title : ''
  document.title = title ? `${title} · Chimera` : 'Chimera'
})

// Any 401 (the client has already cleared the token) returns to sign-in.
// The browser location is used, not currentRoute, because a call can fail
// while the first navigation is still resolving.
onUnauthorized(() => {
  const base = import.meta.env.BASE_URL.replace(/\/$/, '')
  const { pathname, search } = window.location
  const path = (pathname.startsWith(base) ? pathname.slice(base.length) : pathname) || '/'
  if (path.startsWith('/signin')) return
  void router.push({ name: 'signin', query: { next: `${path}${search}`, expired: '1' } })
})
