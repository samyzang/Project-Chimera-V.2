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
    path: '/entities',
    component: () => import('./views/entities/EntitiesLayout.vue'),
    children: [
      {
        path: '',
        name: 'entities',
        component: () => import('./views/entities/EntitiesRegisterView.vue'),
        meta: { title: 'Entity register' },
      },
      {
        path: 'actions',
        name: 'entity-actions',
        component: () => import('./views/entities/EntityActionsView.vue'),
        meta: { title: 'Entity actions' },
      },
      {
        path: 'plan/:opportunityId?',
        name: 'entity-plan',
        component: () => import('./views/entities/EntityPlanView.vue'),
        meta: { title: 'Entity plan' },
      },
      {
        path: 'calendar',
        name: 'entity-calendar',
        component: () => import('./views/entities/EntitiesCalendarView.vue'),
        meta: { title: 'Compliance calendar' },
      },
      {
        path: 'agreements',
        name: 'entity-agreements',
        component: () => import('./views/entities/EntitiesAgreementsView.vue'),
        meta: { title: 'Intercompany agreements' },
      },
    ],
  },
  {
    path: '/money',
    component: () => import('./views/money/MoneyLayout.vue'),
    children: [
      {
        path: '',
        name: 'money',
        component: () => import('./views/money/AccountsView.vue'),
        meta: { title: 'Bank accounts' },
      },
      {
        path: 'payees',
        name: 'money-payees',
        component: () => import('./views/money/PayeesView.vue'),
        meta: { title: 'Payees' },
      },
      {
        path: 'rules',
        name: 'money-rules',
        component: () => import('./views/money/RulesView.vue'),
        meta: { title: 'Transfer rules' },
      },
      {
        path: 'transfers',
        name: 'money-transfers',
        component: () => import('./views/money/TransfersView.vue'),
        meta: { title: 'Transfers' },
      },
    ],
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
  {
    path: '/advisor',
    component: () => import('./views/advisor/AdvisorLayout.vue'),
    children: [
      {
        path: '',
        name: 'advisor',
        component: () => import('./views/advisor/AdvisorProposalsView.vue'),
        meta: { title: 'Advisor proposals' },
      },
      {
        path: 'ask',
        name: 'advisor-ask',
        component: () => import('./views/advisor/AdvisorAskView.vue'),
        meta: { title: 'Ask the advisor' },
      },
      {
        path: 'findings',
        name: 'advisor-findings',
        component: () => import('./views/advisor/AdvisorFindingsView.vue'),
        meta: { title: 'Advisor findings' },
      },
      {
        path: 'topics',
        name: 'advisor-topics',
        component: () => import('./views/advisor/AdvisorTopicsView.vue'),
        meta: { title: 'Research topics and runs' },
      },
    ],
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
