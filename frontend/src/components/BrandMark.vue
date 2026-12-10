<script setup lang="ts">
// The Chimera mark: three overlapping glass lenses (one creature from three),
// drawn by hand on a 32px grid. Brief: one concept, vector, the accent hue at
// three opacities on a transparent ground, legible at 16px. It follows the
// theme through currentColor and --accent.
withDefaults(defineProps<{ size?: number }>(), { size: 32 })
</script>

<template>
  <svg class="brand-mark" :width="size" :height="size" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
    <g fill="var(--accent)" stroke="var(--accent)" stroke-width="1.25">
      <circle cx="12" cy="12.5" r="7.5" fill-opacity="0.22" />
      <circle cx="20" cy="12.5" r="7.5" fill-opacity="0.22" />
      <circle cx="16" cy="19.5" r="7.5" fill-opacity="0.22" />
    </g>
    <circle cx="16" cy="15" r="2.25" fill="var(--accent)" />
  </svg>
</template>
