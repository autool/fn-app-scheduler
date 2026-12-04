<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { CheckOutlined } from "@antdv-next/icons";
import { saveTask } from "../api/planner";
import { savedName, type ScheduleTrigger, type Task } from "../domain/plan";
import { newStep, newTrigger, type StepDraft, type TriggerDraft } from "../domain/workflow-draft";
import ScheduleEditor from "./ScheduleEditor.vue";
import StepsEditor from "./StepsEditor.vue";

const props = defineProps<{ open: boolean; task: Task | null }>();
const emit = defineEmits<{ "update:open": [value: boolean]; saved: [] }>();
const editorOpen = computed({ get: () => props.open, set: (value: boolean) => emit("update:open", value) });
const name = ref("");
const enabled = ref(true);
const triggers = ref<TriggerDraft[]>([]);
const steps = ref<StepDraft[]>([]);
const selectedKey = ref(0);
const selectedRuleId = ref("");
const saving = ref(false);
const editorError = ref("");
const referenced = computed(() => new Set(steps.value.flatMap((step) => step.trigger_ids)));
const hasTargets = computed(() => steps.value.every((step) => step.target));
const activeRule = computed(() => triggers.value.find((rule) => rule.id === selectedRuleId.value));
let scheduleSerial = 0;
let scheduleKeys = new Set<string>();
let stepSerial = 0;

function nextScheduleId(prefix: "rule" | "time"): string {
  let id: string;
  do { id = prefix + "-" + ++scheduleSerial; } while (scheduleKeys.has(id));
  scheduleKeys.add(id);
  return id;
}

function addRule() {
  const id = nextScheduleId("rule");
  triggers.value.push(newTrigger(id, nextScheduleId("time")));
  selectedRuleId.value = id;
}

function addStep() {
  const current = steps.value.find((step) => step.key === selectedKey.value);
  const step = newStep(++stepSerial);
  if (current) Object.assign(step, { kind: current.kind, target: current.target, label: current.label,
    trigger_ids: [...current.trigger_ids] });
  steps.value.push(step);
  selectedKey.value = step.key;
}

function setStepTime(clock: string) {
  const rule = activeRule.value;
  const step = steps.value.find((item) => item.key === selectedKey.value);
  if (!step || !rule || !("times" in rule)) return;
  const previous = step.trigger_ids.length === 1 ? rule.time_ids.indexOf(step.trigger_ids[0]) : -1;
  const shared = previous >= 0 && steps.value.some((item) => item !== step && (
    !item.trigger_ids.length || item.trigger_ids.includes(rule.id) || item.trigger_ids.includes(rule.time_ids[previous])
  ));
  let index = rule.times.indexOf(clock);
  if (index >= 0) {
    step.trigger_ids = [rule.time_ids[index]];
    if (previous >= 0 && previous !== index && !shared) {
      rule.times.splice(previous, 1);
      rule.time_ids.splice(previous, 1);
    }
    editorError.value = "";
    return;
  }
  // 单独使用的时间可以直接改；共享时间保留给原有子任务。
  index = previous >= 0 && !shared ? previous : rule.times.indexOf("");
  if (index < 0) {
    if (rule.times.length >= 12) {
      editorError.value = "每条规则最多设置 12 个时间";
      return;
    }
    index = rule.times.length;
    rule.time_ids.push(nextScheduleId("time"));
  }
  rule.times[index] = clock;
  step.trigger_ids = [rule.time_ids[index]];
  editorError.value = "";
}

watch(() => [props.open, props.task] as const, ([open, task]) => {
  if (!open) return;
  editorError.value = "";
  // 克隆规则及子任务，取消编辑时不会改变任务列表中的数据。
  name.value = task ? savedName(task, "") : "";
  enabled.value = task?.enabled ?? true;
  const savedRules: ScheduleTrigger[] = task ? JSON.parse(JSON.stringify(task.triggers)) : [];
  scheduleSerial = 0;
  scheduleKeys = new Set(savedRules.flatMap((rule) => [rule.id, ...("times" in rule ? rule.time_ids ?? [] : [])]));
  // 旧任务只有时钟值。编辑时补充标识，改时间或排序后仍可保留绑定。
  triggers.value = savedRules.map((rule) => "times" in rule
    ? { ...rule, time_ids: rule.time_ids ?? rule.times.map(() => nextScheduleId("time")) }
    : rule);
  selectedRuleId.value = triggers.value[0]?.id ?? "";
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
      <ScheduleEditor v-model="triggers" v-model:selected-id="selectedRuleId" :referenced="referenced"
        :new-time-id="() => nextScheduleId('time')" @add="addRule" />
      <StepsEditor v-model="steps" v-model:selected-key="selectedKey" :triggers="triggers"
        :active-rule="activeRule" @add="addStep" @set-time="setStepTime" />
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
