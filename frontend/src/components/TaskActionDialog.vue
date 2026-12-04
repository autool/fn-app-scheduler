<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { performAction } from "../api/planner";
import { useTargetDirectory } from "../composables/targetDirectory";
import { actionNames, executionOptions, savedName, type TaskAction, type TaskRequest } from "../domain/plan";

const props = defineProps<{ pending: TaskRequest | null }>();
const emit = defineEmits<{ close: []; completed: [action: TaskAction] }>();
const confirmOpen = computed({ get: () => props.pending !== null, set: (value: boolean) => { if (!value) emit("close"); } });
const confirming = ref(false);
const confirmError = ref("");
const trigger = ref("");
const { prepare, targetName } = useTargetDirectory();
const enabledSteps = computed(() => (props.pending?.task.steps ?? []).filter((step) => step.enabled !== false));
const appliesTo = (step: TaskRequest["task"]["steps"][number], keys: string[]) =>
  !step.trigger_ids.length || step.trigger_ids.some((id) => keys.includes(id));
const options = computed(() => [
  { value: "", label: "全部已启用子任务", keys: [] },
  ...executionOptions(props.pending?.task.triggers ?? []).flatMap((option) => {
    const steps = enabledSteps.value.filter((step) => appliesTo(step, option.keys));
    if (!steps.length || option.whole && steps.length === enabledSteps.value.length) return [];
    const actions = steps.slice(0, 2).map((step) => actionNames[step.action] + " " + targetName(step));
    const remainder = steps.length > 2 ? ` 等 ${steps.length} 项` : "";
    return [{ ...option, label: option.label + " · " + actions.join("、") + remainder }];
  }),
]);
const selectedKeys = computed(() => options.value.find((option) => option.value === trigger.value)?.keys ?? []);
const executionSteps = computed(() => enabledSteps.value.filter((step) =>
  !trigger.value || appliesTo(step, selectedKeys.value)));
const emptyRun = computed(() => props.pending?.action === "run" && !executionSteps.value.length);
const confirmLabel = computed(() => props.pending?.action === "run" ? "执行" : "删除");
const confirmText = computed(() => {
  if (!props.pending) return "";
  const { task, action } = props.pending;
  if (action === "run" && task.steps.length === 1 && task.action === "update") {
    return "现在检查「" + targetName(task) + "」的镜像更新？";
  }
  return action === "run" ? task.steps.length === 1
    ? "现在" + actionNames[task.action] + "「" + targetName(task) + "」？" : "现在执行「" + savedName(task) + "」？"
    : "删除「" + savedName(task) + "」的计划？";
});
watch(() => props.pending, (request) => {
  confirmError.value = "";
  trigger.value = "";
  if (request?.action === "run") void prepare(request.task.steps);
});

async function executeRequest() {
  if (confirming.value || !props.pending || emptyRun.value) return;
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
  :ok-button-props="{ danger: pending?.action === 'delete', disabled: emptyRun }" @ok="executeRequest">
  <p v-if="emptyRun">没有已启用的子任务。请先在任务里打开子任务开关。</p>
  <p v-else>{{ confirmText }}</p>
  <template v-if="pending?.action === 'run' && pending.task.steps.length > 1 && !emptyRun">
    <div v-if="options.length > 1" class="workflow-input">
      <label>执行范围</label>
      <a-select v-model:value="trigger" :options="options" class="workflow-wide"
        aria-label="要执行的子任务" />
    </div>
    <ol class="manual-steps">
      <li v-for="(step, index) in executionSteps" :key="index">
        <span>{{ actionNames[step.action] }} {{ targetName(step) }}</span>
      </li>
    </ol>
  </template>
  <a-alert v-if="confirmError" :message="confirmError" type="error" show-icon />
</a-modal>
</template>
