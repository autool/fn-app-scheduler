<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { changeNotificationDestination, getNotifications, saveNotificationDestination, saveNotifications,
  type NotificationDestination, type NotificationSettings } from "../api/planner";
import { formatTime } from "../domain/plan";

const providers = { feishu: "飞书", dingtalk: "钉钉", wecom: "企业微信" };
const status = ref<NotificationSettings>();
const busy = ref(false);
const testing = ref<number>();
const error = ref("");
const formError = ref("");
const editor = ref(false);
const editing = ref<NotificationDestination>();
const fields = reactive({ name: "", url: "", secret: "" });
const signedProvider = computed(() => /^https:\/\/(?:open\.feishu\.cn|oapi\.dingtalk\.com)\//.test(fields.url.trim()));

async function update(action: () => Promise<NotificationSettings>, errorMessage = error) {
  busy.value = true;
  errorMessage.value = "";
  try {
    status.value = await action();
    return true;
  } catch (failure: unknown) {
    errorMessage.value = failure instanceof Error ? failure.message : "操作失败";
    return false;
  } finally {
    busy.value = false;
  }
}

function openEditor(destination?: NotificationDestination) {
  editing.value = destination;
  Object.assign(fields, { name: destination?.name ?? "", url: "", secret: "" });
  formError.value = "";
  editor.value = true;
}

async function save() {
  const { name, url, secret } = fields;
  if (await update(() => saveNotificationDestination(editing.value?.id,
      { name, url: url.trim(), secret: signedProvider.value ? secret : "" }), formError)) {
    editor.value = false;
    Object.assign(fields, { url: "", secret: "" });
  }
}

async function test(destination: NotificationDestination) {
  testing.value = destination.id;
  await update(() => changeNotificationDestination(destination.id, "test"));
  testing.value = undefined;
}

onMounted(() => { void update(getNotifications); });
</script>

<template>
  <a-card class="settings-card" variant="borderless">
    <h2>失败通知</h2>
    <div class="settings-fields">
      <div class="notification-heading">
        <label for="failure-notifications">发送失败通知</label>
        <a-switch id="failure-notifications" aria-label="发送失败通知"
          :checked="status?.channel === 'webhook'" :disabled="busy || !status"
          @change="update(() => saveNotifications($event ? 'webhook' : 'off'))" />
      </div>
      <div class="notification-heading">
        <strong>Webhook 接收地址</strong>
        <a-button :disabled="busy || !status" @click="openEditor()">添加接收地址</a-button>
      </div>
      <p v-if="status && !status.destinations.length" class="workflow-hint">可添加飞书、钉钉和企业微信群机器人。</p>
      <ul v-else-if="status" class="notification-list">
        <li v-for="destination in status.destinations" :key="destination.id" class="notification-item">
          <div class="notification-heading">
            <div class="notification-name"><strong>{{ destination.name }}</strong><a-tag>{{ providers[destination.provider] }}</a-tag></div>
            <a-switch :checked="destination.enabled" :disabled="busy" :aria-label="'启用 ' + destination.name"
              @change="update(() => changeNotificationDestination(destination.id, 'enabled', !!$event))" />
          </div>
          <div class="notification-heading">
            <small v-if="destination.last" :class="destination.last.ok ? 'workflow-hint' : 'workflow-error'"
              role="status">{{ destination.last.message }} · {{ formatTime(destination.last.at, true) }}</small>
            <small v-else class="workflow-hint">暂无发送记录</small>
            <div class="notification-actions">
              <a-button size="small" type="link" :disabled="busy" :loading="testing === destination.id" @click="test(destination)">发送测试</a-button>
              <a-button size="small" type="link" :disabled="busy" @click="openEditor(destination)">编辑</a-button>
              <a-popconfirm title="删除这个接收地址？" ok-text="删除" cancel-text="取消" :disabled="busy"
                @confirm="update(() => changeNotificationDestination(destination.id, 'remove'))">
                <a-button size="small" type="link" danger :disabled="busy">删除</a-button>
              </a-popconfirm>
            </div>
          </div>
        </li>
      </ul>
      <a-alert v-if="error" type="error" :message="error" show-icon />
    </div>
  </a-card>
  <a-modal v-model:open="editor" :title="editing ? '编辑接收地址' : '添加接收地址'"
    ok-text="保存" cancel-text="取消" :confirm-loading="busy" :closable="!busy" :keyboard="!busy"
    :mask="{ closable: !busy }" :cancel-button-props="{ disabled: busy }" @ok="save">
    <div class="settings-fields">
      <div class="workflow-input">
        <label for="webhook-name">名称</label>
        <a-input id="webhook-name" v-model:value="fields.name" :maxlength="40" placeholder="例如 NAS 运维群" />
      </div>
      <div class="workflow-input">
        <label for="webhook-url">Webhook 地址</label>
        <a-input-password id="webhook-url" v-model:value="fields.url" autocomplete="off" :maxlength="240"
          :placeholder="editing ? '留空以保留已保存的地址和密钥' : '粘贴群机器人的 HTTPS 地址'" />
      </div>
      <div v-if="signedProvider" class="workflow-input">
        <label for="webhook-secret">签名密钥</label>
        <a-input-password id="webhook-secret" v-model:value="fields.secret" autocomplete="off" :maxlength="200"
          placeholder="机器人开启加签时填写" />
      </div>
      <a-alert v-if="formError" type="error" :message="formError" show-icon />
    </div>
  </a-modal>
</template>
