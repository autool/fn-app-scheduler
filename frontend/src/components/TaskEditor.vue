<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { CheckOutlined } from "@antdv-next/icons";
import { saveTask } from "../api/planner";
import { savedName, type ScheduleTrigger, type Task } from "../domain/plan";
import { newStep, newTrigger, type StepDraft } from "../domain/workflow-draft";
import ScheduleEditor from "./ScheduleEditor.vue";
import StepsEditor from "./StepsEditor.vue";

const props = defineProps<{ open: boolean; task: Task | null }>();
const emit = defineEmits<{ "update:open": [value: boolean]; saved: [] }>();
const editorOpen = computed({ get: () => props.open, set: (value: boolean) => emit("update:open", value) });
const name = ref("");
const enabled = ref(true);
const triggers = ref<ScheduleTrigger[]>([]);
const steps = ref<StepDraft[]>([]);
const selectedKey = ref(0);
const saving = ref(false);
const editorError = ref("");
const referenced = computed(() => new Set(steps.value.flatMap((step) => step.trigger_ids)));
const hasTargets = computed(() => steps.value.every((step) => step.target));
let triggerSerial = 0;
let stepSerial = 0;

function addRule() {
  let id: string;
  do { id = "rule-" + ++triggerSerial; } while (triggers.value.some((trigger) => trigger.id === id));
  triggers.value.push(newTrigger(id));
}

function addStep() {
  const current = steps.value.find((step) => step.key === selectedKey.value);
  const step = newStep(++stepSerial);
  if (current) Object.assign(step, { kind: current.kind, target: current.target, label: current.label });
  steps.value.push(step);
  selectedKey.value = step.key;
}

watch(() => [props.open, props.task] as const, ([open, task]) => {
  if (!open) return;
  editorError.value = "";
  // 克隆规则及子任务，取消编辑时不会改变任务列表中的数据。
  name.value = task ? savedName(task, "") : "";
  enabled.value = task?.enabled ?? true;
  triggers.value = task ? JSON.parse(JSON.stringify(task.triggers)) : [];
  steps.value = task?.steps.map((step) => ({
    ...step, trigger_ids: [...step.trigger_ids], key: ++stepSerial, label: step.target
  })) ?? [];
  selectedKey.value = steps.value[0]?.key ?? 0;
  if (!task) {
    addRule();
    addStep();
  }
}, { immediate: true });

async function save() {
  if (saving.value || !hasTargets.value) return;
  saving.value = true;
  editorError.value = "";
  try {
    const first = steps.value[0];
    await saveTask({
      name: name.value.trim() || (first.label || first.target).slice(0, 60),
      enabled: enabled.value,
      triggers: triggers.value,
      steps: steps.value.map(({ kind, target, action, trigger_ids }) => ({ kind, target, action, trigger_ids }))
    }, props.task?.id);
    editorOpen.value = false;
    emit("saved");
  } catch (error: unknown) {
    editorError.value = error instanceof Error ? error.message : "保存失败";
  } finally {
    saving.value = false;
  }
}
</script>

<template>
<a-drawer v-model:open="editorOpen" root-class="task-drawer" size="min(100vw, clamp(880px, 82vw, 1240px))"
  :title="task ? '编辑任务' : '新建任务'" :mask="{ closable: !saving }" :closable="!saving" :keyboard="!saving">
  <a-form v-if="open" layout="vertical" class="workflow-form" @finish="save">
    <div class="workflow-settings">
      <div class="workflow-input">
        <label for="task-name">任务名称</label>
        <a-input id="task-name" v-model:value="name" :maxlength="60" placeholder="留空时使用第一个目标的名称" />
      </div>
      <a-checkbox v-model:checked="enabled">启用计划</a-checkbox>
    </div>
    <div class="workflow-grid">
      <ScheduleEditor v-model="triggers" :referenced="referenced" @add="addRule" />
      <StepsEditor v-model="steps" v-model:selected-key="selectedKey" :triggers="triggers" @add="addStep" />
    </div>
    <a-alert v-if="editorError" class="notice" :message="editorError" type="error" show-icon />
  </a-form>
  <template #footer>
    <div class="drawer-actions">
      <a-button :disabled="saving" @click="editorOpen = false">取消</a-button>
      <a-button type="primary" :disabled="!hasTargets" :loading="saving" @click="save">
        <template #icon><CheckOutlined aria-hidden="true" /></template>保存任务
      </a-button>
    </div>
  </template>
</a-drawer>
</template>
