<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { configureIkuai, getIkuaiConnection, type IkuaiConnection } from "../api/planner";

const connection = ref<IkuaiConnection>();
const url = ref("");
const token = ref("");
const tlsInsecure = ref(false);
const pending = ref<"load" | "test" | "save">();
const error = ref("");
const feedback = ref("");
const needsKey = computed(() => !connection.value?.configured || connection.value.url !== url.value.trim());
const https = computed(() => /^https:\/\//i.test(url.value.trim()));

onMounted(async () => {
  pending.value = "load";
  try {
    connection.value = await getIkuaiConnection();
    url.value = connection.value.url;
    tlsInsecure.value = connection.value.tls_insecure;
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : "无法读取爱快设置";
  } finally {
    pending.value = undefined;
  }
});

async function submit(testOnly: boolean) {
  if (pending.value) return;
  pending.value = testOnly ? "test" : "save";
  error.value = feedback.value = "";
  try {
    const result = await configureIkuai(url.value, token.value, https.value && tlsInsecure.value, testOnly);
    if (!testOnly) {
      connection.value = result;
      url.value = result.url;
      tlsInsecure.value = result.tls_insecure;
      token.value = "";
    }
    const count = result.rule_count === null ? "已读取 " + result.visible_count + " 条规则" : "共 " + result.rule_count + " 条规则";
    feedback.value = (testOnly ? "连接正常" : "连接已保存") + " · " + count;
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : "爱快连接失败";
  } finally {
    pending.value = undefined;
  }
}
</script>

<template>
  <a-card class="settings-card" variant="borderless">
    <h2>爱快端口映射</h2>
    <form class="settings-fields" @submit.prevent="submit(false)">
      <div class="workflow-input">
        <label for="ikuai-url">爱快内网管理地址</label>
        <a-input id="ikuai-url" v-model:value="url" autocomplete="off" :maxlength="240"
          :disabled="!!pending" placeholder="例如 https://192.168.1.1" />
      </div>
      <div class="workflow-input">
        <label for="ikuai-token">API Key</label>
        <a-input-password id="ikuai-token" v-model:value="token" autocomplete="new-password" :maxlength="4096"
          :disabled="!!pending" :placeholder="needsKey ? '输入爱快本地 v4 API Token' : '已保存，留空沿用'" />
        <small class="workflow-hint">在爱快后台创建具有端口映射读取和修改权限的 Token。</small>
      </div>
      <div v-if="https" class="workflow-input">
        <a-checkbox v-model:checked="tlsInsecure" :disabled="!!pending">允许自签名证书</a-checkbox>
        <small class="workflow-hint">仅对此爱快内网连接跳过 HTTPS 证书校验。</small>
      </div>
      <div class="workflow-times">
        <a-button :disabled="!!pending || !url.trim() || (needsKey && !token.trim())"
          :loading="pending === 'test'" @click="submit(true)">测试连接</a-button>
        <a-button type="primary" html-type="submit" :loading="pending === 'save'"
          :disabled="!!pending || !url.trim() || (needsKey && !token.trim())">保存连接</a-button>
      </div>
      <a-alert v-if="error || feedback" :type="error ? 'error' : 'success'" :message="error || feedback" show-icon />
    </form>
  </a-card>
</template>
