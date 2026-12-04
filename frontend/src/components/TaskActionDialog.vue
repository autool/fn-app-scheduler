<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { performAction } from "../api/planner";
import { actionNames, executionOptions, savedName, type TaskAction, type TaskRequest } from "../domain/plan";

const props = defineProps<{ pending: TaskRequest | null }>();
const emit = defineEmits<{ close: []; completed: [action: TaskAction] }>();
const confirmOpen = computed({ get: () => props.pending !== null, set: (value: boolean) => { if (!value) emit("close"); } });
const confirming = ref(false);
const confirmError = ref("");
const trigger = ref("");
const options = computed(() => [
  { value: "", label: "全部子任务", keys: [] },
  ...executionOptions(props.pending?.task.triggers ?? []),
]);
const selectedKeys = computed(() => options.value.find((option) => option.value === trigger.value)?.keys ?? []);
const executionSteps = computed(() => (props.pending?.task.steps ?? []).filter((step) =>
  !trigger.value || !step.trigger_ids.length || step.trigger_ids.some((id) => selectedKeys.value.includes(id))));
const confirmLabel = computed(() => props.pending?.action === "run" ? "执行" : "删除");
const confirmText = computed(() => {
  if (!props.pending) return "";
  const { task, action } = props.pending;
  return action === "run" ? task.steps.length === 1
    ? "现在" + actionNames[task.action] + "「" + task.target + "」？" : "现在执行「" + savedName(task) + "」？"
    : "删除「" + savedName(task) + "」的计划？";
});
watch(() => props.pending, () => { confirmError.value = ""; trigger.value = ""; });

async function executeRequest() {
  if (confirming.value || !props.pending) return;
  confirming.value = true;
  confirmError.value = "";
  const { task, action } = props.pending;
  try {
    await performAction(task.id, action, trigger.value || undefined);
    emit("completed", action);
  } catch (error: unknown) {
    confirmError.value = error instanceof Error ? error.message : "操作失败";
  } finally {
    confirming.value = false;
  }
}
</script>

<template>
<a-modal v-model:open="confirmOpen" :title="confirmLabel + '任务'" :ok-text="confirmLabel" cancel-text="取消"
  :confirm-loading="confirming" :mask="{ closable: !confirming }" :keyboard="!confirming"
  :closable="!confirming" :cancel-button-props="{ disabled: confirming }"
  :ok-button-props="{ danger: pending?.action === 'delete' }" @ok="executeRequest">
  <p>{{ confirmText }}</p>
  <template v-if="pending?.action === 'run' && pending.task.steps.length > 1">
    <a-select v-if="options.length > 2" v-model:value="trigger" :options="options" class="workflow-wide"
      aria-label="要执行的子任务" />
    <ol class="manual-steps">
      <li v-for="(step, index) in executionSteps" :key="index">{{ actionNames[step.action] }} · {{ step.target }}</li>
    </ol>
  </template>
  <a-alert v-if="confirmError" :message="confirmError" type="error" show-icon />
</a-modal>
</template>
