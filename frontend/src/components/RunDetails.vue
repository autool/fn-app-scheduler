<script setup lang="ts">
import StatusBadge from "../components/StatusBadge.vue";
import { computed, watch } from "vue";
import { operationName, elapsedLabel, formatTime, kindNames, runMode, savedName,
  type Run, type StepResult } from "../domain/plan";
import { useTargetDirectory } from "../composables/targetDirectory";

const props = defineProps<{ detail: Run | null }>();
const emit = defineEmits<{ close: [] }>();
const detailsOpen = computed({ get: () => props.detail !== null, set: (value: boolean) => { if (!value) emit("close"); } });
const { prepare, targetName } = useTargetDirectory();
const steps = computed<StepResult[]>(() => {
  const run = props.detail;
  if (!run) return [];
  return run.results.length ? run.results : [{ kind: run.kind, target: run.target, action: run.action,
    state: run.state, message: run.message, started_at: run.started_at, finished_at: run.finished_at, elapsed_ms: run.elapsed_ms }];
});
const summary = computed(() => {
  const done = steps.value.filter((step) => step.state === "success").length;
  const failed = steps.value.filter((step) => step.state === "failure").length;
  const skipped = steps.value.filter((step) => step.state === "skipped").length;
  return [steps.value.length + " 项", done + " 成功", failed ? failed + " 失败" : "", skipped ? skipped + " 跳过" : ""]
    .filter(Boolean).join(" · ");
});
const timestamp = (value?: string | null) => value ? formatTime(value, true) : "—";
const failureReason = (step: StepResult) => {
  const message = step.message.trim();
  if (/rpcbroker.*permission denied/i.test(message)) {
    return "飞牛应用中心拒绝本机包账号，请在设置中授权应用中心";
  }
  return message.split("\n").at(-1) || "命令执行失败";
};
watch(steps, (items) => { void prepare(items); }, { immediate: true });
</script>

<template>
<a-modal v-model:open="detailsOpen" title="执行详情" :footer="null" :width="720" destroy-on-hidden>
  <div v-if="detail" class="run-details">
    <div class="run-heading">
      <div>
        <h3>{{ savedName(detail) }}</h3>
        <small class="workflow-hint">记录 #{{ detail.id }} · {{ runMode(detail) }} · {{ summary }}</small>
      </div>
      <StatusBadge :run="detail" />
    </div>
    <dl class="run-facts">
      <div><dt>排队时间</dt><dd>{{ timestamp(detail.queued) }}</dd></div>
      <div><dt>开始时间</dt><dd>{{ timestamp(detail.started_at) }}</dd></div>
      <div><dt>结束时间</dt><dd>{{ timestamp(detail.finished_at) }}</dd></div>
      <div><dt>总耗时</dt><dd>{{ elapsedLabel(detail.elapsed_ms) }}</dd></div>
      <div v-if="detail.slot && !detail.slot.startsWith('boot:')"><dt>计划时间</dt><dd>{{ detail.slot }}</dd></div>
    </dl>
    <a-alert v-if="detail.message && (detail.state === 'unknown' || detail.state === 'skipped')"
      :message="detail.message" type="warning" show-icon />
    <ol class="run-step-list" aria-label="子任务执行结果">
      <li v-for="(step, index) in steps" :key="index" class="run-step">
        <div class="run-heading">
          <div>
            <strong>{{ operationName(step) }} {{ targetName(step) }}</strong>
            <small class="run-target-id">{{ kindNames[step.kind] }}<template v-if="step.kind !== 'ikuai' && targetName(step) !== step.target"> · {{ step.target }}</template></small>
          </div>
          <StatusBadge :run="step" />
        </div>
        <dl v-if="step.started_at || step.finished_at || step.exit_code != null" class="run-facts">
          <div><dt>开始</dt><dd>{{ timestamp(step.started_at) }}</dd></div>
          <div><dt>结束</dt><dd>{{ timestamp(step.finished_at) }}</dd></div>
          <div><dt>耗时</dt><dd>{{ elapsedLabel(step.elapsed_ms) }}</dd></div>
          <div v-if="step.exit_code != null"><dt>退出码</dt><dd>{{ step.exit_code }}</dd></div>
        </dl>
        <p v-if="step.state === 'failure'" class="workflow-error run-reason"><strong>失败原因</strong> {{ failureReason(step) }}</p>
        <p v-else-if="step.state === 'skipped' && step.message" class="workflow-hint run-reason">{{ step.message }}</p>
        <p v-if="step.state === 'success' && step.message?.includes('未重复')" class="workflow-hint run-reason">{{ step.message }}</p>
        <details v-else-if="step.message && step.state !== 'skipped'" class="command-output">
          <summary>命令输出</summary>
          <pre>{{ step.message }}</pre>
        </details>
        <small v-else-if="step.state === 'success'" class="workflow-hint">无命令输出</small>
      </li>
    </ol>
    <div class="drawer-actions"><a-button @click="detailsOpen = false">关闭</a-button></div>
  </div>
</a-modal>
</template>
