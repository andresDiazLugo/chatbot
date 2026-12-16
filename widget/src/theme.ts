/** Colors: validated before they reach any style, and text colors picked by contrast. */

const HEX = /^#[0-9A-Fa-f]{6}$/;

/** The palette the dashboard offers; every entry must stay readable (tested). */
export const PALETTE = [
  "#1E6FD9", "#0B7A75", "#2E7D32", "#C62828", "#6A1B9A", "#EF6C00", "#37474F", "#111827", "#F1F3F5", "#FFFFFF",
] as const;

export function safeColor(value: unknown, fallback: string): string {
  return typeof value === "string" && HEX.test(value) ? value : fallback;
}

function luminance(hex: string): number {
  const channel = (offset: number): number => {
    const c = parseInt(hex.slice(offset, offset + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
}

export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

/** Black or white, whichever reads better on `background`. */
export function readableTextColor(background: string): string {
  return contrast(background, "#FFFFFF") >= contrast(background, "#000000") ? "#FFFFFF" : "#000000";
}
