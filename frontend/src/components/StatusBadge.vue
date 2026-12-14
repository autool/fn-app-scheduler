<script setup lang="ts">
import { computed } from "vue";
import { CaretRightFilled, StopFilled, CloseCircleFilled, ClockCircleOutlined, CheckCircleFilled, QuestionCircleOutlined } from "@antdv-next/icons";
import { operationName, runStatus, type Run, type StepResult, type PlanStep } from "../domain/plan";

const props = defineProps<{ run?: Run | StepResult; step?: PlanStep; state?: string }>();
const states = {
  running: ["on", "已启动"], enabled: ["on", "已启用"],
  stopped: ["off", "已停止"], exited: ["off", "已停止"], disabled: ["off", "已停用"],
  paused: ["off", "已暂停"], starting: ["pending", "启动中"], stopping: ["pending", "停止中"],
  restarting: ["pending", "重启中"], created: ["neutral", "已创建"], removing: ["pending", "移除中"],
  dead: ["error", "异常退出"], error: ["error", "异常"], nostart: ["neutral", "无需启动"],
  loading: ["pending", "读取中"], missing: ["neutral", "未找到"], unknown: ["neutral", "未知"]
} as const;
const icons = { on: CaretRightFilled, off: StopFilled, error: CloseCircleFilled, pending: ClockCircleOutlined,
  complete: CheckCircleFilled, neutral: QuestionCircleOutlined };
const actionTone = (action: string) => action === "start" ? "on" : action === "stop" ? "off" : "complete";
const badge = computed(() => {
  const { run, step, state } = props;
  if (run) {
    const tone = run.state === "success" ? ("results" in run && run.results.length > 1 ? "complete" : actionTone(run.action))
      : run.state === "failure" ? "error" : run.state === "queued" || run.state === "running" ? "pending" : "neutral";
    return [tone, runStatus(run)] as const;
  }
  if (step) return [step.action === "start" || step.action === "stop" ? actionTone(step.action) : "pending", operationName(step)] as const;
  return state && Object.hasOwn(states, state) ? states[state as keyof typeof states] : states.unknown;
});
</script>

<template>
  <span class="status-badge" :class="'status-' + badge[0]">
    <component :is="icons[badge[0]]" aria-hidden="true" />{{ badge[1] }}
  </span>
</template>
