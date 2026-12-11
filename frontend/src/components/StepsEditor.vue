<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import { ArrowDownOutlined, ArrowUpOutlined, DeleteOutlined, DownOutlined, OrderedListOutlined,
  PlayCircleOutlined, PlusOutlined, StopOutlined, SyncOutlined, DownloadOutlined } from "@antdv-next/icons";
import { operationName, kindNames, targetKinds, type Target, type TargetKind } from "../domain/plan";
import { copySchedule, issueWithSchedule, scheduleText, type DraftIssue, type StepDraft } from "../domain/workflow-draft";
import ScheduleEditor from "./ScheduleEditor.vue";
import TargetPicker from "./TargetPicker.vue";

const props = defineProps<{ automatic: boolean; issue?: DraftIssue }>();
const steps = defineModel<StepDraft[]>({ required: true });
const selectedKey = defineModel<number>("selectedKey", { required: true });
const emit = defineEmits<{ add: [] }>();
const panel = ref<HTMLElement | null>(null);
const showTargets = ref(false);
const activeIndex = computed(() => steps.value.findIndex((step) => step.key === selectedKey.value));
const active = computed(() => steps.value[activeIndex.value]);
const previous = computed(() => steps.value[activeIndex.value - 1]);
const canReuseTime = computed(() => {
  const schedule = active.value?.schedules[0];
  return active.value?.schedules.length === 1 && schedule && "times" in schedule && schedule.times.every((time) => !time)
    && previous.value?.schedules.every((rule) => !issueWithSchedule(rule));
});
const activeIssue = computed(() => props.issue?.step === selectedKey.value ? props.issue : undefined);
const icons = { start: PlayCircleOutlined, stop: StopOutlined, pull: DownloadOutlined,
  rebuild: SyncOutlined, update: SyncOutlined };
const actions = computed(() => active.value?.kind === "container"
  ? ["start", "stop", "pull"] as const : ["start", "stop"] as const);
const usesOldRebuild = computed(() =>
  active.value?.kind === "container" && (active.value.action === "rebuild" || active.value.action === "update"));

watch(selectedKey, () => { showTargets.value = false; });

function timeSummary(step: StepDraft) {
  return props.automatic ? step.schedules.map(scheduleText).join(" · ") : "仅手动执行";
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

function changeKind(kind: string | number) {
  const step = active.value;
  if (!step || (kind !== "app" && kind !== "container" && kind !== "ikuai") || step.kind === kind) return;
  Object.assign(step, { kind, target: "", label: "" });
  if (step.action !== "start" && step.action !== "stop") step.action = "start";
}

function selectTarget(target: Target) {
  if (!active.value) return;
  Object.assign(active.value, { target: target.id, label: target.label });
  showTargets.value = false;
  void nextTick(() => panel.value?.querySelector<HTMLElement>(".workflow-target-button")?.focus({ preventScroll: true }));
}

function resolveTargets(kind: TargetKind, targets: Target[]) {
  const labels = new Map(targets.map(({ id, label }) => [id, label]));
  for (const step of steps.value) {
    if (step.kind === kind) step.label = labels.get(step.target) ?? step.label;
  }
}

function reuseTime() {
  if (active.value && previous.value) active.value.schedules = previous.value.schedules.map(copySchedule);
}

async function revealIssue(issue: DraftIssue) {
  selectedKey.value = issue.step;
  await nextTick();
  if (issue.field === "target") showTargets.value = true;
  await nextTick();
  const field = panel.value?.querySelector<HTMLElement>(
    issue.field === "target" ? ".picker input" : ".workflow-invalid input, .workflow-invalid .ant-select",
  );
  (field ?? panel.value)?.scrollIntoView({ block: "nearest" });
  field?.focus({ preventScroll: true });
}

defineExpose({ revealIssue });
</script>

<template>
  <div class="workflow-grid">
    <section class="workflow-section" aria-label="子任务清单">
      <div class="field-head">
        <h2><OrderedListOutlined aria-hidden="true" /> 子任务</h2>
        <a-button size="small" :disabled="steps.length >= 16" @click="emit('add')">
          <template #icon><PlusOutlined aria-hidden="true" /></template>添加子任务
        </a-button>
      </div>
      <ol class="workflow-step-list" aria-label="子任务顺序">
        <li v-for="(step, index) in steps" :key="step.key" class="workflow-step"
          :class="{ 'workflow-step-active': step.key === selectedKey, 'workflow-invalid': step.key === issue?.step }">
          <button type="button" class="workflow-step-select" :aria-pressed="step.key === selectedKey"
            @click="selectedKey = step.key">
            <span class="workflow-number">{{ index + 1 }}</span>
            <span class="workflow-step-caption">
              <strong><component :is="icons[step.action]" aria-hidden="true" /> {{ operationName(step) }}
                <span v-if="step.target">{{ step.label || step.target }}</span>
              </strong>
              <small>{{ timeSummary(step) }}</small>
              <small v-if="!step.enabled">已停用</small>
              <small v-else-if="step.kind === 'container' && (step.action === 'rebuild' || step.action === 'update')"
                class="workflow-error">等待重建支持</small>
              <small v-if="!step.target" class="workflow-error">未选择目标</small>
            </span>
          </button>
          <div class="workflow-step-controls">
            <a-switch v-model:checked="step.enabled" size="small" :aria-label="'启用子任务 ' + (index + 1)" />
            <a-button type="text" size="small" :disabled="index === 0" :aria-label="'上移子任务 ' + (index + 1)"
              @click="move(index, -1)"><template #icon><ArrowUpOutlined aria-hidden="true" /></template></a-button>
            <a-button type="text" size="small" :disabled="index === steps.length - 1" :aria-label="'下移子任务 ' + (index + 1)"
              @click="move(index, 1)"><template #icon><ArrowDownOutlined aria-hidden="true" /></template></a-button>
            <a-button type="text" size="small" danger :disabled="steps.length === 1" :aria-label="'删除子任务 ' + (index + 1)"
              @click="remove(index)"><template #icon><DeleteOutlined aria-hidden="true" /></template></a-button>
          </div>
        </li>
      </ol>
      <p v-if="steps.length > 1" class="workflow-hint">同一时间的子任务从上到下执行，失败后跳过后续动作。</p>
    </section>

    <section v-if="active" ref="panel" class="workflow-section workflow-detail" aria-label="子任务设置">
      <div class="field-head">
        <h2>子任务 {{ activeIndex + 1 }}</h2>
      </div>
      <div class="workflow-input">
        <h3>目标</h3>
        <a-button class="workflow-target-button" :danger="activeIssue?.field === 'target'"
          :aria-expanded="showTargets" @click="showTargets = !showTargets">
          <span>{{ active.target ? (active.label || active.target) : '选择目标' }}</span>
          <small v-if="active.target">{{ kindNames[active.kind] }}</small>
          <DownOutlined aria-hidden="true" />
        </a-button>
        <small v-if="activeIssue?.field === 'target'" class="workflow-error">请选择目标</small>
        <div v-show="showTargets" class="workflow-input workflow-target-panel">
          <a-segmented block :value="active.kind" :options="targetKinds" aria-label="目标类型" @change="changeKind" />
          <TargetPicker :kind="active.kind" :target="active.target" @select="selectTarget" @loaded="resolveTargets" />
        </div>
      </div>
      <div class="workflow-input">
        <h3>动作</h3>
        <a-radio-group v-model:value="active.action" button-style="solid">
          <a-radio-button v-if="usesOldRebuild" :value="active.action" disabled>{{ operationName(active) }}</a-radio-button>
          <a-radio-button v-for="action in actions" :key="action" :value="action">
            {{ operationName({ kind: active.kind, action }) }}
          </a-radio-button>
        </a-radio-group>
        <small v-if="usesOldRebuild" class="workflow-hint">
          飞牛授权接口暂不支持此重建动作。可停用这条子任务，或改为飞牛已支持的动作。
        </small>
      </div>
      <template v-if="automatic">
        <ScheduleEditor :key="active.key" v-model="active.schedules" :invalid-index="activeIssue?.schedule">
          <a-button v-if="canReuseTime" type="link" size="small" class="workflow-add-schedule" @click="reuseTime">
            沿用上一条的时间
          </a-button>
        </ScheduleEditor>
      </template>
    </section>
  </div>
</template>
