<script setup lang="ts">
// One research finding, as read by a human deciding on it. Every string came from
// a model reading the web: it is rendered as text, and only http(s) URLs link out.
import { computed } from 'vue'
import type { AdvisorFinding, AdvisorProvenance } from '../api/types'
import {
  effortLabel,
  findingKindLabel,
  linkLabel,
  riskTone,
  safeHttpUrl,
} from '../lib/advisor'
import { confidenceBar, formatDate, formatDateTime, formatPercent, humanize } from '../lib/format'

const props = defineProps<{ finding: AdvisorFinding; provenance?: AdvisorProvenance | null }>()

const sources = computed(() =>
  props.finding.sources.map((raw) => {
    const href = safeHttpUrl(raw)
    return { raw, href, label: href ? linkLabel(href) : raw }
  }),
)

const prov = computed<AdvisorProvenance | null>(() => props.provenance ?? props.finding.provenance)
const repoHref = computed(() => safeHttpUrl(prov.value?.repository))
const maintainers = computed(() => {
  const list: unknown = prov.value?.maintainers
  return Array.isArray(list) ? list.filter((m): m is string => typeof m === 'string') : []
})
function text(value: unknown): string {
  return value === null || value === undefined || value === '' ? '—' : String(value)
}
</script>

<template>
  <div class="panel-body">
    <dl class="dl">
      <dt>Kind</dt>
      <dd>{{ findingKindLabel[finding.kind] }}</dd>
      <dt>Confidence</dt>
      <dd class="d-flex align-items-center flex-wrap gap-2 advisor-meter-row">
        <span class="meter" aria-hidden="true">
          <span
            class="meter-fill d-block"
            :class="confidenceBar(finding.confidence)"
            :style="{ width: `${Math.round(finding.confidence * 100)}%` }"
          ></span>
        </span>
        <span class="tabular fw-medium">{{ formatPercent(finding.confidence) }}</span>
        <span class="text-secondary text-xs">as judged by the research agent from its sources</span>
      </dd>
      <dt>Effort</dt>
      <dd>{{ effortLabel[finding.effort] }}</dd>
      <dt>Risk</dt>
      <dd :class="riskTone[finding.risk]" class="fw-medium">{{ humanize(finding.risk) }}</dd>
      <dt>Seen</dt>
      <dd>
        {{ finding.seen_count === 1 ? 'Once' : `${finding.seen_count} times` }}, last {{ formatDateTime(finding.last_seen_at) }}
      </dd>
      <template v-if="finding.affected.length">
        <dt>Affects</dt>
        <dd>
          <ul class="list-unstyled m-0">
            <li v-for="path in finding.affected" :key="path" class="mono text-xs">{{ path }}</li>
          </ul>
        </dd>
      </template>
      <template v-if="finding.redactions">
        <dt>Redacted</dt>
        <dd class="text-secondary">
          {{ finding.redactions }} passage{{ finding.redactions === 1 ? '' : 's' }} removed before storage (secrets or private data).
        </dd>
      </template>
    </dl>
  </div>

  <div class="panel-body">
    <h3 class="section-label">Summary</h3>
    <p class="prose text-pre mb-0">{{ finding.summary }}</p>
  </div>

  <div class="panel-body">
    <h3 class="section-label">Sources</h3>
    <ul class="list-unstyled m-0 advisor-sources" data-test="finding-sources">
      <li v-for="(s, i) in sources" :key="i">
        <a v-if="s.href" :href="s.href" target="_blank" rel="noopener noreferrer" class="external-link">
          {{ s.label }}<span class="visually-hidden"> (opens in a new tab)</span>
        </a>
        <span v-else class="mono text-xs text-secondary">{{ s.label }} <span class="text-muted">(not a web link)</span></span>
      </li>
    </ul>
  </div>

  <div class="panel-body">
    <h3 class="section-label">Proposed change</h3>
    <div class="draft-text sheet-sunken">{{ finding.proposed_change }}</div>
  </div>

  <div v-if="finding.verification_steps.length" class="panel-body">
    <h3 class="section-label">How to verify it</h3>
    <ol class="prose ps-3 mb-0 small">
      <li v-for="(step, i) in finding.verification_steps" :key="i" class="mb-1">{{ step }}</li>
    </ol>
  </div>

  <div v-if="prov" class="panel-body" data-test="finding-provenance">
    <h3 class="section-label">Provenance</h3>
    <p class="field-hint mt-0 mb-2">Gathered by the research agent; check it yourself before adopting anything.</p>
    <dl class="dl">
      <dt>Repository</dt>
      <dd>
        <a v-if="repoHref" :href="repoHref" target="_blank" rel="noopener noreferrer">{{ linkLabel(repoHref) }}<span class="visually-hidden"> (opens in a new tab)</span></a>
        <span v-else>{{ text(prov.repository) }}</span>
      </dd>
      <dt>Package</dt>
      <dd><span class="mono">{{ text(prov.package) }}</span><span v-if="prov.ecosystem" class="text-secondary"> &middot; {{ prov.ecosystem }}</span></dd>
      <dt>License</dt>
      <dd class="mono">{{ text(prov.license) }}</dd>
      <dt>Maintainers</dt>
      <dd>{{ maintainers.length ? maintainers.join(', ') : '—' }}</dd>
      <dt>Last release</dt>
      <dd>{{ text(prov.last_release) }}<span v-if="prov.last_release_date" class="text-secondary"> &middot; {{ formatDate(String(prov.last_release_date)) }}</span></dd>
      <dt>Stars</dt>
      <dd class="tabular">{{ text(prov.stars) }}</dd>
      <dt>Open advisories</dt>
      <dd class="tabular" :class="{ 'text-danger fw-medium': Number(prov.open_advisories) > 0 }">{{ text(prov.open_advisories) }}</dd>
    </dl>
  </div>
</template>
