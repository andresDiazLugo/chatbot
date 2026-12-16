import { createWidget } from "./widget";

/**
 * The entry point of widget.js:
 * `<script src="https://API/widget/v1/widget.js" data-key="pk_..." defer></script>`
 * The API is the origin the script itself was loaded from.
 */
(function bootstrap(): void {
  try {
    const script = document.currentScript as HTMLScriptElement | null;
    const key = script?.getAttribute("data-key") ?? "";
    if (!script || !key || !script.src) return;
    const apiBase = new URL(script.src).origin + "/widget/v1";
    createWidget({ key, apiBase, win: window, fetchFn: (input, init) => window.fetch(input, init) });
  } catch {
    /* never throw into the host page */
  }
})();
