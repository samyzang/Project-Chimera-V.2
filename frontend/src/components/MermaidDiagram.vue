<script setup lang="ts">
// Renders a Mermaid flowchart. mermaid is imported lazily so it only loads on
// the swarm screen. securityLevel 'strict' keeps labels as text.
import { onMounted, ref, watch } from 'vue'
import { theme } from '../lib/theme'
import AppIcon from './AppIcon.vue'

const props = defineProps<{ source: string }>()
const svg = ref('')
const error = ref<string | null>(null)
let counter = 0

async function render(): Promise<void> {
  error.value = null
  try {
    const { default: mermaid } = await import('mermaid')
    const dark = theme.value === 'dark'
    mermaid.initialize({
      startOnLoad: false,
      securityLevel: 'strict',
      theme: dark ? 'dark' : 'neutral',
      flowchart: { htmlLabels: false },
    })
    counter += 1
    const result = await mermaid.render(`swarm-graph-${counter}`, props.source)
    svg.value = result.svg
  } catch (err) {
    svg.value = ''
    error.value = err instanceof Error ? err.message : String(err)
  }
}

onMounted(render)
watch([() => props.source, theme], render)
</script>

<template>
  <div>
    <div v-if="error" class="notice tone-warning">
      <AppIcon name="alert" class="notice-icon" />
      <div class="notice-content">
        The diagram could not be rendered: {{ error }}
        <pre class="mt-2 mb-0 small">{{ source }}</pre>
      </div>
    </div>
    <div v-else-if="!svg" class="text-secondary small p-3">Rendering diagram&hellip;</div>
    <!-- mermaid output with securityLevel 'strict' is sanitized SVG. -->
    <div v-else class="mermaid-graph" v-html="svg"></div>
  </div>
</template>

<style scoped>
.mermaid-graph :deep(svg) {
  max-width: 100%;
  height: auto;
}
</style>
