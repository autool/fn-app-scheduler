<script setup lang="ts">
import { h } from "vue";
import { ClockCircleOutlined, DesktopOutlined, GithubOutlined, MoonOutlined, SunOutlined } from "@antdv-next/icons";
import { appearanceOptions } from "../composables/useAppearance";

type Appearance = "light" | "dark" | "host";
defineProps<{ appearance: Appearance; clock: string; appIcon: string }>();
const emit = defineEmits<{ "update:appearance": [value: Appearance] }>();
const icons = [SunOutlined, MoonOutlined, DesktopOutlined];
const options = appearanceOptions.map((option, index) => ({ ...option, icon: () => h(icons[index]) }));
function setAppearance(value: string | number) {
  if (value === "light" || value === "dark" || value === "host") emit("update:appearance", value);
}
</script>

<template>
<section aria-labelledby="page-title">
  <a-card class="about-card appearance-card" variant="borderless">
    <h2>外观</h2>
    <a-segmented :value="appearance" @change="setAppearance" block :options="options" aria-label="外观" />
  </a-card>
  <a-card class="about-card" variant="borderless">
    <h2 class="about-brand"><img :src="appIcon" alt="">定时启停</h2>
    <p>给飞牛应用和 Docker 容器设定启动、停止时间。关掉网页后，任务仍由 NAS 执行。</p>
    <a-descriptions :column="1" size="small">
      <a-descriptions-item label="开发者">
        <span class="about-detail"><img class="about-avatar" src="/icons/autool.png" alt="">autool</span>
      </a-descriptions-item>
      <a-descriptions-item label="项目地址">
        <a class="about-detail" href="https://github.com/autool/fn-app-scheduler" target="_blank" rel="noopener noreferrer">
          <GithubOutlined aria-hidden="true" />autool/fn-app-scheduler
        </a>
      </a-descriptions-item>
      <a-descriptions-item label="NAS 时间">
        <span class="about-detail"><ClockCircleOutlined aria-hidden="true" />{{ clock || "—" }}</span>
      </a-descriptions-item>
    </a-descriptions>
    <p class="about-foot">空闲时不读写任务库。启动服务、读取目标、修改和执行任务时，可能唤醒硬盘。</p>
  </a-card>
</section>
</template>
