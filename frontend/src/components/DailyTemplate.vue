<script setup lang="ts">
import { nextTick, ref } from "vue";
import { DownOutlined, PlayCircleOutlined, StopOutlined } from "@antdv-next/icons";
import { kindNames, type Target, type TargetKind } from "../domain/plan";
import type { DailyTemplateDraft, DraftIssue } from "../domain/workflow-draft";
import TargetPicker from "./TargetPicker.vue";

defineProps<{ issue?: DraftIssue }>();
const draft = defineModel<DailyTemplateDraft>({ required: true });
const showTargets = ref(false);
const fields = [
  { key: "start", label: "每天启动", icon: PlayCircleOutlined },
  { key: "stop", label: "每天停止", icon: StopOutlined },
] as const;
const kinds = [{ value: "app", label: kindNames.app }, { value: "container", label: kindNames.container }];
const panel = ref<HTMLElement | null>(null);

function changeKind(kind: string | number) {
  if (kind !== draft.value.kind && (kind === "app" || kind === "container")) {
    Object.assign(draft.value, { kind, target: "", label: "" });
  }
}

function choose(target: Target) {
  Object.assign(draft.value, { target: target.id, label: target.label });
  showTargets.value = false;
  void nextTick(() => panel.value?.querySelector<HTMLElement>(".workflow-target-button")?.focus({ preventScroll: true }));
}

function resolve(kind: TargetKind, items: Target[]) {
  if (kind !== draft.value.kind) return;
  const target = items.find(({ id }) => id === draft.value.target);
  if (target) draft.value.label = target.label;
}

async function revealIssue(issue: DraftIssue) {
  if (issue.field === "target") showTargets.value = true;
  await nextTick();
  const selector = issue.field === "target" ? ".picker input" : "#template-time-" + fields[issue.step - 1].key;
  const input = panel.value?.querySelector<HTMLElement>(selector);
  input?.scrollIntoView({ block: "nearest" });
  input?.focus({ preventScroll: true });
}

defineExpose({ revealIssue });
</script>

<template>
  <section ref="panel" class="workflow-section daily-template" aria-label="每天启停">
    <div class="workflow-input">
      <h3>应用或容器</h3>
      <a-button class="workflow-target-button" :danger="issue?.field === 'target'"
        :aria-expanded="showTargets" @click="showTargets = !showTargets">
        <span>{{ draft.label || '选择应用或容器' }}</span>
        <small v-if="draft.target">{{ kindNames[draft.kind] }}</small>
        <DownOutlined aria-hidden="true" />
      </a-button>
      <div v-if="showTargets" class="workflow-input workflow-target-panel">
        <a-segmented block :value="draft.kind" :options="kinds" aria-label="目标类型" @change="changeKind" />
        <TargetPicker :kind="draft.kind" :target="draft.target" @select="choose" @loaded="resolve" />
      </div>
    </div>
    <div class="template-times">
      <div v-for="(field, index) in fields" :key="field.key" class="workflow-input">
        <label :for="'template-time-' + field.key">
          <component :is="field.icon" aria-hidden="true" /> {{ field.label }}
        </label>
        <a-time-picker :id="'template-time-' + field.key" :value="draft[field.key] || null"
          format="HH:mm" value-format="HH:mm" :need-confirm="false" :show-now="false"
          :status="issue?.field === 'schedule' && issue.step === index + 1 ? 'error' : undefined"
          @update:value="(value) => draft[field.key] = typeof value === 'string' ? value : ''" />
      </div>
    </div>
  </section>
</template>
