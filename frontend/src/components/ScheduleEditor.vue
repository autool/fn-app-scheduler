<script setup lang="ts">
import { CalendarOutlined, DeleteOutlined, PlusOutlined } from "@antdv-next/icons";
import { weekdays } from "../domain/plan";
import { dailySchedule, issueWithSchedule, week, type StepSchedule, type WeeklyMode } from "../domain/workflow-draft";

defineProps<{ invalidIndex?: number }>();
const schedules = defineModel<StepSchedule[]>({ required: true });
type Mode = Exclude<StepSchedule["type"], "weekly"> | WeeklyMode;
const modes: { label: string; value: Mode }[] = [
  { label: "每天", value: "daily" }, { label: "周一至周五", value: "workdays" },
  { label: "自选星期", value: "weekly" }, { label: "每月指定日期", value: "monthly" },
  { label: "指定日期", value: "once" }, { label: "固定间隔", value: "interval" },
];
const month = Array.from({ length: 31 }, (_, index) => ({ value: index + 1, label: (index + 1) + " 日" }));

function mode(schedule: StepSchedule): Mode {
  return schedule.type === "weekly" ? schedule.weeklyMode ?? "weekly" : schedule.type;
}

function changeMode(index: number, value: Mode) {
  const previous = schedules.value[index];
  const common = { origin: previous.origin, times: "times" in previous ? previous.times : [""] };
  const next: StepSchedule = value === "interval" ? { type: value, minutes: 60, origin: previous.origin }
    : value === "once" ? { ...common, type: value, date: "" }
    : value === "monthly" ? { ...common, type: value, days: [] }
    : { ...common, type: "weekly", weeklyMode: value,
      days: value === "daily" ? [...week] : value === "workdays" ? week.slice(0, 5) : [] };
  schedules.value.splice(index, 1, next);
}
</script>

<template>
  <div class="workflow-input">
    <h3><CalendarOutlined aria-hidden="true" /> 执行时间</h3>
    <section v-for="(schedule, index) in schedules" :key="index" class="workflow-rule"
      :class="{ 'workflow-invalid': invalidIndex === index }">
      <div class="workflow-rule-top">
        <a-select :value="mode(schedule)" :options="modes" :aria-label="'执行周期 ' + (index + 1)"
          @change="(value: Mode) => changeMode(index, value)" />
        <a-button v-if="schedules.length > 1" type="text" size="small" danger
          :aria-label="'移除周期 ' + (index + 1)" @click="schedules.splice(index, 1)">
          <template #icon><DeleteOutlined aria-hidden="true" /></template>
        </a-button>
      </div>
      <a-checkbox-group v-if="schedule.type === 'weekly' && mode(schedule) === 'weekly'"
        v-model:value="schedule.days" class="weekdays">
        <a-checkbox v-for="(day, dayIndex) in weekdays" :key="day" :value="dayIndex">周{{ day }}</a-checkbox>
      </a-checkbox-group>
      <a-select v-if="schedule.type === 'monthly'" v-model:value="schedule.days" mode="multiple" :options="month"
        placeholder="选择每月执行日" aria-label="每月执行日" />
      <template v-if="schedule.type === 'once'">
        <label :for="'schedule-date-' + index" class="workflow-sr-only">执行日期 {{ index + 1 }}</label>
        <a-date-picker :id="'schedule-date-' + index" :value="schedule.date || null"
          format="YYYY-MM-DD" value-format="YYYY-MM-DD"
          @update:value="(value) => schedule.date = typeof value === 'string' ? value : ''" />
      </template>
      <div v-if="schedule.type === 'interval'" class="workflow-times">
        <span>每隔</span>
        <a-input-number v-model:value="schedule.minutes" :min="1" :max="10080" :precision="0" aria-label="间隔分钟数" />
        <span>分钟</span>
      </div>
      <div v-else class="workflow-times">
        <div v-for="(_, timeIndex) in schedule.times" :key="timeIndex" class="workflow-times">
          <label :for="`schedule-time-${index}-${timeIndex}`" class="workflow-sr-only">
            执行时间 {{ index + 1 }}-{{ timeIndex + 1 }}
          </label>
          <a-time-picker :id="`schedule-time-${index}-${timeIndex}`" :value="schedule.times[timeIndex] || null"
            format="HH:mm" value-format="HH:mm"
            :need-confirm="false" :show-now="false" class="workflow-clock-input"
            @update:value="(value) => schedule.times[timeIndex] = typeof value === 'string' ? value : ''" />
          <a-button v-if="schedule.times.length > 1" type="text" size="small"
            :aria-label="'移除此时间 ' + (timeIndex + 1)" @click="schedule.times.splice(timeIndex, 1)">
            <template #icon><DeleteOutlined aria-hidden="true" /></template>
          </a-button>
        </div>
        <a-button size="small" type="link" :disabled="schedule.times.length >= 12" @click="schedule.times.push('')">
          <template #icon><PlusOutlined aria-hidden="true" /></template>添加时间
        </a-button>
      </div>
      <small v-if="invalidIndex === index" class="workflow-error">{{ issueWithSchedule(schedule) }}</small>
    </section>
    <div class="workflow-times">
      <a-button type="link" size="small" class="workflow-add-schedule" :disabled="schedules.length >= 12"
        @click="schedules.push(dailySchedule())">
        <template #icon><PlusOutlined aria-hidden="true" /></template>添加另一周期
      </a-button>
      <slot />
    </div>
  </div>
</template>
