<script setup lang="ts">
import { computed, reactive } from "vue";
import { CalendarOutlined, DeleteOutlined, EditOutlined, PlusOutlined } from "@antdv-next/icons";
import { ruleLabel, weekdays } from "../domain/plan";
import type { TriggerDraft } from "../domain/workflow-draft";

const rules = defineModel<TriggerDraft[]>({ required: true });
const selectedId = defineModel<string>("selectedId", { required: true });
const props = defineProps<{ referenced: Set<string>; newTimeId: () => string }>();
const emit = defineEmits<{ add: [] }>();
type Mode = TriggerDraft["type"] | "daily" | "workdays";
const userModes = reactive(new Map<string, Mode>());
const week = weekdays.map((_, index) => index);
const modes: { label: string; value: Mode }[] = [
  { label: "每天", value: "daily" }, { label: "周一至周五", value: "workdays" },
  { label: "自选星期", value: "weekly" }, { label: "每月指定日期", value: "monthly" },
  { label: "指定日期", value: "once" }, { label: "固定间隔", value: "interval" },
];
const month = Array.from({ length: 31 }, (_, index) => ({ value: index + 1, label: (index + 1) + " 日" }));
const activeIndex = computed(() => rules.value.findIndex((rule) => rule.id === selectedId.value));
const active = computed(() => rules.value[activeIndex.value]);
const availableModes = computed(() => {
  const rule = active.value;
  if (!rule || !("times" in rule) || !rule.time_ids.some((id) => props.referenced.has(id))) return modes;
  return modes.map((item) => ({ ...item, disabled: item.value === "interval" }));
});

function mode(rule: TriggerDraft): Mode {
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
  const common = { id: rule.id, times: "times" in rule ? rule.times : [""],
    time_ids: "times" in rule ? rule.time_ids : [props.newTimeId()] };
  const replacement: TriggerDraft = value === "interval" ? { id: rule.id, type: value, minutes: 60 }
    : value === "once" ? { ...common, type: value, date: "" }
    : value === "monthly" ? { ...common, type: value, days: [] }
    : { ...common, type: "weekly", days: value === "daily" ? [...week] : value === "workdays" ? week.slice(0, 5) : [] };
  rules.value.splice(index, 1, replacement);
}

function ruleInUse(rule: TriggerDraft) {
  return props.referenced.has(rule.id) || ("times" in rule && rule.time_ids.some((id) => props.referenced.has(id)));
}

function removeRule(index: number) {
  const [removed] = rules.value.splice(index, 1);
  userModes.delete(removed.id);
  if (selectedId.value === removed.id) selectedId.value = rules.value[Math.min(index, rules.value.length - 1)]?.id ?? "";
}

function addTime() {
  const rule = active.value;
  if (!rule || !("times" in rule)) return;
  rule.times.push("");
  rule.time_ids.push(props.newTimeId());
}

function removeTime(index: number) {
  const rule = active.value;
  if (!rule || !("times" in rule)) return;
  rule.times.splice(index, 1);
  rule.time_ids.splice(index, 1);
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
    <ol v-if="rules.length" class="workflow-step-list" aria-label="执行规则">
      <li v-for="(rule, index) in rules" :key="rule.id" class="workflow-step"
        :class="{ 'workflow-step-active': rule.id === selectedId }">
        <button type="button" class="workflow-step-select" :aria-pressed="rule.id === selectedId"
          :aria-label="'编辑规则 ' + (index + 1)" @click="selectedId = rule.id">
          <span class="workflow-number">{{ index + 1 }}</span>
          <span class="workflow-step-caption">
            <strong>{{ ruleLabel(rule) }}</strong>
            <small v-if="'times' in rule">{{ rule.times.filter(Boolean).join('、') || '待填写时间' }}</small>
          </span>
          <EditOutlined class="workflow-rule-edit" aria-hidden="true" />
        </button>
        <a-button type="text" size="small" danger :aria-label="'删除规则 ' + (index + 1)"
          :disabled="ruleInUse(rule)" :title="ruleInUse(rule) ? '先解除子任务绑定' : '删除规则'"
          @click="removeRule(index)">
          <template #icon><DeleteOutlined aria-hidden="true" /></template>
        </a-button>
      </li>
    </ol>
    <div v-if="active" class="workflow-rule">
      <div class="workflow-input workflow-rule-head">
        <label>执行周期</label>
        <a-select :value="mode(active)" :options="availableModes" :aria-label="'执行周期 ' + (activeIndex + 1)"
          @change="(value: Mode) => changeMode(activeIndex, value)" />
      </div>
      <a-checkbox-group v-if="active.type === 'weekly' && mode(active) === 'weekly'"
        v-model:value="active.days" class="weekdays">
        <a-checkbox v-for="(day, dayIndex) in weekdays" :key="day" :value="dayIndex">周{{ day }}</a-checkbox>
      </a-checkbox-group>
      <a-select v-if="active.type === 'monthly'" v-model:value="active.days" mode="multiple" :options="month"
        placeholder="选择每月执行日" aria-label="每月执行日" class="workflow-wide" />
      <a-input v-if="active.type === 'once'" v-model:value="active.date" type="date" aria-label="执行日期" />
      <div v-if="active.type === 'interval'" class="workflow-inline">
        <span>每隔</span>
        <a-input-number v-model:value="active.minutes" :min="1" :max="10080" :precision="0" aria-label="间隔分钟数" />
        <span>分钟</span>
      </div>
      <div v-else class="workflow-times">
        <div v-for="(timeId, timeIndex) in active.time_ids" :key="timeId" class="workflow-time">
          <a-input v-model:value="active.times[timeIndex]" type="time"
            :aria-label="'执行时间 ' + (activeIndex + 1) + '-' + (timeIndex + 1)" />
          <a-button v-if="active.times.length > 1" type="text" :aria-label="'移除此时间 ' + (timeIndex + 1)"
            :disabled="referenced.has(timeId)" :title="referenced.has(timeId) ? '先解除子任务绑定' : '移除时间'"
            @click="removeTime(timeIndex)"><template #icon><DeleteOutlined aria-hidden="true" /></template></a-button>
        </div>
        <a-button size="small" type="link" :disabled="active.times.length >= 12" @click="addTime">
          <template #icon><PlusOutlined aria-hidden="true" /></template>添加时间
        </a-button>
      </div>
    </div>
  </section>
</template>
