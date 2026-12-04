<script setup lang="ts">
import { computed, reactive } from "vue";
import { DatabaseOutlined } from "@antdv-next/icons";
import { appIcon, dockerIcon } from "../api/planner";
import type { Target, TargetKind } from "../domain/plan";
import { containerIconLookupName, containerIconName, presetIcon } from "../domain/target-icons";

const props = defineProps<{ kind: TargetKind; target: Target; nativeRefresh?: number }>();
const failed = reactive(new Set<string>());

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
  if (!props.target.icon) return [];
  // 浏览器无法解码第一份本机原图时，再试同一应用的另一份原图。
  return [appIcon(props.target.id, props.nativeRefresh), appIcon(props.target.id, props.nativeRefresh, true)];
});
const source = computed(() => sources.value.find((url) => !failed.has(url)));

function handleError(event: Event) {
  const url = (event.currentTarget as HTMLImageElement).getAttribute("src");
  if (url) failed.add(url);
}
</script>

<template>
  <span class="target-icon" :class="{ 'target-icon-empty': kind === 'app' && !source }"
    :title="kind === 'app' && !source ? '未读取到应用原图标' : undefined" aria-hidden="true">
    <img v-if="source" :key="source" loading="lazy" decoding="async" alt="" :src="source" @error="handleError">
    <DatabaseOutlined v-else-if="kind === 'container'" />
  </span>
</template>
