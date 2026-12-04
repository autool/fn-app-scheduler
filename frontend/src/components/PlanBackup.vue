<script setup lang="ts">
import { computed, ref } from "vue";
import { DownloadOutlined, UploadOutlined } from "@antdv-next/icons";
import { importBackup, inspectBackup, type BackupPreview, type PlanBackup } from "../api/planner";
import { kindNames, type Task } from "../domain/plan";

const props = defineProps<{ tasks: Task[]; ready: boolean }>();
const emit = defineEmits<{ imported: [] }>();
const backup = ref<PlanBackup | null>(null);
const preview = ref<BackupPreview | null>(null);
const mappings = ref<Record<string, string>>({});
const busy = ref(false);
const error = ref("");
const notice = ref("");
const targetKey = (kind: string, target: string) => kind + ":" + target;
const canImport = computed(() => backup.value && preview.value && preview.value.missing.every(
  (item) => mappings.value[targetKey(item.kind, item.target)]));

function download() {
  const data: PlanBackup = { format: "fn-app-scheduler", version: 1,
    plans: props.tasks.map(({ name, enabled, triggers, steps, resume_on_boot }) =>
      ({ name, enabled, triggers, steps, resume_on_boot })) };
  const file = new Blob([JSON.stringify(data, null, 2) + "\n"], { type: "application/json" });
  const url = URL.createObjectURL(file);
  const link = document.createElement("a");
  link.href = url;
  link.download = "fn-app-scheduler-plans.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function inspect(file: File) {
  busy.value = true;
  error.value = "";
  notice.value = "";
  preview.value = null;
  backup.value = null;
  mappings.value = {};
  try {
    if (file.size > 8 * 1024 * 1024) throw new Error("备份文件不能超过 8 MiB");
    const data = JSON.parse((await file.text()).replace(/^\uFEFF/, "")) as PlanBackup;
    preview.value = await inspectBackup(data);
    backup.value = data;
  } catch (failure: unknown) {
    error.value = failure instanceof SyntaxError ? "请选择有效的 JSON 备份"
      : failure instanceof Error ? failure.message : "读取备份失败";
  } finally {
    busy.value = false;
  }
}

function chooseFile(file: File) {
  if (!busy.value) void inspect(file);
  return false;
}

async function applyImport() {
  if (!backup.value || !canImport.value || busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    const data: PlanBackup = { ...backup.value, plans: backup.value.plans.map((task) => ({
      ...task, steps: task.steps.map((step) => ({
        ...step, target: mappings.value[targetKey(step.kind, step.target)] || step.target,
      })),
    })) };
    const result = await importBackup(data);
    notice.value = `已导入 ${result.count} 条计划。启用前可以先核对时间和目标。`;
    preview.value = null;
    backup.value = null;
    emit("imported");
  } catch (failure: unknown) {
    error.value = failure instanceof Error ? failure.message : "导入计划失败";
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <a-card class="settings-card" variant="borderless">
    <h2>计划备份</h2>
    <div class="workflow-times">
      <a-button :disabled="!ready || !tasks.length" @click="download">
        <template #icon><DownloadOutlined aria-hidden="true" /></template>导出计划
      </a-button>
      <a-upload accept=".json,application/json" :before-upload="chooseFile" :show-upload-list="false" :disabled="busy">
        <a-button :loading="busy">
          <template #icon><UploadOutlined aria-hidden="true" /></template>选择备份
        </a-button>
      </a-upload>
    </div>
    <div v-if="preview" class="settings-fields">
      <p>备份包含 {{ preview.count }} 条计划。导入的计划默认停用。</p>
      <div v-for="item in preview.missing" :key="targetKey(item.kind, item.target)" class="workflow-input">
        <label>{{ kindNames[item.kind] }} · {{ item.target }}</label>
        <a-select v-model:value="mappings[targetKey(item.kind, item.target)]" show-search
          option-filter-prop="label" :aria-label="'替换目标 ' + item.target"
          placeholder="当前 NAS 找不到此目标，请选择替代项"
          :options="(preview.available[item.kind] ?? []).map(({ id, label }) => ({ value: id, label: label + ' · ' + id }))" />
      </div>
      <a-button type="primary" class="settings-apply" :disabled="!canImport" :loading="busy" @click="applyImport">导入计划</a-button>
    </div>
    <a-alert v-if="error || notice" :message="error || notice" :type="error ? 'error' : 'success'" show-icon />
  </a-card>
</template>
