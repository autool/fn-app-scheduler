<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { setTiming } from "../api/planner";
import { planTime, savedName, type Task, type TimingAction } from "../domain/plan";

const props = defineProps<{ pending: { task: Task; action: TimingAction } | null }>();
const emit = defineEmits<{ close: []; saved: [] }>();
const visible = computed({ get: () => Boolean(props.pending), set: (open: boolean) => { if (!open) emit("close"); } });
const busy = ref(false);
const error = ref("");
const date = ref("");
const time = ref("");
const titles = { skip: "跳过下次", undo: "撤销跳过", pause: "暂停到指定时间", resume: "解除暂停" };
watch(() => props.pending, (request) => {
  error.value = "";
  date.value = request?.task.pause_until?.slice(0, 10) ?? "";
  time.value = request?.task.pause_until?.slice(11, 16) ?? "";
});

async function confirm() {
  if (!props.pending || busy.value) return;
  const { task, action } = props.pending;
  error.value = "";
  if (action === "pause" && (!date.value || !time.value)) {
    error.value = "请填写恢复日期和时间";
    return;
  }
  busy.value = true;
  try {
    await setTiming(task.id, action, action === "pause" ? `${date.value}T${time.value}` : undefined);
    emit("saved");
  } catch (failure: unknown) {
    error.value = failure instanceof Error ? failure.message : "保存失败";
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <a-modal v-model:open="visible" :title="pending ? titles[pending.action] : ''" :confirm-loading="busy"
    :mask="{ closable: !busy }" :keyboard="!busy" :closable="!busy" ok-text="确认" cancel-text="取消" @ok="confirm">
    <template v-if="pending">
      <p>任务「{{ savedName(pending.task) }}」</p>
      <p v-if="pending.action === 'skip'">跳过 {{ planTime(pending.task.next_run) }} 的定时动作。</p>
      <div v-if="pending.action === 'pause'" class="workflow-input">
        <p>按 NAS 时间恢复定时执行。暂停期间仍可手动执行。</p>
        <div class="workflow-times">
          <label class="workflow-sr-only" for="pause-date">恢复日期</label>
          <a-date-picker id="pause-date" :value="date || null" format="YYYY-MM-DD" value-format="YYYY-MM-DD"
            @update:value="(value) => date = typeof value === 'string' ? value : ''" />
          <label class="workflow-sr-only" for="pause-time">恢复时间</label>
          <a-time-picker id="pause-time" :value="time || null" format="HH:mm" value-format="HH:mm"
            :need-confirm="false" :show-now="false" @update:value="(value) => time = typeof value === 'string' ? value : ''" />
        </div>
      </div>
      <a-alert v-if="error" :message="error" type="error" show-icon />
    </template>
  </a-modal>
</template>
