<script setup lang="ts">
import { computed, ref, watch } from "vue";
import TargetStates from "../components/TargetStates.vue";
import { useTargetStates } from "../composables/useTargetStates";
import { ReloadOutlined, SearchOutlined } from "@antdv-next/icons";
import PlanActions from "../components/PlanActions.vue";
import { operationName, kindNames, matchesQuery, planTime, formatTime, savedName,
  scheduleSummary, type Task, type TaskAction, type TimingAction } from "../domain/plan";

const props = defineProps<{ tasks: Task[]; active: boolean; latestRun: string; ready: boolean; mobile: boolean; changing: Set<number> }>();
const { currentTargets, refresh, error, loading } = useTargetStates(props);
const emit = defineEmits<{
  edit: [task: Task];
  action: [task: Task, action: TaskAction];
  toggle: [task: Task, value: boolean];
  copy: [task: Task];
  timing: [task: Task, action: TimingAction];
}>();
const pageSize = 12;
const planPage = ref(1);
const search = ref("");
const filter = ref<"all" | "enabled" | "paused">("all");
function setFilter(value: string | number) {
  if (value === "all" || value === "enabled" || value === "paused") filter.value = value;
}
const filters = computed(() => {
  const enabled = props.tasks.filter((task) => task.enabled && !task.blocked).length;
  return [
    { value: "all", label: "全部 " + props.tasks.length },
    { value: "enabled", label: "已启用 " + enabled },
    { value: "paused", label: "未启用 " + (props.tasks.length - enabled) }
  ];
});
const filteredTasks = computed(() => props.tasks.filter((task) =>
  (filter.value === "all" || (task.enabled && !task.blocked) === (filter.value === "enabled")) &&
  matchesQuery(search.value, savedName(task), ...task.steps.map((step) => step.target))));
const visiblePlans = computed(() => filteredTasks.value.slice((planPage.value - 1) * pageSize, planPage.value * pageSize));

watch([filter, search], () => { planPage.value = 1; });
watch(() => filteredTasks.value.length, (count) => {
  planPage.value = Math.min(planPage.value, Math.max(1, Math.ceil(count / pageSize)));
});
const taskColumns = [
  { title: "序号", key: "number", width: 57 },
  { title: "任务", key: "name" },
  { title: "当前状态", key: "current", width: 109 },
  { title: "计划", key: "schedule", width: "var(--plans-rule-width, 114px)" },
  { title: "上次执行", key: "last", width: "var(--plans-time-width, 108px)" },
  { title: "下次执行", key: "next", width: "var(--plans-time-width, 108px)" },
  { title: "启用计划", key: "state", width: 80 },
  { title: "操作", key: "actions", width: 190 }
];
const pagination = (current: number) => ({ current, pageSize, showSizeChanger: false, hideOnSinglePage: true });
const targetSummary = (task: Task) => task.steps.length === 1
  ? task.kind === "ikuai" ? operationName(task) + " " + kindNames[task.kind]
    : operationName(task) + " " + kindNames[task.kind] + " · " + task.target
  : task.steps.length + " 个子任务";
const timing = (task: Task) => [
  task.pause_until ? "暂停至 " + planTime(task.pause_until) : "",
  task.skip_slot ? "跳过 " + planTime(task.skip_slot) : "",
].filter(Boolean).join(" · ");
</script>

<template>
<section aria-labelledby="page-title">
  <a-card class="table-card plans-table" variant="borderless" :styles="{ body: { padding: 0 } }">
    <div class="table-tools">
      <a-segmented :value="filter" @change="setFilter" :options="filters" aria-label="状态" />
      <div class="plan-filter-tools">
        <a-button :loading="loading" :disabled="!ready || !tasks.length" @click="refresh" title="每 30 秒自动刷新">
          <template #icon><ReloadOutlined aria-hidden="true" /></template>刷新状态
        </a-button>
        <a-input v-model:value="search" allow-clear class="task-search" aria-label="搜索任务" placeholder="搜索任务或目标">
          <template #prefix><SearchOutlined /></template>
        </a-input>
      </div>
    </div>
    <p class="status-notice" role="status" v-if="error">{{ error }}</p>
    <a-table v-if="!mobile" :columns="taskColumns" :data-source="filteredTasks" :pagination="pagination(planPage)" row-key="id"
      :scroll="{ x: 920 }" size="middle" @change="(value) => planPage = value.current ?? 1">
      <template #emptyText>
        <a-empty :description="tasks.length ? '没有匹配的任务' : '还没有任务'" />
      </template>
      <template #bodyCell="{ column, record, index }">
        <template v-if="column.key === 'number'">{{ (planPage - 1) * pageSize + index + 1 }}</template>
        <template v-else-if="column.key === 'name'">
          <strong class="record-name">{{ savedName(record) }}</strong>
          <small class="sub target-id">{{ targetSummary(record) }}</small>
          <small v-if="record.block_reason" class="sub">{{ record.block_reason }}</small>
        </template>
        <TargetStates v-else-if="column.key === 'current'" :targets="currentTargets(record)" />
        <template v-else-if="column.key === 'schedule'">
          <span class="time">{{ scheduleSummary(record)[0] }}</span>
          <small v-if="scheduleSummary(record)[1]" class="sub">{{ scheduleSummary(record)[1] }}</small>
        </template>
        <time v-else-if="column.key === 'last'" class="time" :datetime="record.last_run || undefined"
          :title="record.last_run ? formatTime(record.last_run) : undefined">{{ planTime(record.last_run) }}</time>
        <template v-else-if="column.key === 'next'">
          <time class="time" :datetime="record.next_run || undefined"
            :title="record.next_run ? formatTime(record.next_run) : undefined">{{ planTime(record.next_run) }}</time>
          <small v-if="timing(record)" class="sub">{{ timing(record) }}</small>
        </template>
        <template v-else-if="column.key === 'state'">
          <a-tag v-if="record.blocked" :title="record.block_reason">已暂停</a-tag>
          <a-switch v-else size="small" :checked="record.enabled" :loading="changing.has(record.id)" :disabled="!ready"
            :aria-label="'启用 ' + savedName(record)" @change="(value) => emit('toggle', record, Boolean(value))" />
        </template>
        <PlanActions v-else-if="column.key === 'actions'" :task="record" @edit="emit('edit', record)"
          @action="(action) => emit('action', record, action)" @copy="emit('copy', record)"
          @timing="(action) => emit('timing', record, action)" />
      </template>
    </a-table>
    <div v-else class="tile-list">
      <a-empty v-if="!visiblePlans.length" :description="tasks.length ? '没有匹配的任务' : '还没有任务'" />
      <article v-for="(record, index) in visiblePlans" :key="record.id" class="tile">
        <div class="tile-heading">
          <span class="tile-number">{{ (planPage - 1) * pageSize + index + 1 }}</span>
          <strong class="record-name">{{ savedName(record) }}</strong>
          <a-tag v-if="record.blocked" :title="record.block_reason">已暂停</a-tag>
          <a-switch v-else size="small" :checked="record.enabled" :loading="changing.has(record.id)" :disabled="!ready"
            :aria-label="'启用 ' + savedName(record)" @change="(value) => emit('toggle', record, Boolean(value))" />
        </div>
        <div class="mobile-current"><small>当前状态</small><TargetStates :targets="currentTargets(record)" /></div>
        <p class="tile-target">{{ targetSummary(record) }}</p>
        <p v-if="record.block_reason" class="tile-line">{{ record.block_reason }}</p>
        <p class="tile-line">{{ scheduleSummary(record).filter(Boolean).join(" · ") }}</p>
        <div class="tile-times">
          <span>上次执行 {{ planTime(record.last_run) }}</span>
          <span>下次执行 {{ planTime(record.next_run) }}</span>
        </div>
        <p v-if="timing(record)" class="tile-line">{{ timing(record) }}</p>
        <PlanActions :task="record" @edit="emit('edit', record)" @action="(action) => emit('action', record, action)"
          @copy="emit('copy', record)" @timing="(action) => emit('timing', record, action)" />
      </article>
      <a-pagination v-if="filteredTasks.length > pageSize" v-model:current="planPage"
        :page-size="pageSize" :total="filteredTasks.length" size="small" :show-size-changer="false" />
    </div>
  </a-card>
</section>
</template>
