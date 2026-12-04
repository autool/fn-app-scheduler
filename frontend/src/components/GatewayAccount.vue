<script setup lang="ts">
import { computed } from "vue";
import { Avatar } from "antdv-next";
import { UserOutlined } from "@antdv-next/icons";
import type { GatewayUser } from "../domain/plan";

const props = defineProps<{ user: GatewayUser; compact: boolean }>();
const name = computed(() => props.user.username || "UID " + props.user.uid);
const initial = computed(() => props.user.username && Array.from(props.user.username)[0]?.toUpperCase());
</script>

<template>
  <footer class="gateway-account" :title="name + ' · 飞牛网关'"
    :aria-label="name + '，飞牛网关'">
    <Avatar class="gateway-avatar" :size="32" aria-hidden="true">
      <template v-if="!initial" #icon><UserOutlined aria-hidden="true" /></template>
      {{ initial }}
    </Avatar>
    <div v-if="!compact" class="gateway-account-copy">
      <strong>{{ name }}</strong>
      <small>飞牛网关</small>
    </div>
  </footer>
</template>
