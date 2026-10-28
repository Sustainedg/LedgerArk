<!-- AI生成 — 分组编辑弹窗：修改名称和颜色 -->
<script setup>
import { ref, watch } from 'vue'

const props = defineProps({
  show: Boolean,
  group: Object, // { id, name, color } 或 null（新建模式）
})
const emit = defineEmits(['update:show', 'save', 'delete'])

const name = ref('')
const color = ref('#4f6ef7')
const isNew = ref(false)

const COLORS = ['#3b5bdb', '#22c55e', '#f59e0b', '#ef4444', '#8b5cf6', '#06b6d4', '#ec4899', '#6b7280']

watch(() => props.show, (v) => {
  if (v) {
    isNew.value = !props.group?.id
    name.value = props.group?.name || ''
    color.value = props.group?.color || COLORS[0]
  }
})

function onSave() {
  if (!name.value.trim()) return
  emit('save', { id: props.group?.id, name: name.value.trim(), color: color.value })
  emit('update:show', false)
}

function onDelete() {
  emit('delete', props.group?.id)
  emit('update:show', false)
}
</script>

<template>
  <van-dialog
    :show="show"
    :title="isNew ? '新建分组' : '编辑分组'"
    show-cancel-button
    @cancel="emit('update:show', false)"
    @confirm="onSave"
  >
    <div style="padding: 16px;">
      <van-field v-model="name" label="名称" placeholder="分组名称" />
      <div style="margin-top: 12px;">
        <div style="font-size: 14px; color: var(--muted); margin-bottom: 8px;">颜色</div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap;">
          <div v-for="c in COLORS" :key="c"
            @click="color = c"
            :style="{
              width: '32px', height: '32px', borderRadius: '50%',
              background: c, cursor: 'pointer',
              border: color === c ? '3px solid var(--text)' : '3px solid transparent',
            }" />
        </div>
      </div>
      <van-button v-if="!isNew" type="danger" plain block style="margin-top: 16px;"
        @click="onDelete">删除分组</van-button>
    </div>
  </van-dialog>
</template>