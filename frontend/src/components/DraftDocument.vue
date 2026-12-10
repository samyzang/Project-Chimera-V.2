<script setup lang="ts">
// A drafted resume and cover letter (chimera.application.drafter.ApplicationDraft)
// rendered for reading, plus the claims and the vault facts each one cites.
import { computed, ref } from 'vue'
import type { ApplicationDraftContent } from '../api/types'

const props = defineProps<{ draft: ApplicationDraftContent }>()

const tab = ref<'resume' | 'letter' | 'claims'>('resume')
const resume = computed(() => props.draft.resume ?? null)
const letter = computed(() => props.draft.cover_letter ?? null)
const claims = computed(() => props.draft.claims ?? [])
const readable = computed(() => resume.value !== null || letter.value !== null)

function contact(parts: (string | null | undefined)[]): string {
  return parts.filter((p): p is string => !!p && p.trim() !== '').join(' · ')
}
function period(start: string, end?: string | null): string {
  return `${start} – ${end || 'present'}`
}
</script>

<template>
  <div v-if="!readable" class="card-body">
    <p class="text-secondary small">This draft is not in the expected shape, so it is shown as stored.</p>
    <pre class="draft-text border rounded p-3 mb-0">{{ JSON.stringify(draft, null, 2) }}</pre>
  </div>
  <template v-else>
    <div class="card-header">
      <ul class="nav nav-tabs card-header-tabs">
        <li class="nav-item">
          <a href="#" class="nav-link" :class="{ active: tab === 'resume' }" @click.prevent="tab = 'resume'">Resume</a>
        </li>
        <li class="nav-item">
          <a href="#" class="nav-link" :class="{ active: tab === 'letter' }" @click.prevent="tab = 'letter'">Cover letter</a>
        </li>
        <li class="nav-item">
          <a href="#" class="nav-link" :class="{ active: tab === 'claims' }" @click.prevent="tab = 'claims'">
            Claims <span class="badge bg-secondary-lt ms-1">{{ claims.length }}</span>
          </a>
        </li>
      </ul>
    </div>

    <div v-if="tab === 'resume'" class="card-body doc-page" data-test="resume">
      <template v-if="resume">
        <h3 class="mb-1">{{ resume.full_name }}</h3>
        <div class="text-secondary small">
          {{ contact([resume.email, resume.phone, resume.location, ...(resume.links ?? [])]) }}
        </div>

        <section v-if="resume.summary?.length">
          <h4 class="doc-heading">Summary</h4>
          <p v-for="(line, i) in resume.summary" :key="i" class="mb-1">{{ line }}</p>
        </section>

        <section v-if="resume.experience?.length">
          <h4 class="doc-heading">Experience</h4>
          <div v-for="(job, i) in resume.experience" :key="i" class="mb-3">
            <div class="d-flex flex-wrap gap-2 align-items-baseline">
              <span><strong>{{ job.title }}</strong> &middot; {{ job.company }}</span>
              <span class="ms-auto text-secondary small text-nowrap">{{ period(job.start, job.end) }}</span>
            </div>
            <div v-if="job.location" class="text-secondary small">{{ job.location }}</div>
            <ul v-if="job.bullets?.length" class="mb-0 mt-1 ps-3">
              <li v-for="(b, j) in job.bullets" :key="j">{{ b }}</li>
            </ul>
          </div>
        </section>

        <section v-if="resume.education?.length">
          <h4 class="doc-heading">Education</h4>
          <div v-for="(e, i) in resume.education" :key="i">
            <strong>{{ e.degree }}</strong>, {{ e.institution }}<span v-if="e.year" class="text-secondary"> &middot; {{ e.year }}</span>
          </div>
        </section>

        <section v-if="resume.skills?.length">
          <h4 class="doc-heading">Skills</h4>
          <div>{{ resume.skills.join(', ') }}</div>
        </section>
        <section v-if="resume.certifications?.length">
          <h4 class="doc-heading">Certifications</h4>
          <div>{{ resume.certifications.join(', ') }}</div>
        </section>
        <section v-if="resume.languages?.length">
          <h4 class="doc-heading">Languages</h4>
          <div>{{ resume.languages.map((l) => `${l.language} (${l.level})`).join(', ') }}</div>
        </section>
      </template>
      <div v-else class="text-secondary">This draft has no resume.</div>
    </div>

    <div v-else-if="tab === 'letter'" class="card-body doc-page" data-test="cover-letter">
      <template v-if="letter">
        <div class="mb-3">
          <strong>{{ letter.full_name }}</strong>
          <div class="text-secondary small">{{ contact([letter.email, letter.phone]) }}</div>
        </div>
        <div class="mb-3 text-secondary small">
          Re: {{ letter.role }}<span v-if="letter.organization">, {{ letter.organization }}</span>
        </div>
        <p v-for="(para, i) in letter.paragraphs" :key="i">{{ para }}</p>
      </template>
      <div v-else class="text-secondary">This draft has no cover letter.</div>
    </div>

    <div v-else class="card-body">
      <p class="text-secondary small">
        Every factual statement cites the verified vault facts behind it. A draft with an
        unsupported claim is refused before it reaches you.
      </p>
      <div v-if="!claims.length" class="text-secondary">No claims recorded.</div>
      <div v-for="(c, i) in claims" :key="i" class="border-bottom py-2 small">
        <div>{{ c.text }}</div>
        <div class="mt-1">
          <span v-for="f in c.fact_ids" :key="f" class="badge bg-secondary-lt me-1 mono">{{ f }}</span>
          <span v-if="!c.fact_ids.length" class="badge bg-red-lt">No fact cited</span>
          <span v-if="c.denies_outside_work" class="badge bg-red-lt">Denies outside work</span>
        </div>
      </div>
    </div>
  </template>
</template>
