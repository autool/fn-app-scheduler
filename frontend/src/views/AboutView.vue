<script setup lang="ts">
import { ClockCircleOutlined, GithubOutlined } from "@antdv-next/icons";
import { version } from "../../package.json";
defineProps<{ clock: string; appIcon: string }>();
</script>

<template>
<section aria-labelledby="page-title">
  <a-card class="about-card" variant="borderless">
    <h2 class="about-brand"><img :src="appIcon" alt="">定时启停</h2>
    <p>给飞牛应用、Docker 容器和爱快端口映射设定启停时间。关闭网页后，任务仍由 NAS 执行。</p>
    <a-descriptions :column="1" size="small">
      <a-descriptions-item label="版本">v{{ version }}</a-descriptions-item>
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
