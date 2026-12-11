<script setup lang="ts">
import { h } from "vue";
import { DesktopOutlined, MoonOutlined, SunOutlined } from "@antdv-next/icons";
import { appearanceOptions, type Appearance, type Surface } from "../composables/useAppearance";
import type { Task } from "../domain/plan";
import type { GlassSettings } from "../domain/glass-settings";
import PlanBackup from "../components/PlanBackup.vue";
import NotificationSettings from "../components/NotificationSettings.vue";
import IkuaiSettings from "../components/IkuaiSettings.vue";
import DockerSettings from "../components/DockerSettings.vue";
import GlassSettingsForm from "../components/GlassSettingsForm.vue";

defineProps<{ tasks: Task[]; ready: boolean; dark: boolean }>();
const emit = defineEmits<{ imported: [] }>();
const appearance = defineModel<Appearance>("appearance", { required: true });
const surface = defineModel<Surface>("surface", { required: true });
const glass = defineModel<GlassSettings>("glass", { required: true });
const icons = [SunOutlined, MoonOutlined, DesktopOutlined];
const colors = appearanceOptions.map((option, index) => ({ ...option, icon: () => h(icons[index]) }));
const surfaces = [{ label: "原生", value: "native" }, { label: "透明玻璃", value: "glass" }];
</script>

<template>
  <section class="settings-page" aria-labelledby="page-title">
    <a-card class="settings-card" variant="borderless">
      <h2>外观</h2>
      <div class="settings-fields">
        <div class="workflow-input">
          <label>配色</label>
          <a-segmented v-model:value="appearance" block :options="colors" aria-label="配色" />
        </div>
        <div class="workflow-input">
          <label>界面样式</label>
          <a-segmented v-model:value="surface" block :options="surfaces" aria-label="界面样式" />
        </div>
        <GlassSettingsForm v-if="surface === 'glass'" v-model="glass" :dark="dark" />
      </div>
    </a-card>
    <IkuaiSettings />
    <DockerSettings @changed="emit('imported')" />
    <PlanBackup :tasks="tasks" :ready="ready" @imported="emit('imported')" />
    <NotificationSettings />
  </section>
</template>
