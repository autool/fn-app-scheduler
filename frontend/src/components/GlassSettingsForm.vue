<script setup lang="ts">
import { computed } from "vue";
import { defaultGlass, type GlassSettings } from "../domain/glass-settings";

const props = defineProps<{ dark: boolean }>();
const settings = defineModel<GlassSettings>({ required: true });
const swatches = [
  { label: "海蓝", colors: ["#7ccbef", "#8793dd"] },
  { label: "青绿", colors: ["#64c9bb", "#82b7a1"] },
  { label: "暖橙", colors: ["#efae71", "#d28b9a"] },
];
const inputs = [{ name: "背景主色", key: "tintA" }, { name: "背景辅色", key: "tintB" }] as const;
const defaults = computed(() => props.dark
  ? { tintA: "#214263", tintB: "#392e56" } : { tintA: "#c4ddf6", tintB: "#dcd2ed" });
const sliders = [
  { name: "面板透明度", key: "opacity", min: 4, max: 44, unit: "%" },
  { name: "背景模糊", key: "blur", min: 0, max: 40, unit: "px" },
  { name: "弹窗遮罩", key: "mask", min: 0, max: 60, unit: "%" },
] as const;

function sliderValue(key: typeof sliders[number]["key"]) {
  return key === "opacity" ? 100 - settings.value.opacity : settings.value[key];
}

function changeSlider(key: typeof sliders[number]["key"], value: number | number[]) {
  if (typeof value !== "number") return;
  settings.value = { ...settings.value, [key]: key === "opacity" ? 100 - value : value };
}

function setTints(tintA: string, tintB: string) {
  settings.value = { ...settings.value, tintA, tintB };
}
</script>

<template>
  <div class="glass-controls">
    <div class="field-head">
      <h3>玻璃外观</h3>
      <a-button type="link" size="small" @click="settings = { ...defaultGlass }">恢复默认</a-button>
    </div>
    <div class="workflow-times">
      <a-button v-for="swatch in swatches" :key="swatch.label" size="small"
        :aria-pressed="settings.tintA === swatch.colors[0] && settings.tintB === swatch.colors[1]"
        @click="setTints(swatch.colors[0], swatch.colors[1])">
        <span class="glass-swatch" :style="{ background: 'linear-gradient(135deg,' + swatch.colors.join(',') + ')' }" aria-hidden="true" />
        {{ swatch.label }}
      </a-button>
    </div>
    <div class="glass-color-controls">
      <div v-for="input in inputs" :key="input.key" class="workflow-input">
        <label>{{ input.name }}</label>
        <a-color-picker :value="settings[input.key] || defaults[input.key]" format="hex" disable-alpha show-text
          :aria-label="input.name" @change="(color) => settings = { ...settings, [input.key]: color.toHexString() }" />
      </div>
    </div>
    <div v-for="slider in sliders" :key="slider.key" class="glass-slider">
      <span>{{ slider.name }}</span>
      <a-slider :value="sliderValue(slider.key)" :min="slider.min" :max="slider.max"
        :aria-label-for-handle="slider.name" @update:value="(value) => changeSlider(slider.key, value)" />
      <output>{{ sliderValue(slider.key) }}{{ slider.unit }}</output>
    </div>
  </div>
</template>
