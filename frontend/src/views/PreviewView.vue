<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { LeftOutlined, ReloadOutlined, RightOutlined } from "@antdv-next/icons";
import { getPreview } from "../api/planner";
import { useTargetDirectory } from "../composables/targetDirectory";
import StatusBadge from "../components/StatusBadge.vue";
import { kindNames, planTime, type PreviewEntry, type PreviewPage } from "../domain/plan";

const data = ref<PreviewPage | null>(null);
const anchors = ref<(string | undefined)[]>([undefined]);
const loading = ref(false);
const error = ref("");
const conflicts = computed(() => data.value?.events.some((entry) => entry.conflicts.length));
const { prepare, targetName } = useTargetDirectory();
// 使用 NAS 返回的当地日期和时分，保留同一时刻的任务及子任务顺序。
const days = computed(() => {
  const groups = new Map<string, Map<string, PreviewEntry[]>>();
  for (const event of data.value?.events ?? []) {
    const day = event.at.slice(0, 10);
    const times = groups.get(day) ?? new Map<string, PreviewEntry[]>();
    if (!times.has(event.at)) times.set(event.at, []);
    times.get(event.at)!.push(event);
    groups.set(day, times);
  }
  return [...groups].map(([date, times]) => ({
    date, label: date === data.value?.start.slice(0, 10) ? "今天" : "明天",
    slots: [...times].map(([at, entries]) => ({ at, entries }))
  }));
});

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
    <a-spin :spinning="loading">
      <a-empty v-if="!days.length && !loading && !error" description="未来 24 小时没有定时动作" />
      <a-card v-for="day in days" :key="day.date" class="preview-day" variant="borderless"
        :styles="{ body: { padding: 0 } }">
        <header>
          <h2>{{ day.label }}</h2>
          <time :datetime="day.date">{{ day.date }}</time>
          <span>{{ day.slots.length }} 个时间点</span>
        </header>
        <ol class="timeline">
          <li v-for="slot in day.slots" :key="slot.at" class="time-slot">
            <time :datetime="slot.at">{{ slot.at.slice(11, 16) }}</time>
            <div class="slot-events">
              <article v-for="entry in slot.entries" :key="entry.id" class="preview-event">
                <div class="preview-name">
                  <strong>{{ entry.name }}</strong>
                  <a-tag v-if="entry.conflicts.length" color="warning">时间冲突 · {{ conflictingNames(entry) }}</a-tag>
                </div>
                <ol class="preview-actions">
                  <li v-for="(step, position) in entry.steps" :key="position">
                    <span class="step-position" v-if="entry.steps.length > 1">{{ position + 1 }}</span>
                    <StatusBadge :step="step" />
                    <span class="preview-target">{{ targetName(step) }}</span>
                    <small>{{ kindNames[step.kind] }}</small>
                  </li>
                </ol>
              </article>
            </div>
          </li>
        </ol>
      </a-card>
    </a-spin>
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
