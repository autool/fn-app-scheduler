<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { LeftOutlined, ReloadOutlined, RightOutlined } from "@antdv-next/icons";
import { getPreview } from "../api/planner";
import { useTargetDirectory } from "../composables/targetDirectory";
import { actionNames, planTime, type PreviewEntry, type PreviewPage } from "../domain/plan";

const data = ref<PreviewPage | null>(null);
const anchors = ref<(string | undefined)[]>([undefined]);
const loading = ref(false);
const error = ref("");
const conflicts = computed(() => data.value?.events.some((entry) => entry.conflicts.length));
const { prepare, targetName } = useTargetDirectory();
const columns = [
  { title: "序号", key: "number", width: 58 },
  { title: "执行时间", key: "time", width: 120 },
  { title: "计划", dataIndex: "name", key: "name" },
  { title: "子任务", key: "steps" },
];
const rowKey = (row: PreviewEntry) => row.at + ":" + row.id;

function conflictingNames(row: PreviewEntry) {
  return [...new Set(row.steps.filter((step) => row.conflicts.includes(step.target)).map(targetName))].join("、");
}

async function load(direction: "refresh" | "next" | "back") {
  if (loading.value) return;
  const next = data.value?.next;
  if (direction === "next" && !next || direction === "back" && anchors.value.length < 2) return;
  const previous = anchors.value;
  const cursors = direction === "refresh" ? [undefined]
    : direction === "next" ? [...previous, next ?? undefined] : previous.slice(0, -1);
  loading.value = true;
  error.value = "";
  try {
    const result = await getPreview(direction === "refresh" ? undefined : data.value?.start, cursors.at(-1));
    await prepare(result.events.flatMap((entry) => entry.steps), direction === "refresh");
    data.value = result;
    anchors.value = cursors;
  } catch (failure: unknown) {
    error.value = failure instanceof Error ? failure.message : "读取执行预览失败";
  } finally {
    loading.value = false;
  }
}

onMounted(() => { void load("refresh"); });
</script>

<template>
  <section aria-labelledby="page-title">
    <div class="preview-toolbar">
      <span v-if="data" class="workflow-hint">NAS 时间 {{ planTime(data.start) }} 至 {{ planTime(data.end) }}</span>
      <a-button :loading="loading" @click="load('refresh')">
        <template #icon><ReloadOutlined aria-hidden="true" /></template>刷新预览
      </a-button>
    </div>
    <a-alert v-if="error" class="notice" :message="error" type="error" show-icon />
    <a-alert v-else-if="conflicts" class="notice" message="有多条计划在同一分钟对同一目标安排了相反动作。"
      type="warning" show-icon />
    <a-card class="table-card" variant="borderless" :styles="{ body: { padding: 0 } }">
      <a-table :columns="columns" :data-source="data?.events ?? []" :row-key="rowKey" :pagination="false"
        :loading="loading" :scroll="{ x: 520 }" size="middle">
        <template #emptyText><a-empty description="未来 24 小时没有定时动作" /></template>
        <template #bodyCell="{ column, record, index }">
          <template v-if="column.key === 'number'">{{ index + 1 }}</template>
          <time v-else-if="column.key === 'time'" :datetime="record.at">{{ planTime(record.at) }}</time>
          <template v-else-if="column.key === 'steps'">
            <ul class="preview-actions">
              <li v-for="(step, position) in record.steps" :key="position">{{ actionNames[step.action] }} {{ targetName(step) }}</li>
            </ul>
            <a-tag v-if="record.conflicts.length" color="warning">时间冲突 · {{ conflictingNames(record) }}</a-tag>
          </template>
        </template>
      </a-table>
    </a-card>
    <div v-if="data?.next || anchors.length > 1" class="preview-toolbar preview-pages">
      <a-button :disabled="anchors.length < 2 || loading" @click="load('back')">
        <template #icon><LeftOutlined aria-hidden="true" /></template>上一页
      </a-button>
      <a-button :disabled="!data?.next || loading" @click="load('next')">
        <template #icon><RightOutlined aria-hidden="true" /></template>下一页
      </a-button>
    </div>
  </section>
</template>
