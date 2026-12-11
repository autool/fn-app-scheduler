<script setup lang="ts">
import { onMounted, ref } from "vue";
import { getDockerConnection, beginDockerAuthorization, changeDockerConnection, type DockerConnection } from "../api/planner";

type Action = "begin" | "confirm" | "check" | "disconnect";
const emit = defineEmits<{ changed: [] }>();
const url = ref("");
const tlsInsecure = ref(false);
const configured = ref(false);
const appCenter = ref(false);
const docker = ref(false);
const authorization = ref("");
const code = ref("");
const pending = ref<Action | "load" | undefined>("load");
const error = ref("");
const result = ref("");

function apply(status: DockerConnection) {
  configured.value = status.configured;
  appCenter.value = status.app_center;
  docker.value = status.docker;
  if (status.url) {
    url.value = status.url;
    tlsInsecure.value = status.tls_insecure;
  }
  if (typeof status.count === "number") result.value = "已读取 " + status.count + " 个容器";
  else if (status.app_center && status.count === null) result.value = "应用中心连接正常";
}

onMounted(async () => {
  try {
    const status = await getDockerConnection();
    if (!status.url && window.location.protocol === "https:" &&
        (/^\d+\.\d+\.\d+\.\d+$/.test(window.location.hostname) || window.location.hostname.startsWith("["))) {
      url.value = window.location.origin;
    }
    apply(status);
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : "无法读取飞牛授权状态";
  } finally {
    pending.value = undefined;
  }
});

async function submit(action: Action) {
  if (pending.value) return;
  pending.value = action;
  error.value = result.value = "";
  try {
    if (action === "begin") {
      authorization.value = "";
      code.value = "";
      const output = await beginDockerAuthorization(url.value.trim(), tlsInsecure.value);
      authorization.value = output.authorization_url;
      return;
    }
    apply(await changeDockerConnection(action, code.value.trim()));
    if (action !== "check") {
      authorization.value = "";
    }
    emit("changed");
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : "飞牛授权操作失败";
  } finally {
    if (action === "confirm") code.value = "";
    if (action === "disconnect" && error.value) {
      try {
        apply(await getDockerConnection());
        emit("changed");
      } catch {
        // Keep the disconnect error visible if the current state also cannot be read.
      }
    }
    pending.value = undefined;
  }
}
</script>

<template>
  <a-card class="settings-card" variant="borderless">
    <h2>飞牛授权</h2>
    <div class="settings-fields">
      <small class="workflow-hint">需要 fnOS 1.2.0800 或更新版本。为 qBittorrent 等飞牛应用启停勾选「应用中心」，为容器启停勾选「Docker」。</small>
      <div v-if="configured" class="workflow-times">
        <a-tag :color="appCenter ? 'success' : undefined">应用中心 {{ appCenter ? '已授权' : '未确认授权' }}</a-tag>
        <a-tag :color="docker ? 'success' : undefined">Docker {{ docker ? '已授权' : '未确认授权' }}</a-tag>
      </div>
      <div class="workflow-input">
        <label for="docker-url">本机飞牛 HTTPS 地址</label>
        <a-input id="docker-url" v-model:value="url" :disabled="!!pending" autocomplete="off"
          :maxlength="140" placeholder="例如 https://192.168.1.10:5667" />
      </div>
      <a-checkbox v-model:checked="tlsInsecure" :disabled="!!pending">允许本机自签名证书</a-checkbox>
      <div class="workflow-times">
        <a-button type="primary" :loading="pending === 'begin'" :disabled="!!pending || !url.trim()"
          @click="submit('begin')">{{ configured ? '重新授权' : '获取授权链接' }}</a-button>
        <a-button v-if="configured" :loading="pending === 'check'" :disabled="!!pending"
          @click="submit('check')">测试连接</a-button>
        <a-popconfirm v-if="configured" title="断开后将停止使用飞牛授权执行对应的应用和容器任务。"
          ok-text="断开" cancel-text="取消" @confirm="submit('disconnect')">
          <a-button danger :loading="pending === 'disconnect'" :disabled="!!pending">断开授权</a-button>
        </a-popconfirm>
      </div>
      <form v-if="authorization" class="workflow-input" @submit.prevent="submit('confirm')">
        <div><a :href="authorization" target="_blank" rel="noopener noreferrer">打开飞牛授权页</a></div>
        <label for="docker-code">一次性授权码</label>
        <a-input-password id="docker-code" v-model:value="code" autocomplete="off" :maxlength="256"
          :disabled="!!pending" />
        <div>
          <a-button type="primary" html-type="submit" :loading="pending === 'confirm'"
            :disabled="!!pending || !code.trim()">完成授权</a-button>
        </div>
      </form>
      <a-alert v-if="error || result" :type="error ? 'error' : 'success'" :message="error || result" show-icon />
    </div>
  </a-card>
</template>
