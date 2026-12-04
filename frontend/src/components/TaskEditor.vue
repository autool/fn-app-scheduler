<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { CheckOutlined } from "@antdv-next/icons";
import { saveTask } from "../api/planner";
import { savedName, type Task } from "../domain/plan";
import { buildSchedule, canRecoverDaily, dailyTemplateSteps, firstDraftIssue, loadSteps, newStep,
  type DailyTemplateDraft, type DraftIssue, type StepDraft } from "../domain/workflow-draft";
import DailyTemplate from "./DailyTemplate.vue";
import StepsEditor from "./StepsEditor.vue";

const props = defineProps<{ open: boolean; task: Task | null; daily: boolean; copying: boolean }>();
const emit = defineEmits<{ "update:open": [value: boolean]; saved: [] }>();
const editorOpen = computed({ get: () => props.open, set: (value: boolean) => emit("update:open", value) });
const name = ref("");
const enabled = ref(true);
const manual = ref(false);
const resumeOnBoot = ref(false);
const steps = ref<StepDraft[]>([]);
const selectedKey = ref(0);
const stepEditor = ref<InstanceType<typeof StepsEditor> | null>(null);
const templateEditor = ref<InstanceType<typeof DailyTemplate> | null>(null);
const useTemplate = ref(false);
const template = ref<DailyTemplateDraft>({ kind: "app", target: "", label: "", start: "", stop: "" });
const saving = ref(false);
const submitted = ref(false);
const editorError = ref("");
const draftSteps = computed(() => useTemplate.value ? dailyTemplateSteps(template.value) : steps.value);
const canRecover = computed(() => !manual.value && canRecoverDaily(draftSteps.value));
const issue = computed<DraftIssue | undefined>(() => {
  if (!submitted.value) return;
  const issue = firstDraftIssue(draftSteps.value, !manual.value);
  if (!useTemplate.value) return issue;
  if (issue) return { ...issue, message: issue.field === "target" ? "请选择应用或容器"
    : issue.step === 1 ? "请填写启动时间" : "请填写停止时间" };
  if (template.value.start === template.value.stop) {
    return { step: 2, field: "schedule", message: "启动时间和停止时间应分开设置" };
  }
});
let stepSerial = 0;

function addStep() {
  const current = steps.value.find((step) => step.key === selectedKey.value);
  const step = newStep(++stepSerial, current);
  steps.value.push(step);
  selectedKey.value = step.key;
}

watch(() => [props.open, props.task, props.daily, props.copying] as const, ([open, task, daily, copying]) => {
  if (!open) return;
  editorError.value = "";
  submitted.value = false;
  useTemplate.value = !task && daily;
  template.value = { kind: "app", target: "", label: "", start: "", stop: "" };
  name.value = task ? copying ? savedName(task).slice(0, 57) + " 副本" : savedName(task, "") : "";
  enabled.value = copying ? false : task?.enabled ?? true;
  resumeOnBoot.value = task?.resume_on_boot ?? false;
  manual.value = Boolean(task && !task.triggers.length);
  steps.value = task ? loadSteps(task.triggers, task.steps) : [newStep(1)];
  stepSerial = steps.value.length;
  selectedKey.value = steps.value[0].key;
}, { immediate: true });

function editTemplateSteps() {
  steps.value = dailyTemplateSteps(template.value);
  selectedKey.value = steps.value[0].key;
  stepSerial = steps.value.length;
  submitted.value = false;
  useTemplate.value = false;
}

async function save() {
  if (saving.value) return;
  submitted.value = true;
  editorError.value = "";
  if (issue.value) {
    await (useTemplate.value ? templateEditor.value : stepEditor.value)?.revealIssue(issue.value);
    return;
  }
  const schedule = buildSchedule(draftSteps.value, !manual.value);
  if (schedule.triggers.length > 12) {
    editorError.value = "每条计划最多可安排 12 组执行周期，请合并相近的周期或减少时间";
    return;
  }
  saving.value = true;
  try {
    const first = draftSteps.value[0];
    await saveTask({
      name: name.value.trim() || (first.label || first.target).slice(0, 60),
      enabled: enabled.value,
      resume_on_boot: resumeOnBoot.value && canRecover.value,
      ...schedule,
    }, props.copying ? undefined : props.task?.id);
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
<a-drawer v-model:open="editorOpen" root-class="task-drawer"
  :size="useTemplate ? 'min(100vw, 610px)' : 'min(100vw, clamp(820px, 74vw, 1100px))'"
  :title="copying ? '复制计划' : task ? '编辑任务' : useTemplate ? '每天启停' : '新建任务'"
  :mask="{ closable: !saving }" :closable="!saving" :keyboard="!saving">
  <a-form v-if="open" layout="vertical" class="workflow-form" @finish="save">
    <div class="workflow-settings">
      <div class="workflow-input">
        <label for="task-name">任务名称</label>
        <a-input id="task-name" v-model:value="name" :maxlength="60" placeholder="选填，默认使用第一个应用或容器的名称" />
      </div>
      <div class="workflow-flags">
        <a-checkbox v-if="!useTemplate" v-model:checked="manual">仅手动执行</a-checkbox>
        <a-checkbox v-model:checked="enabled">启用计划</a-checkbox>
      </div>
    </div>
    <DailyTemplate v-if="useTemplate" ref="templateEditor" v-model="template" :issue="issue" />
    <StepsEditor v-else ref="stepEditor" v-model="steps" v-model:selected-key="selectedKey"
      :automatic="!manual" :issue="issue" @add="addStep" />
    <div v-if="canRecover || resumeOnBoot" class="workflow-input boot-option">
      <a-checkbox :checked="resumeOnBoot && canRecover" :disabled="!canRecover"
        @update:checked="(value) => resumeOnBoot = Boolean(value)">开机后恢复当前时段</a-checkbox>
      <small class="workflow-hint">{{ canRecover ? 'NAS 重启后按当前时段启动或停止目标。' : '需要同一目标的每天启动和每天停止各一条。' }}</small>
    </div>
  </a-form>
  <template #footer>
    <div class="drawer-actions">
      <div v-if="issue || editorError" class="workflow-footer-error workflow-error" role="alert">
        {{ issue?.message || editorError }}
      </div>
      <a-button v-if="useTemplate" type="link" :disabled="saving" @click="editTemplateSteps">编辑子任务</a-button>
      <a-button :disabled="saving" @click="editorOpen = false">取消</a-button>
      <a-button type="primary" :loading="saving" @click="save">
        <template #icon><CheckOutlined aria-hidden="true" /></template>保存任务
      </a-button>
    </div>
  </template>
</a-drawer>
</template>
