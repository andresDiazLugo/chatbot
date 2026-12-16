import { readableTextColor, safeColor } from "../theme";
import type { Appearance } from "../types";

const clamp = (value: unknown, min: number, max: number, fallback: number): number =>
  typeof value === "number" && Number.isFinite(value) ? Math.min(max, Math.max(min, Math.round(value))) : fallback;

const FONTS = {
  SYSTEM: 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
  SERIF: 'Georgia, "Times New Roman", serif',
  MONO: 'ui-monospace, "SF Mono", Menlo, Consolas, monospace',
} as const;
const LAUNCHER = { SMALL: 48, MEDIUM: 56, LARGE: 68 } as const;
const WINDOW = { SMALL: [320, 440], MEDIUM: [360, 520], LARGE: [400, 600] } as const;

export interface StyleOptions {
  dark: boolean;
}

/**
 * The stylesheet of the widget. Every value that comes from the configuration is validated
 * here (colors as #RRGGBB, numbers clamped, enums looked up), so configuration data can never
 * become arbitrary CSS.
 */
export function buildStyles(appearance: Appearance, options: StyleOptions): string {
  const { colors, launcher, window: win } = appearance;
  const primary = safeColor(colors.primary, "#1E6FD9");
  let background = safeColor(colors.background, "#FFFFFF");
  let botBubble = safeColor(colors.bot_bubble, "#F1F3F5");
  const userBubble = safeColor(colors.user_bubble, primary);
  if (options.dark) {
    if (background.toUpperCase() === "#FFFFFF") background = "#1B1D21";
    if (botBubble.toUpperCase() === "#F1F3F5") botBubble = "#2A2D33";
  }
  const font = FONTS[appearance.font] ?? FONTS.SYSTEM;
  const size = LAUNCHER[launcher.size] ?? LAUNCHER.MEDIUM;
  const [width, height] = WINDOW[win.size] ?? WINDOW.MEDIUM;
  const radius = clamp(win.corner_radius, 0, 32, 16);
  const x = clamp(launcher.offset.x, 0, 200, 20);
  const y = clamp(launcher.offset.y, 0, 200, 20);
  const side = launcher.position === "BOTTOM_LEFT" ? "left" : "right";
  const shapeRadius =
    launcher.shape === "CIRCLE" ? "50%" : launcher.shape === "ROUNDED_SQUARE" ? "16px" : launcher.shape === "PILL" ? "999px" : "50% 50% 50% 6px";
  const text = readableTextColor(background);
  const muted = text === "#FFFFFF" ? "#C5C9D0" : "#5B6470";

  return `
:host{all:initial}
*{box-sizing:border-box}
[hidden]{display:none!important}
.root{position:fixed;${side}:${x}px;bottom:${y}px;z-index:2147483000;font-family:${font};font-size:15px;line-height:1.4;color:${text};display:flex;flex-direction:column;align-items:${side === "left" ? "flex-start" : "flex-end"};gap:12px}
button{font:inherit;cursor:pointer}
button:focus-visible,input:focus-visible{outline:3px solid ${primary};outline-offset:2px}
.launcher{display:inline-flex;align-items:center;justify-content:center;gap:8px;min-width:${size}px;height:${size}px;padding:0 ${Math.round(size / 4)}px;border:0;border-radius:${shapeRadius};background:${primary};color:${readableTextColor(primary)};box-shadow:0 6px 20px rgba(0,0,0,.25);animation:pop .25s ease-out}
.launcher .icon,.launcher .icon-img{width:${Math.round(size * 0.46)}px;height:${Math.round(size * 0.46)}px;object-fit:contain}
.launcher-label{font-weight:600;white-space:nowrap}
.teaser{max-width:240px;padding:10px 14px;border:0;border-radius:14px;background:${background};color:${text};box-shadow:0 6px 20px rgba(0,0,0,.2);text-align:left;animation:pop .25s ease-out}
.panel{display:flex;flex-direction:column;width:min(${width}px,calc(100vw - 24px));height:min(${height}px,calc(100vh - ${y + size + 28}px));background:${background};border-radius:${radius}px;box-shadow:0 12px 40px rgba(0,0,0,.28);overflow:hidden;animation:pop .2s ease-out}
.header{display:flex;align-items:center;gap:10px;padding:14px 16px;background:${primary};color:${readableTextColor(primary)}}
.avatar{width:36px;height:36px;border-radius:50%;object-fit:cover;flex:none}
.titles{flex:1;min-width:0}
.title{font-weight:700;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.subtitle{font-size:12px;opacity:.9}
.close{border:0;background:transparent;color:inherit;font-size:22px;line-height:1;padding:4px 8px;border-radius:8px}
.log{flex:1;overflow-y:auto;padding:14px;display:flex;flex-direction:column;gap:8px}
.msg{max-width:82%;padding:9px 12px;border-radius:14px;white-space:pre-wrap;overflow-wrap:anywhere}
.msg.bot{align-self:flex-start;background:${botBubble};color:${readableTextColor(botBubble)}}
.msg.visitor{align-self:flex-end;background:${userBubble};color:${readableTextColor(userBubble)}}
.msg.notice{align-self:center;background:transparent;color:${muted};font-size:13px;text-align:center}
.chips{display:flex;flex-wrap:wrap;gap:6px;padding:0 14px 10px}
.chip{padding:6px 12px;border:1px solid ${primary};border-radius:999px;background:transparent;color:${text}}
form{display:flex;gap:8px;padding:10px 12px;border-top:1px solid ${botBubble}}
.input{flex:1;min-width:0;padding:10px 12px;border:1px solid ${muted};border-radius:10px;background:${background};color:${text};font:inherit}
.send{padding:0 14px;border:0;border-radius:10px;background:${primary};color:${readableTextColor(primary)};font-weight:600}
.send:disabled{opacity:.6;cursor:default}
.powered{padding:0 12px 8px;font-size:11px;text-align:center;color:${muted}}
@keyframes pop{from{opacity:0;transform:translateY(8px) scale(.97)}to{opacity:1;transform:none}}
@media (prefers-reduced-motion: reduce){*{animation:none!important;transition:none!important}}
`;
}
