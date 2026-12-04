export type ColorMode = "light" | "dark";

interface ThemeHost {
  isWeb: boolean;
  isStandaloneWeb: boolean;
  ready(): Promise<void>;
  getPlatformConfig(): Promise<{ theme: ColorMode }>;
  $on(event: string, handler: (mode: unknown) => void): Promise<void>;
  $off(event: string, handler: (mode: unknown) => void): Promise<void>;
}

/** 读取宿主初始外观，并在飞牛桌面切换主题时更新。页面卸载后取消订阅。 */
export function followFnTheme(sdk: ThemeHost, setTheme: (mode: ColorMode) => void) {
  let active = true;
  let subscribed = false;
  const receive = (mode: unknown) => {
    if (active && (mode === "light" || mode === "dark")) setTheme(mode);
  };

  async function connect() {
    await sdk.ready();
    if (!active || sdk.isStandaloneWeb) return;
    const platform = await sdk.getPlatformConfig().catch(() => null);
    receive(platform?.theme);
    if (active && sdk.isWeb) {
      await sdk.$on("os/theme", receive);
      subscribed = true;
      if (!active) await sdk.$off("os/theme", receive);
    }
  }

  connect().catch(() => {});
  return () => {
    active = false;
    if (subscribed) sdk.$off("os/theme", receive).catch(() => {});
  };
}
