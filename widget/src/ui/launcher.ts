import type { Texts } from "../config";
import type { Appearance } from "../types";
import { el } from "./dom";
import { renderIcon } from "./icons";

export interface Launcher {
  button: HTMLButtonElement;
  teaser: HTMLButtonElement;
  setExpanded(expanded: boolean): void;
}

export function createLauncher(doc: Document, appearance: Appearance, texts: Texts, onClick: () => void): Launcher {
  const { launcher } = appearance;
  const label = launcher.label ?? (launcher.shape === "PILL" ? appearance.window.title : null);
  const button = el(doc, "button", "launcher", {
    type: "button",
    "aria-label": label ?? texts.open,
    "aria-expanded": "false",
  });
  button.appendChild(renderIcon(doc, launcher.icon));
  if (label !== null) button.appendChild(el(doc, "span", "launcher-label", {}, label));
  button.addEventListener("click", onClick);

  const teaser = el(doc, "button", "teaser", { type: "button", hidden: true });
  teaser.addEventListener("click", onClick);

  return {
    button,
    teaser,
    setExpanded: (expanded) => button.setAttribute("aria-expanded", String(expanded)),
  };
}
