import type { Icon } from "../types";
import { el } from "./dom";

const SVG = "http://www.w3.org/2000/svg";

/** Built-in icons: 24x24 outlines drawn with the current text color. */
const PRESETS: Record<string, string> = {
  "chat-1": "M4 5h16v11H9l-5 4z",
  "chat-2": "M5 4h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-7l-5 4v-4H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z",
  "chat-3": "M12 3a9 8 0 1 0 0 16h1l5 3v-4.5A8 8 0 0 0 12 3z",
  message: "M3 6h18v12H3zM3 7l9 7 9-7",
  help: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.4-1 .9-1 1.7M12 17h.01",
  question: "M9 8.5a3 3 0 1 1 4.5 2.6c-1 .6-1.5 1.2-1.5 2.4M12 17h.01",
  sparkle: "M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2z",
  headset: "M4 14v-2a8 8 0 0 1 16 0v2M4 14h3v5H4zM17 14h3v5h-3zM20 19c0 2-3 2-6 2",
};

export function renderIcon(doc: Document, icon: Icon | null, fallback = "chat-1"): Element {
  if (icon !== null && icon.kind === "URL" && /^https:\/\/\S+$/.test(icon.url)) {
    return el(doc, "img", "icon-img", { src: icon.url, alt: "", referrerpolicy: "no-referrer", loading: "lazy" });
  }
  const name = icon !== null && icon.kind === "PRESET" && icon.name in PRESETS ? icon.name : fallback;
  const svg = doc.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.8");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  const path = doc.createElementNS(SVG, "path");
  path.setAttribute("d", PRESETS[name] ?? PRESETS[fallback] ?? "");
  svg.appendChild(path);
  return svg;
}
