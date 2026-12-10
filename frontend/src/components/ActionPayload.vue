<script setup lang="ts">
// The prepared payload of an entity action: the plan's reasons, the filing
// packet and any drafted documents. Unknown keys are shown as stored.
import { computed, ref } from 'vue'
import { humanize } from '../lib/format'
import AppIcon from './AppIcon.vue'

const props = defineProps<{ payload: Record<string, unknown> }>()

const KNOWN = new Set([
  'summary',
  'reasons',
  'assumptions',
  'warnings',
  'state',
  'name',
  'packet',
  'packet_missing',
  'operating_agreement',
])

const strings = (value: unknown): string[] =>
  Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : []

const reasons = computed(() => strings(props.payload.reasons))
const assumptions = computed(() => strings(props.payload.assumptions))
const warnings = computed(() => strings(props.payload.warnings))
const missing = computed(() => strings(props.payload.packet_missing))
const agreement = computed(() =>
  typeof props.payload.operating_agreement === 'string' ? props.payload.operating_agreement : null,
)

function flatten(value: unknown, prefix = ''): { key: string; value: string }[] {
  if (value === null || value === undefined || value === '') return [{ key: prefix, value: '—' }]
  if (typeof value !== 'object') return [{ key: prefix, value: String(value) }]
  if (Array.isArray(value)) return [{ key: prefix, value: value.map(String).join(', ') || '—' }]
  return Object.entries(value as Record<string, unknown>).flatMap(([k, v]) =>
    flatten(v, prefix ? `${prefix} · ${humanize(k)}` : humanize(k)),
  )
}
const packet = computed(() =>
  props.payload.packet && typeof props.payload.packet === 'object' ? flatten(props.payload.packet) : [],
)
const other = computed(() => {
  const rest = Object.fromEntries(Object.entries(props.payload).filter(([k]) => !KNOWN.has(k)))
  return Object.keys(rest).length ? JSON.stringify(rest, null, 2) : null
})
const showAgreement = ref(false)
</script>

<template>
  <div class="small">
    <div v-if="!Object.keys(payload).length" class="text-secondary">Nothing prepared: every step of this action is yours.</div>
    <div v-if="payload.state || payload.name" class="mb-2">
      <span v-if="payload.state">State: <strong>{{ payload.state }}</strong></span>
      <span v-if="payload.name" class="ms-3">Name: <strong>{{ payload.name }}</strong></span>
    </div>
    <div v-if="warnings.length" class="notice tone-warning py-2 mb-2">
      <AppIcon name="alert" class="notice-icon" />
      <div class="notice-content">
        <div v-for="w in warnings" :key="w">{{ w }}</div>
      </div>
    </div>
    <div v-if="reasons.length" class="mb-2">
      <div class="fw-semibold">Why</div>
      <ul class="mb-0 ps-3"><li v-for="r in reasons" :key="r">{{ r }}</li></ul>
    </div>
    <div v-if="assumptions.length" class="mb-2">
      <div class="fw-semibold">Assumptions</div>
      <ul class="mb-0 ps-3 text-secondary"><li v-for="a in assumptions" :key="a">{{ a }}</li></ul>
    </div>
    <div v-if="packet.length" class="mb-2">
      <div class="fw-semibold">Filing packet</div>
      <dl class="dl mb-0">
        <template v-for="p in packet" :key="p.key">
          <dt class="text-secondary">{{ p.key }}</dt>
          <dd>{{ p.value }}</dd>
        </template>
      </dl>
      <div v-if="missing.length" class="text-notice mt-1">Missing before filing: {{ missing.join(', ') }}</div>
    </div>
    <div v-if="agreement" class="mb-2">
      <button type="button" class="btn btn-sm btn-quiet px-0" @click="showAgreement = !showAgreement">
        {{ showAgreement ? 'Hide' : 'Show' }} the draft operating agreement
      </button>
      <pre v-if="showAgreement" class="draft-text p-3 mt-1 mb-0">{{ agreement }}</pre>
    </div>
    <div v-if="other" class="mb-0">
      <div class="fw-semibold">Other prepared data</div>
      <pre class="draft-text p-2 mb-0">{{ other }}</pre>
    </div>
  </div>
</template>
