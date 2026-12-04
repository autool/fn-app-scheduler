<script setup lang="ts">
import { computed } from "vue";
import { actionNames, formatTime, runStatus, savedName, stateColors, type Run } from "../domain/plan";

const props = defineProps<{ detail: Run | null }>();
const emit = defineEmits<{ close: [] }>();
const detailsOpen = computed({ get: () => props.detail !== null, set: (value: boolean) => { if (!value) emit("close"); } });
</script>

<template>
<a-modal v-model:open="detailsOpen" title="执行详情" :footer="null" destroy-on-hidden>
  <template v-if="detail">
    <a-descriptions :column="1" size="small">
      <a-descriptions-item label="任务">{{ savedName(detail) }}</a-descriptions-item>
      <a-descriptions-item v-if="detail.results.length <= 1" label="目标">{{ detail.target }}</a-descriptions-item>
      <a-descriptions-item v-if="detail.results.length <= 1" label="动作">{{ actionNames[detail.action] }}</a-descriptions-item>
      <a-descriptions-item label="时间">{{ formatTime(detail.queued, true) }}</a-descriptions-item>
      <a-descriptions-item label="方式">{{ detail.slot ? "定时" : "手动" }}</a-descriptions-item>
      <a-descriptions-item label="结果">{{ runStatus(detail) }}</a-descriptions-item>
    </a-descriptions>
    <p v-if="detail.results.length > 1 && (detail.state === 'unknown' || detail.state === 'skipped')" class="workflow-hint">
      {{ detail.message }}
    </p>
    <ol v-if="detail.results.length > 1" class="run-step-list">
      <li v-for="(step, index) in detail.results" :key="index" class="run-step">
        <strong>{{ actionNames[step.action] }} · {{ step.target }}</strong>
        <a-tag :color="stateColors[step.state]">{{ runStatus(step) }}</a-tag>
        <details v-if="step.message" class="command-output">
          <summary>命令输出</summary>
          <pre>{{ step.message }}</pre>
        </details>
      </li>
    </ol>
    <details v-else-if="detail.message" class="command-output">
      <summary>命令输出</summary>
      <pre>{{ detail.message }}</pre>
    </details>
    <div class="drawer-actions"><a-button @click="detailsOpen = false">关闭</a-button></div>
  </template>
</a-modal>
</template>
