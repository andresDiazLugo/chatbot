import type { Trigger } from "./types";

/**
 * Starts the page's triggers. Each fires at most once. Selectors are tenant configuration:
 * a bad one disables that trigger and never throws into the host page.
 * Returns a function that removes every listener and timer.
 */
export function startTriggers(triggers: readonly Trigger[], fire: (trigger: Trigger) => void, win: Window): () => void {
  const cleanups: (() => void)[] = [];
  const doc = win.document;

  for (const trigger of triggers) {
    let done = false;
    const once = (): void => {
      if (done) return;
      done = true;
      try {
        fire(trigger);
      } catch {
        /* never throw into the page */
      }
    };
    const listen = (target: EventTarget, type: string, handler: (event: Event) => void): void => {
      target.addEventListener(type, handler, true);
      cleanups.push(() => target.removeEventListener(type, handler, true));
    };

    switch (trigger.event) {
      case "CLICK": {
        const { selector } = trigger;
        listen(doc, "click", (event) => {
          try {
            const target = event.target as Element | null;
            if (target !== null && typeof target.closest === "function" && target.closest(selector)) once();
          } catch {
            done = true; // an invalid selector: this trigger is off
          }
        });
        break;
      }
      case "TIME_ON_PAGE": {
        const timer = win.setTimeout(once, trigger.seconds * 1000);
        cleanups.push(() => win.clearTimeout(timer));
        break;
      }
      case "SCROLL": {
        listen(win, "scroll", () => {
          const scrollable = doc.documentElement.scrollHeight - win.innerHeight;
          if (scrollable > 0 && (win.scrollY / scrollable) * 100 >= trigger.percent) once();
        });
        break;
      }
      case "EXIT_INTENT": {
        listen(doc, "mouseout", (event) => {
          const mouse = event as MouseEvent;
          if (mouse.relatedTarget === null && mouse.clientY <= 0) once();
        });
        break;
      }
    }
  }
  return () => {
    for (const cleanup of cleanups.splice(0)) cleanup();
  };
}
