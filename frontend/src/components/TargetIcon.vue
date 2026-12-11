<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { ApiOutlined, DatabaseOutlined } from "@antdv-next/icons";
import { appIcon, dockerIcon } from "../api/planner";
import type { Target, TargetKind } from "../domain/plan";
import { containerIconLookupName, containerIconName, presetIcon } from "../domain/target-icons";

const props = defineProps<{ kind: TargetKind; target: Target; nativeRefresh?: number }>();
const failed = reactive(new Set<string>());
const loadedNativeSource = ref<string>();
const retryRevision = ref(props.nativeRefresh);

watch(() => props.nativeRefresh, (revision) => {
  // 刷新应用列表时复用已显示的原图，只重试还没有加载成功的图标。
  if (!loadedNativeSource.value) {
    failed.clear();
    retryRevision.value = revision;
  }
});

const sources = computed(() => {
  if (props.kind === "container") {
    const known = containerIconName(props.target);
    const lookup = containerIconLookupName(props.target);
    return [
      ...(known === "docker" ? [] : [presetIcon(known)]),
      ...(lookup ? [dockerIcon(lookup)] : []),
      presetIcon("docker"),
    ];
  }
  if (props.kind !== "app") return [];
  if (loadedNativeSource.value) return [loadedNativeSource.value];
  if (!props.target.icon) return [];
  // 浏览器无法解码第一份本机原图时，再试同一应用的另一份原图。
  return [appIcon(props.target.id, retryRevision.value), appIcon(props.target.id, retryRevision.value, true)];
});
const source = computed(() => sources.value.find((url) => !failed.has(url)));

function handleLoad(event: Event) {
  if (props.kind !== "app") return;
  const url = (event.currentTarget as HTMLImageElement).getAttribute("src");
  if (url && url === source.value) loadedNativeSource.value = url;
}

function handleError(event: Event) {
  const url = (event.currentTarget as HTMLImageElement).getAttribute("src");
  if (!url) return;
  failed.add(url);
  if (loadedNativeSource.value === url) loadedNativeSource.value = undefined;
}
</script>

<template>
  <span class="target-icon" :class="{ 'target-icon-empty': kind === 'app' && !source }"
    :title="kind === 'app' && !source ? '未读取到应用原图标' : undefined" aria-hidden="true">
    <img v-if="source" :key="source" loading="lazy" decoding="async" alt="" :src="source"
      @load="handleLoad" @error="handleError">
    <DatabaseOutlined v-else-if="kind === 'container'" />
    <ApiOutlined v-else-if="kind === 'ikuai'" />
  </span>
</template>
