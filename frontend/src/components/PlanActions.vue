<script setup lang="ts">
import { DeleteOutlined, EditOutlined, PlayCircleOutlined } from "@antdv-next/icons";
import type { TaskAction } from "../domain/plan";

const emit = defineEmits<{ edit: []; action: [value: TaskAction] }>();
</script>

<template>
  <div class="row-actions">
    <a-button size="small" type="link" aria-label="编辑" @click="emit('edit')">
      <template #icon><EditOutlined aria-hidden="true" /></template>编辑
    </a-button>
    <a-button size="small" type="link" aria-label="立即执行" @click="emit('action', 'run')">
      <template #icon><PlayCircleOutlined aria-hidden="true" /></template>立即执行
    </a-button>
    <a-button size="small" type="link" danger aria-label="删除" @click="emit('action', 'delete')">
      <template #icon><DeleteOutlined aria-hidden="true" /></template>删除
    </a-button>
  </div>
</template>
