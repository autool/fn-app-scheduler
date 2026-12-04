<script setup lang="ts">
import { reactive } from "vue";
import { CalendarOutlined, DeleteOutlined, PlusOutlined } from "@antdv-next/icons";
import { weekdays, type ScheduleTrigger } from "../domain/plan";

const rules = defineModel<ScheduleTrigger[]>({ required: true });
defineProps<{ referenced: Set<string> }>();
const emit = defineEmits<{ add: [] }>();
type Mode = ScheduleTrigger["type"] | "daily" | "workdays";
const userModes = reactive(new Map<string, Mode>());
const week = weekdays.map((_, index) => index);
const modes: { label: string; value: Mode }[] = [
  { label: "每天", value: "daily" }, { label: "周一至周五", value: "workdays" },
  { label: "自选星期", value: "weekly" }, { label: "每月指定日期", value: "monthly" },
  { label: "指定日期", value: "once" }, { label: "固定间隔", value: "interval" },
];
const month = Array.from({ length: 31 }, (_, index) => ({ value: index + 1, label: (index + 1) + " 日" }));

function mode(rule: ScheduleTrigger): Mode {
  if (rule.type !== "weekly") return rule.type;
  const chosen = userModes.get(rule.id);
  if (chosen) return chosen;
  if (rule.days.length === 7) return "daily";
  if ([...rule.days].sort().join() === "0,1,2,3,4") return "workdays";
  return "weekly";
}

function changeMode(index: number, value: Mode) {
  const rule = rules.value[index];
  userModes.set(rule.id, value);
  const common = { id: rule.id, times: "times" in rule ? rule.times : [""] };
  const replacement: ScheduleTrigger = value === "interval" ? { id: rule.id, type: value, minutes: 60 }
    : value === "once" ? { ...common, type: value, date: "" }
    : value === "monthly" ? { ...common, type: value, days: [] }
    : { ...common, type: "weekly", days: value === "daily" ? [...week] : value === "workdays" ? week.slice(0, 5) : [] };
  rules.value.splice(index, 1, replacement);
}
</script>

<template>
  <section class="workflow-section" aria-label="执行时间设置">
    <div class="field-head">
      <h2><CalendarOutlined aria-hidden="true" /> 执行时间</h2>
      <a-button size="small" :disabled="rules.length >= 12" @click="emit('add')">
        <template #icon><PlusOutlined aria-hidden="true" /></template>添加规则
      </a-button>
    </div>
    <p v-if="!rules.length" class="workflow-hint">仅手动执行</p>
    <div v-for="(rule, index) in rules" :key="rule.id" class="workflow-rule">
      <div class="workflow-rule-head">
        <span class="workflow-number">{{ index + 1 }}</span>
        <a-select :value="mode(rule)" :options="modes" :aria-label="'执行周期 ' + (index + 1)"
          @change="(value: Mode) => changeMode(index, value)" />
        <a-button type="text" danger :aria-label="'删除规则 ' + (index + 1)"
          :disabled="referenced.has(rule.id)" :title="referenced.has(rule.id) ? '先解除子任务绑定' : '删除规则'"
          @click="rules.splice(index, 1)">
          <template #icon><DeleteOutlined aria-hidden="true" /></template>
        </a-button>
      </div>
      <a-checkbox-group v-if="rule.type === 'weekly' && mode(rule) === 'weekly'" v-model:value="rule.days" class="weekdays">
        <a-checkbox v-for="(day, dayIndex) in weekdays" :key="day" :value="dayIndex">周{{ day }}</a-checkbox>
      </a-checkbox-group>
      <a-select v-if="rule.type === 'monthly'" v-model:value="rule.days" mode="multiple" :options="month"
        placeholder="选择每月执行日" aria-label="每月执行日" class="workflow-wide" />
      <a-input v-if="rule.type === 'once'" v-model:value="rule.date" type="date" aria-label="执行日期" />
      <div v-if="rule.type === 'interval'" class="workflow-inline">
        <span>每隔</span>
        <a-input-number :value="rule.minutes" :min="1" :max="10080" :precision="0" aria-label="间隔分钟数"
          @change="(value: number | null) => rule.minutes = value ?? 0" />
        <span>分钟</span>
      </div>
      <div v-else class="workflow-times">
        <div v-for="(_, timeIndex) in rule.times" :key="timeIndex" class="workflow-time">
          <a-input v-model:value="rule.times[timeIndex]" type="time"
            :aria-label="'执行时间 ' + (index + 1) + '-' + (timeIndex + 1)" />
          <a-button v-if="rule.times.length > 1" type="text" :aria-label="'移除此时间 ' + (timeIndex + 1)"
            @click="rule.times.splice(timeIndex, 1)"><template #icon><DeleteOutlined aria-hidden="true" /></template></a-button>
        </div>
        <a-button size="small" type="link" :disabled="rule.times.length >= 12" @click="rule.times.push('')">
          <template #icon><PlusOutlined aria-hidden="true" /></template>添加时间
        </a-button>
      </div>
    </div>
  </section>
</template>
