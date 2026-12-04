export interface GlassSettings {
  tintA: string;
  tintB: string;
  opacity: number;
  blur: number;
  mask: number;
}

export const defaultGlass: Readonly<GlassSettings> = {
  tintA: "", tintB: "", opacity: 76, blur: 22, mask: 24,
};

const hexColor = /^#[0-9a-f]{6}$/i;

export function normalizeGlass(value: unknown): GlassSettings {
  const settings = value && typeof value === "object" ? value as Partial<GlassSettings> : {};
  const color = (candidate: unknown) => typeof candidate === "string" && hexColor.test(candidate) ? candidate : "";
  const number = (key: "opacity" | "blur" | "mask", min: number, max: number) => {
    const candidate = settings[key];
    return typeof candidate === "number" && Number.isFinite(candidate)
      ? Math.max(min, Math.min(max, Math.round(candidate))) : defaultGlass[key];
  };
  return { tintA: color(settings.tintA), tintB: color(settings.tintB),
    opacity: number("opacity", 56, 96), blur: number("blur", 0, 40), mask: number("mask", 0, 60) };
}
