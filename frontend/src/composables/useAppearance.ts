import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { theme, type ThemeConfig } from "antdv-next";
import { TrimApp } from "@trimjs/web-app";
import { followFnTheme, type ColorMode } from "./host-theme";
import { normalizeGlass } from "../domain/glass-settings";

export type Appearance = ColorMode | "host";
export type Surface = "native" | "glass";
const storageKey = "fn-powerplan.appearance";
const surfaceKey = "fn-powerplan.surface";
const glassKey = "fn-powerplan.glass";
export const appearanceOptions = [
  { value: "light", label: "浅色" },
  { value: "dark", label: "深色" },
  { value: "host", label: "跟随飞牛" }
];

function preferredAppearance(): Appearance {
  try {
    const stored = localStorage.getItem(storageKey);
    if (stored === "light" || stored === "dark") return stored;
  } catch {}
  return "host";
}

export function useAppearance() {
  const preference = ref<Appearance>(preferredAppearance());
  const surface = ref<Surface>("native");
  const glass = ref(normalizeGlass(null));
  try {
    if (localStorage.getItem(surfaceKey) === "glass") surface.value = "glass";
    glass.value = normalizeGlass(JSON.parse(localStorage.getItem(glassKey) ?? "null"));
  } catch {}
  const hostTheme = ref<ColorMode | null>(null);
  const browserPreference = window.matchMedia("(prefers-color-scheme: dark)");
  const systemDark = ref(browserPreference.matches);
  const onChange = (event: MediaQueryListEvent) => { systemDark.value = event.matches; };
  let stopFollowingHost: (() => void) | undefined;

  // 手动选择优先。离开飞牛桌面或宿主无主题接口时，跟随浏览器配色。
  const mode = computed<ColorMode>(() => preference.value === "host"
    ? hostTheme.value ?? (systemDark.value ? "dark" : "light")
    : preference.value);
  const config = computed<ThemeConfig>(() => {
    const dark = mode.value === "dark";
    return {
      algorithm: dark ? theme.darkAlgorithm : theme.defaultAlgorithm,
      zeroRuntime: false,
      token: {
        colorPrimary: dark ? "#5789df" : "#315fb8",
        colorBgContainer: dark ? "#191e27" : "#ffffff",
        // 抽屉、弹窗和下拉菜单共用与页面一致的蓝灰色面板。
        ...(dark ? {
          colorBgElevated: "#1a202b",
          colorBgMask: "rgba(6, 9, 15, 0.64)",
          colorBorder: "#414c5d",
          colorBorderSecondary: "#323a48",
          colorSplit: "#2d3542",
          colorTextPlaceholder: "#8c99ad",
          colorText: "#eef2f9",
        } : {}),
        colorLink: dark ? "#8eb6fc" : "#2759a5",
        borderRadius: 8,
        fontFamily: '"Microsoft YaHei UI", "PingFang SC", system-ui, sans-serif'
      },
      components: {
        Layout: { bodyBg: dark ? "#101319" : "#f4f6fa", siderBg: "#151922", lightSiderBg: "#ffffff" },
        Menu: { darkItemBg: "#151922", darkItemSelectedBg: "#20324e", darkItemSelectedColor: "#a9c9ff" },
        ...(dark ? {
          Segmented: { trackBg: "#111720", itemSelectedBg: "#27374f", itemSelectedColor: "#edf4ff",
            itemHoverBg: "#222b3b", itemColor: "#b2bed0" },
        } : {}),
        Table: { headerBg: dark ? "#1c222d" : "#f8faff", rowHoverBg: dark ? "#202735" : "#f4f7fc",
          cellPaddingBlockMD: 8, cellPaddingInlineMD: 12 }
      }
    };
  });

  watch(mode, (value) => { document.documentElement.dataset.theme = value; }, { immediate: true });
  watch(surface, (value) => {
    document.documentElement.dataset.surface = value;
    try { localStorage.setItem(surfaceKey, value); } catch {}
  }, { immediate: true });
  watch(preference, (value) => {
    try { localStorage.setItem(storageKey, value); } catch {}
  });
  watch(glass, (value) => {
    const settings = normalizeGlass(value);
    const style = document.documentElement.style;
    for (const [property, color] of [["--glass-color-a", settings.tintA], ["--glass-color-b", settings.tintB]]) {
      if (color) style.setProperty(property, color);
      else style.removeProperty(property);
    }
    style.setProperty("--glass-opacity", settings.opacity + "%");
    style.setProperty("--glass-blur", settings.blur + "px");
    style.setProperty("--glass-mask-opacity", String(settings.mask / 100));
    try { localStorage.setItem(glassKey, JSON.stringify(settings)); } catch {}
  }, { immediate: true, deep: true });

  onMounted(() => {
    browserPreference.addEventListener("change", onChange);
    stopFollowingHost = followFnTheme(new TrimApp(), (value) => { hostTheme.value = value; });
  });
  onUnmounted(() => {
    browserPreference.removeEventListener("change", onChange);
    stopFollowingHost?.();
  });
  return { preference, surface, glass, mode, config };
}
