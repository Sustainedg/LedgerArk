<!-- AI生成 — 共享状态面板：loading / empty / error / partial / disabled（LA-UI-03） -->
<script setup>
import { computed } from 'vue'

const props = defineProps({
  kind: { type: String, default: 'empty' }, // loading | empty | error | partial | disabled
  title: { type: String, default: '' },
  description: { type: String, default: '' },
  actionLabel: { type: String, default: '' },
  secondaryLabel: { type: String, default: '' },
  compact: Boolean,
})

const emit = defineEmits(['action', 'secondary'])

const isError = computed(() => props.kind === 'error')
const role = computed(() => (isError.value ? 'alert' : 'status'))
const live = computed(() => (isError.value ? 'assertive' : 'polite'))
</script>

<template>
  <section
    class="mc-state"
    :class="[`mc-state-${kind}`, { 'mc-state-compact': compact }]"
    :role="role"
    :aria-live="live"
    :aria-busy="kind === 'loading' ? 'true' : 'false'"
  >
    <!-- 加载态：骨架而不是一句「加载中…」，保留页面结构感 -->
    <template v-if="kind === 'loading'">
      <span class="sr-only">{{ title || '正在加载…' }}</span>
      <div class="mc-skeleton" aria-hidden="true">
        <span class="mc-sk mc-sk-title"></span>
        <span class="mc-sk mc-sk-line w70"></span>
        <span class="mc-sk mc-sk-line w55"></span>
        <span class="mc-sk mc-sk-line w40"></span>
      </div>
    </template>

    <template v-else>
      <svg v-if="kind === 'error'" class="mc-state-icon" viewBox="0 0 24 24" fill="none"
        stroke="currentColor" stroke-width="1.8" aria-hidden="true">
        <circle cx="12" cy="12" r="9" /><path d="M12 8v5M12 16.5v.01" />
      </svg>
      <svg v-else-if="kind === 'partial'" class="mc-state-icon" viewBox="0 0 24 24" fill="none"
        stroke="currentColor" stroke-width="1.8" aria-hidden="true">
        <path d="M12 3l9 16H3z" /><path d="M12 9v4M12 16.5v.01" />
      </svg>
      <svg v-else-if="kind === 'disabled'" class="mc-state-icon" viewBox="0 0 24 24" fill="none"
        stroke="currentColor" stroke-width="1.8" aria-hidden="true">
        <rect x="4" y="10" width="16" height="10" rx="2" /><path d="M8 10V7a4 4 0 0 1 8 0v3" />
      </svg>
      <svg v-else class="mc-state-icon" viewBox="0 0 24 24" fill="none"
        stroke="currentColor" stroke-width="1.8" aria-hidden="true">
        <path d="M4 7h16v12H4z" /><path d="M8 7V5h8v2" /><path d="M9 12h6" />
      </svg>

      <h2 v-if="title" class="mc-state-title">{{ title }}</h2>
      <p v-if="description" class="mc-state-desc">{{ description }}</p>

      <div v-if="actionLabel || secondaryLabel" class="mc-state-actions">
        <button v-if="actionLabel" type="button" class="mc-state-btn primary" @click="emit('action')">
          {{ actionLabel }}
        </button>
        <button v-if="secondaryLabel" type="button" class="mc-state-btn" @click="emit('secondary')">
          {{ secondaryLabel }}
        </button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.mc-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--sp-2);
  margin: var(--sp-4);
  padding: var(--sp-7) var(--sp-5);
  text-align: center;
  color: var(--c-text-2);
  background: var(--c-surface-2);
  border: 1px dashed var(--c-border-strong, var(--c-border));
  border-radius: var(--r-md);
}
.mc-state-compact { padding: var(--sp-4); }
.mc-state-icon { width: 32px; height: 32px; color: var(--c-text-muted); }
.mc-state-title { font-size: var(--fs-xl); font-weight: 700; color: var(--c-text); line-height: 1.35; }
.mc-state-desc {
  margin: 0;
  max-width: 30ch;
  font-size: var(--fs-md);
  line-height: 1.65;
  color: var(--c-text-muted);
}
.mc-state-actions { display: flex; flex-wrap: wrap; justify-content: center; gap: var(--sp-2); margin-top: var(--sp-2); }
.mc-state-btn {
  min-height: 44px;
  min-width: 96px;
  padding: 0 var(--sp-4);
  font: inherit;
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--c-text);
  background: var(--c-surface);
  border: 1px solid var(--c-border);
  border-radius: var(--r-sm);
  cursor: pointer;
}
.mc-state-btn.primary {
  color: #fff;
  background: var(--c-accent);
  border-color: var(--c-accent);
}
.mc-state-btn:focus-visible { outline: 2px solid var(--c-accent); outline-offset: 2px; }
.mc-state-error { border-style: solid; border-color: var(--c-error); background: var(--c-surface); }
.mc-state-error .mc-state-icon { color: var(--c-error); }
.mc-state-partial { border-style: solid; border-color: var(--c-warning); background: var(--c-surface); }
.mc-state-partial .mc-state-icon { color: var(--c-warning); }
.mc-state-disabled { border-style: solid; border-color: var(--c-border); background: var(--c-surface-2); }
.mc-skeleton { display: flex; flex-direction: column; gap: var(--sp-3); width: 100%; max-width: 320px; }
.mc-sk { display: block; height: 12px; border-radius: var(--r-xs); background: linear-gradient(90deg, var(--c-border) 25%, var(--c-surface-2) 50%, var(--c-border) 75%); background-size: 200% 100%; animation: mcShimmer 1.2s ease-in-out infinite; }
.mc-sk-title { height: 18px; width: 36%; margin: 0 auto; }
.mc-sk-line.w40 { width: 40%; }
.mc-sk-line.w55 { width: 55%; }
.mc-sk-line.w70 { width: 70%; }
@keyframes mcShimmer { 0% { background-position: 200% 0; } 100% { background-position: -200% 0; } }
@media (prefers-reduced-motion: reduce) { .mc-sk { animation: none; } }
</style>
