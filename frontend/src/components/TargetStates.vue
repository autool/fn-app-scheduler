<script setup lang="ts">
import StatusBadge from "./StatusBadge.vue";
defineProps<{ targets: { key: string; label: string; state: string; title: string }[] }>();
</script>

<template>
  <div class="target-states" aria-label="当前状态">
    <div v-for="target in targets" :key="target.key" :title="target.title">
      <small v-if="targets.length > 1" class="sub">{{ target.label }}</small>
      <StatusBadge :state="target.state" />
    </div>
  </div>
</template>
