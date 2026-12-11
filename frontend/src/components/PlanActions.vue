<script setup lang="ts">
import { computed, h } from "vue";
import type { DropdownProps } from "antdv-next";
import { ClockCircleOutlined, CopyOutlined, DeleteOutlined, EditOutlined, MoreOutlined, PlayCircleOutlined } from "@antdv-next/icons";
import type { Task, TaskAction, TimingAction } from "../domain/plan";

const props = defineProps<{ task: Task }>();
const emit = defineEmits<{ edit: []; action: [value: TaskAction]; copy: []; timing: [value: TimingAction] }>();

function more({ key }: { key: string | number }) {
  if (key === "copy") emit("copy");
  else if (key === "delete") emit("action", "delete");
  else if (key === "skip") emit("timing", props.task.skip_slot ? "undo" : "skip");
  else if (key === "pause") emit("timing", "pause");
  else if (key === "resume") emit("timing", "resume");
}
const menu = computed<DropdownProps["menu"]>(() => ({
  onClick: more,
  items: [
    { key: "skip", label: props.task.skip_slot ? "撤销跳过" : "跳过下次", icon: h(ClockCircleOutlined, { "aria-hidden": true }),
      disabled: !props.task.next_run && !props.task.skip_slot },
    { key: "pause", label: props.task.pause_until ? "调整暂停时间" : "暂停到指定时间",
      icon: h(ClockCircleOutlined, { "aria-hidden": true }), disabled: props.task.blocked || !props.task.triggers.length },
    ...(props.task.pause_until ? [{ key: "resume", label: "解除暂停" }] : []),
    { key: "copy", label: "复制计划", icon: h(CopyOutlined, { "aria-hidden": true }) },
    { type: "divider" },
    { key: "delete", label: "删除", icon: h(DeleteOutlined, { "aria-hidden": true }), danger: true },
  ],
}));
</script>

<template>
  <div class="row-actions">
    <a-button size="small" type="link" aria-label="编辑" @click="emit('edit')">
      <template #icon><EditOutlined aria-hidden="true" /></template>编辑
    </a-button>
    <a-button size="small" type="link" aria-label="立即执行" :disabled="task.blocked" @click="emit('action', 'run')">
      <template #icon><PlayCircleOutlined aria-hidden="true" /></template>立即执行
    </a-button>
    <a-dropdown :trigger="['click']" :menu="menu">
      <a-button size="small" type="text" aria-label="更多操作">
        <template #icon><MoreOutlined aria-hidden="true" /></template>
      </a-button>
    </a-dropdown>
  </div>
</template>
