<script setup lang="ts">
import { computed, nextTick, reactive, ref, watch } from "vue";
import { ReloadOutlined, SearchOutlined } from "@antdv-next/icons";
import { getTargets } from "../api/planner";
import { matchesQuery, type Target, type TargetKind } from "../domain/plan";
import TargetIcon from "./TargetIcon.vue";

const props = defineProps<{ kind: TargetKind; target: string }>();
const emit = defineEmits<{ select: [target: Target]; loaded: [kind: TargetKind, targets: Target[]] }>();
const states: Record<string, string | undefined> = {
  running: "运行中", exited: "已停止", created: "已创建", paused: "已暂停", restarting: "重启中", dead: "已退出",
  enabled: "已启用", disabled: "已停用",
};
const cache = reactive<Partial<Record<TargetKind, Target[]>>>({});
const nativeRefresh = ref<number>();
const query = ref("");
const loading = ref(false);
const error = ref("");
const list = ref<HTMLDivElement | null>(null);
const targets = computed(() => cache[props.kind] ?? []);
const matches = computed(() => targets.value.filter(({ id, label, image, detail }) =>
  matchesQuery(query.value, label, id, image ?? "", detail ?? "")));
let version = 0;

async function load(force = false) {
  const kind = props.kind;
  const request = ++version;
  error.value = "";
  loading.value = false;
  if (cache[kind] && !force) return;
  loading.value = true;
  try {
    const items = await getTargets(kind);
    if (request === version) {
      cache[kind] = items;
      emit("loaded", kind, items);
      // 手动刷新时重新请求本机原图，之前加载失败的应用也有机会恢复。
      if (force && kind === "app") nativeRefresh.value = Date.now();
    }
  } catch (issue: unknown) {
    if (request === version) error.value = issue instanceof Error ? issue.message : "加载目标失败";
  } finally {
    if (request === version) loading.value = false;
  }
}

watch(() => props.kind, () => { query.value = ""; void load(); }, { immediate: true });
watch([targets, () => props.target], async ([items, id]) => {
  const item = items.find((candidate) => candidate.id === id);
  if (!item) return;
  await nextTick();
  list.value?.querySelector('[aria-pressed="true"]')?.scrollIntoView({ block: "nearest" });
}, { immediate: true });
</script>

<template>
  <div class="target-editor">
    <div class="field-head">
      <h3>目标</h3>
      <a-button size="small" type="text" :loading="loading" @click="load(true)">
        <template #icon><ReloadOutlined aria-hidden="true" /></template>刷新
      </a-button>
    </div>
    <div class="picker">
      <a-input v-model:value="query" allow-clear aria-label="搜索目标"
        :placeholder="kind === 'app' ? '搜索应用' : kind === 'container' ? '搜索容器' : '搜索规则名或端口'"
        @press-enter.prevent="matches.length === 1 && emit('select', matches[0])">
        <template #prefix><SearchOutlined aria-hidden="true" /></template>
      </a-input>
      <div v-if="loading" class="picker-message"><a-spin size="small" /></div>
      <p v-else-if="error" class="picker-message" role="status">{{ error }}</p>
      <p v-else-if="!matches.length" class="picker-message" role="status">
        {{ targets.length ? "没有匹配的目标" : "没有可选目标" }}
      </p>
      <div ref="list" class="target-list" role="group" aria-label="可选目标">
        <button v-for="item in matches" :key="kind + ':' + item.id" type="button" class="target-row"
          :aria-pressed="target === item.id" @click="emit('select', item)">
          <TargetIcon :kind="kind" :target="item" :native-refresh="nativeRefresh" />
          <span class="target-copy">
            <strong>{{ item.label }}</strong>
            <small v-if="kind === 'ikuai'">{{ item.detail }} · {{ states[item.state ?? ''] }}</small>
            <small v-else-if="item.label !== item.id || states[item.state ?? '']">
              {{ item.label !== item.id ? item.id : states[item.state ?? ''] }}
            </small>
          </span>
          <span v-if="target === item.id" class="checkmark" aria-hidden="true">✓</span>
        </button>
      </div>
    </div>
    <p v-if="target && !loading && !error && !targets.some((item) => item.id === target)" class="workflow-hint">
      {{ kind === 'ikuai' ? '原映射已不在列表中，请重新选择。' : target + ' 已不在列表中' }}
    </p>
  </div>
</template>
