<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ArrowDownOutlined, ArrowUpOutlined, DeleteOutlined, OrderedListOutlined,
  PlayCircleOutlined, PlusOutlined, StopOutlined, SyncOutlined, DownloadOutlined } from "@antdv-next/icons";
import { actionNames, executionOptions, kindNames, ruleLabel, type PlanAction, type ScheduleTrigger, type Target } from "../domain/plan";
import type { StepDraft } from "../domain/workflow-draft";
import TargetPicker from "./TargetPicker.vue";

const props = defineProps<{ triggers: ScheduleTrigger[]; activeRule?: ScheduleTrigger }>();
const steps = defineModel<StepDraft[]>({ required: true });
const selectedKey = defineModel<number>("selectedKey", { required: true });
const emit = defineEmits<{ add: []; setTime: [clock: string] }>();
const active = computed(() => steps.value.find((step) => step.key === selectedKey.value));
const options = computed(() => executionOptions(props.triggers));
const labels = computed(() => new Map(options.value.map((item) => [item.value, item.label])));
const clockInput = ref("");
const validClock = computed(() => /^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/.test(clockInput.value));
watch([selectedKey, () => props.activeRule?.id], () => { clockInput.value = ""; });
const targetKinds = [
  { value: "app", label: kindNames.app },
  { value: "container", label: kindNames.container },
];
const icons = { start: PlayCircleOutlined, stop: StopOutlined, pull: DownloadOutlined, rebuild: SyncOutlined };
const actions = computed<PlanAction[]>(() =>
  active.value?.kind === "container" ? ["start", "stop", "pull", "rebuild"] : ["start", "stop"]);

function timeSummary(step: StepDraft) {
  if (step.trigger_ids.length) return step.trigger_ids.map((id) => labels.value.get(id) ?? "已移除时间").join("、");
  return props.triggers.length ? "所有时间" : "手动执行";
}

function confirmClock() {
  if (!validClock.value) return;
  emit("setTime", clockInput.value);
  clockInput.value = "";
}

function move(index: number, direction: -1 | 1) {
  if (index + direction < 0 || index + direction >= steps.value.length) return;
  const [step] = steps.value.splice(index, 1);
  steps.value.splice(index + direction, 0, step);
}

function remove(index: number) {
  if (steps.value.length < 2) return;
  const [removed] = steps.value.splice(index, 1);
  if (removed.key === selectedKey.value) selectedKey.value = steps.value[Math.min(index, steps.value.length - 1)].key;
}

function changeKind(kind: string) {
  const step = active.value;
  if (!step || (kind !== "app" && kind !== "container") || step.kind === kind) return;
  Object.assign(step, { kind, target: "", label: "" });
  if (kind === "app" && !actions.value.includes(step.action)) step.action = "start";
}

function selectTarget(target: Target) {
  if (active.value) Object.assign(active.value, { target: target.id, label: target.label });
}
</script>

<template>
  <section class="workflow-section" aria-label="子任务设置">
    <div class="field-head">
      <h2><OrderedListOutlined aria-hidden="true" /> 子任务</h2>
      <a-button size="small" :disabled="steps.length >= 16" @click="emit('add')">
        <template #icon><PlusOutlined aria-hidden="true" /></template>添加子任务
      </a-button>
    </div>
    <ol class="workflow-step-list" aria-label="子任务顺序">
      <li v-for="(step, index) in steps" :key="step.key" class="workflow-step"
        :class="{ 'workflow-step-active': step.key === selectedKey }">
        <button type="button" class="workflow-step-select" :aria-pressed="step.key === selectedKey"
          @click="selectedKey = step.key">
          <span class="workflow-number">{{ index + 1 }}</span>
          <component :is="icons[step.action]" aria-hidden="true" />
          <span class="workflow-step-caption">
            <strong>{{ actionNames[step.action] }}</strong>
            <small>{{ step.label || step.target || '选择目标' }} · {{ timeSummary(step) }}</small>
          </span>
        </button>
        <div class="workflow-step-controls">
          <a-button type="text" size="small" :disabled="index === 0" :aria-label="'上移子任务 ' + (index + 1)"
            @click="move(index, -1)"><template #icon><ArrowUpOutlined aria-hidden="true" /></template></a-button>
          <a-button type="text" size="small" :disabled="index === steps.length - 1" :aria-label="'下移子任务 ' + (index + 1)"
            @click="move(index, 1)"><template #icon><ArrowDownOutlined aria-hidden="true" /></template></a-button>
          <a-button type="text" size="small" danger :disabled="steps.length === 1" :aria-label="'删除子任务 ' + (index + 1)"
            @click="remove(index)"><template #icon><DeleteOutlined aria-hidden="true" /></template></a-button>
        </div>
      </li>
    </ol>
    <p v-if="steps.length > 1" class="workflow-hint">同一时间的子任务从上到下执行，失败后停止后续步骤。</p>
    <template v-if="active">
      <a-segmented block :value="active.kind" :options="targetKinds" aria-label="目标类型" @change="changeKind" />
      <div class="workflow-input">
        <label>动作</label>
        <a-radio-group v-model:value="active.action" button-style="solid">
          <a-radio-button v-for="action in actions" :key="action" :value="action">{{ actionNames[action] }}</a-radio-button>
        </a-radio-group>
        <small v-if="active.action === 'rebuild'" class="workflow-hint">
          支持已停止、能读取原配置的单实例 Compose 容器。重建后由「启动」子任务启动。
        </small>
      </div>
      <div v-if="triggers.length" class="workflow-input">
        <label>执行时间</label>
        <a-select v-model:value="active.trigger_ids" mode="multiple" :options="options" allow-clear
          placeholder="所有时间，可选指定时间" aria-label="子任务使用的时间" class="workflow-wide" />
        <div v-if="activeRule && 'times' in activeRule" class="workflow-inline">
          <a-input v-model:value="clockInput" type="time" aria-label="为子任务设定时间"
            class="workflow-clock-input" @press-enter.prevent="confirmClock" />
          <a-button :disabled="!validClock" size="small" @click="confirmClock">设为执行时间</a-button>
          <small class="workflow-hint">规则 {{ triggers.indexOf(activeRule) + 1 }} · {{ ruleLabel(activeRule) }}</small>
        </div>
      </div>
      <TargetPicker :kind="active.kind" :target="active.target" @select="selectTarget" @resolved="selectTarget" />
    </template>
  </section>
</template>
