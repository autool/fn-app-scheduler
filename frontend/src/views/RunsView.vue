<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { EyeOutlined } from "@antdv-next/icons";
import { formatTime, kindNames, runMode, runStatus, savedName, stateColors, type Run } from "../domain/plan";
import { useTargetDirectory } from "../composables/targetDirectory";

const props = defineProps<{ runs: Run[]; mobile: boolean }>();
const emit = defineEmits<{ details: [run: Run] }>();
const pageSize = 12;
const { prepare, targetName } = useTargetDirectory();
const runPage = ref(1);
const visibleRuns = computed(() => props.runs.slice((runPage.value - 1) * pageSize, runPage.value * pageSize));
watch(visibleRuns, (records) => { void prepare(records); }, { immediate: true });
const pagination = (current: number) => ({ current, pageSize, showSizeChanger: false, hideOnSinglePage: true });
const runColumns = [
  { title: "序号", key: "number", width: 62 },
  { title: "时间", key: "time", width: "var(--runs-time-width, 152px)" },
  { title: "任务", key: "name" },
  { title: "目标", key: "target", width: "var(--runs-target-width, 155px)" },
  { title: "方式", key: "mode", width: 72 },
  { title: "结果", key: "state", width: 102 },
  { title: "操作", key: "actions", width: 86 }
];
</script>

<template>
<section aria-labelledby="page-title">
  <a-card class="table-card runs-table" variant="borderless" :styles="{ body: { padding: 0 } }">
    <a-table v-if="!mobile" :columns="runColumns" :data-source="runs" :pagination="pagination(runPage)" row-key="id"
      :scroll="{ x: 720 }" size="middle" @change="(value) => runPage = value.current ?? 1">
      <template #emptyText><a-empty description="还没有执行记录" /></template>
      <template #bodyCell="{ column, record, index }">
        <template v-if="column.key === 'number'">{{ (runPage - 1) * pageSize + index + 1 }}</template>
        <time v-else-if="column.key === 'time'" class="time" :datetime="record.queued" :title="formatTime(record.queued, true)">
          {{ formatTime(record.queued) }}
        </time>
        <strong v-else-if="column.key === 'name'" class="record-name">{{ savedName(record) }}</strong>
        <template v-else-if="column.key === 'target'">
          <span v-if="record.results.length > 1">{{ record.results.length }} 个子任务</span>
          <template v-else>
            <span class="target-id" :title="record.target">{{ targetName(record) }}</span>
            <small class="sub">{{ kindNames[record.kind] }}</small>
          </template>
        </template>
        <template v-else-if="column.key === 'mode'">{{ runMode(record) }}</template>
        <a-tag v-else-if="column.key === 'state'" :color="stateColors[record.state]">{{ runStatus(record) }}</a-tag>
        <a-button v-else-if="column.key === 'actions'" size="small" type="link" aria-label="详情" @click="emit('details', record)">
          <template #icon><EyeOutlined aria-hidden="true" /></template>详情
        </a-button>
      </template>
    </a-table>
    <div v-else class="tile-list">
      <a-empty v-if="!visibleRuns.length" description="还没有执行记录" />
      <article v-for="(record, index) in visibleRuns" :key="record.id" class="tile">
        <div class="tile-heading">
          <span class="tile-number">{{ (runPage - 1) * pageSize + index + 1 }}</span>
          <strong class="record-name">{{ savedName(record) }}</strong>
          <a-tag :color="stateColors[record.state]">{{ runStatus(record) }}</a-tag>
        </div>
        <p class="tile-target">{{ record.results.length > 1 ? record.results.length + " 个子任务"
          : kindNames[record.kind] + " · " + targetName(record) }}</p>
        <div class="tile-line tile-bottom">
          <time :datetime="record.queued">{{ formatTime(record.queued) }} · {{ runMode(record) }}</time>
          <a-button size="small" type="link" aria-label="详情" @click="emit('details', record)">
            <template #icon><EyeOutlined aria-hidden="true" /></template>详情
          </a-button>
        </div>
      </article>
      <a-pagination v-if="runs.length > pageSize" v-model:current="runPage"
        :page-size="pageSize" :total="runs.length" size="small" :show-size-changer="false" />
    </div>
  </a-card>
</section>
</template>
