<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import zhCN from "antdv-next/locale/zh_CN";
import { HistoryOutlined, InfoCircleOutlined, PlusOutlined, ScheduleOutlined } from "@antdv-next/icons";
import brandIcon from "../../fn-app-scheduler/app/ui/images/icon_64.png";
import { useAppearance } from "./composables/useAppearance";
import { usePlanner } from "./composables/usePlanner";
import type { Run, Task, TaskAction, TaskRequest } from "./domain/plan";
import AboutView from "./views/AboutView.vue";
import PlansView from "./views/PlansView.vue";
import RunsView from "./views/RunsView.vue";
import TaskEditor from "./components/TaskEditor.vue";
import TaskActionDialog from "./components/TaskActionDialog.vue";
import RunDetails from "./components/RunDetails.vue";
import GatewayAccount from "./components/GatewayAccount.vue";

const pages = { plans: "定时任务", logs: "执行记录", about: "关于" };
type Page = keyof typeof pages;
const page = ref<Page>("plans");
function selectPage(keys: string[]) {
  const key = keys[0];
  if (key === "plans" || key === "logs" || key === "about") page.value = key;
}

const { preference, mode, config } = useAppearance();
const { tasks, runs, clock, user, ready, notice, operationError, changing, refreshAfterWrite, toggle } = usePlanner();

// 使用飞牛应用窗口自身的宽度。桌面窗口缩窄时也会切换到紧凑导航和卡片。
const narrowScreen = window.matchMedia("(max-width: 1080px)");
const mobileScreen = window.matchMedia("(max-width: 880px)");
const compact = ref(narrowScreen.matches);
const mobile = ref(mobileScreen.matches);
const onResize = (event: MediaQueryListEvent) => { compact.value = event.matches; };
const onMobileResize = (event: MediaQueryListEvent) => { mobile.value = event.matches; };
onMounted(() => {
  narrowScreen.addEventListener("change", onResize);
  mobileScreen.addEventListener("change", onMobileResize);
});
onUnmounted(() => {
  narrowScreen.removeEventListener("change", onResize);
  mobileScreen.removeEventListener("change", onMobileResize);
});

const editorOpen = ref(false);
const editorTask = ref<Task | null>(null);
const pending = ref<TaskRequest | null>(null);
const detail = ref<Run | null>(null);
const anyError = computed(() => notice.value || operationError.value);

function openEditor(task: Task | null = null) {
  editorTask.value = task;
  editorOpen.value = true;
}

function confirm(task: Task, action: TaskAction) {
  pending.value = { task, action };
}

function actionDone(action: TaskAction) {
  pending.value = null;
  if (action === "run") page.value = "logs";
  refreshAfterWrite();
}
</script>

<template>
  <a-config-provider :locale="zhCN" :theme="config" :button="{ autoInsertSpace: false }" :wave="{ disabled: true }">
    <a-layout class="shell">
      <a-layout-sider :theme="mode" :width="216" :collapsed="compact" :collapsed-width="60" class="sidebar">
        <div class="brand">
          <img :src="brandIcon" alt="">
          <span v-if="!compact">定时启停</span>
        </div>
        <nav aria-label="页面">
          <a-menu :theme="mode" mode="inline" :inline-collapsed="compact" :selected-keys="[page]"
            @update:selected-keys="selectPage">
            <a-menu-item key="plans" title="定时任务" aria-label="定时任务" :aria-current="page === 'plans' ? 'page' : undefined">
              <template #icon><ScheduleOutlined /></template>定时任务
            </a-menu-item>
            <a-menu-item key="logs" title="执行记录" aria-label="执行记录" :aria-current="page === 'logs' ? 'page' : undefined">
              <template #icon><HistoryOutlined /></template>执行记录
            </a-menu-item>
            <a-menu-item key="about" title="关于" aria-label="关于" :aria-current="page === 'about' ? 'page' : undefined">
              <template #icon><InfoCircleOutlined /></template>关于
            </a-menu-item>
          </a-menu>
        </nav>
        <GatewayAccount v-if="user" :user="user" :compact="compact" />
      </a-layout-sider>
      <a-layout-content class="content">
        <div class="page-content">
          <header class="page-head">
            <h1 id="page-title">{{ pages[page] }}</h1>
            <a-button v-if="page === 'plans'" type="primary" aria-label="新建任务" :disabled="!ready" @click="openEditor()">
              <template #icon><PlusOutlined aria-hidden="true" /></template>新建任务
            </a-button>
          </header>
          <a-alert v-if="anyError" class="notice" :message="anyError" type="error" show-icon />
          <PlansView v-show="page === 'plans'" :tasks="tasks" :ready="ready" :changing="changing" :mobile="mobile"
            @edit="openEditor" @action="confirm" @toggle="toggle" />
          <RunsView v-show="page === 'logs'" :runs="runs" :mobile="mobile" @details="(run) => detail = run" />
          <AboutView v-show="page === 'about'" v-model:appearance="preference" :clock="clock" :app-icon="brandIcon" />
        </div>
      </a-layout-content>
    </a-layout>
    <TaskEditor v-model:open="editorOpen" :task="editorTask" @saved="refreshAfterWrite" />
    <TaskActionDialog :pending="pending" @close="pending = null" @completed="actionDone" />
    <RunDetails :detail="detail" @close="detail = null" />
  </a-config-provider>
</template>
