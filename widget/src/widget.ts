import { Api } from "./api";
import { Chat } from "./chat";
import { textsFor, viewFor, type PageView } from "./config";
import { Store } from "./store";
import { startTriggers } from "./triggers";
import type { PublicConfig, Trigger } from "./types";
import { el } from "./ui/dom";
import { createLauncher, type Launcher } from "./ui/launcher";
import { buildStyles } from "./ui/styles";
import { createChatWindow, type ChatWindow } from "./ui/window";

export interface WidgetOptions {
  key: string;
  /** The API root, e.g. `https://api.example.com/widget/v1`: the origin the script came from. */
  apiBase: string;
  win: Window;
  fetchFn: typeof fetch;
}

export interface Widget {
  /** Resolves once the configuration was loaded (or failed: the widget then stays hidden). */
  ready: Promise<void>;
  destroy(): void;
}

interface Controls {
  open(): void;
  close(): void;
  show(): void;
  hide(): void;
}

const WATCH_URL_MS = 1000;
const MAX_PAGE_URL = 500;

/** Starts the widget. Nothing here may throw into the host page. */
export function createWidget(options: WidgetOptions): Widget {
  const { win, key } = options;
  const doc = win.document;
  const api = new Api(options.apiBase, key, options.fetchFn);
  const store = new Store(() => win.localStorage, key);
  const chat = new Chat(api, store, win);
  const texts = textsFor(doc.documentElement.lang || win.navigator.language || "en");

  let config: PublicConfig | null = null;
  let view: PageView | null = null;
  let host: HTMLElement | null = null;
  let launcher: Launcher | null = null;
  let chatWindow: ChatWindow | null = null;
  let stopTriggers: () => void = () => undefined;
  let stopWatching: () => void = () => undefined;
  let triggered = false;
  let manualShow = false;
  let manualHide = false;
  let opened = false;
  let lastPath = "";
  let destroyed = false;

  const pageInfo = (): { url: string; title: string } => {
    const url = win.location.origin + win.location.pathname;
    return { url: url.length <= MAX_PAGE_URL ? url : "", title: (doc.title || "").slice(0, 200) };
  };

  const render = (): void => {
    if (launcher === null || view === null || config === null) return;
    const visible =
      view.enabled &&
      !manualHide &&
      (config.behavior.activation === "ALWAYS" || triggered || manualShow || opened);
    launcher.button.hidden = !visible;
    if (!visible) {
      launcher.teaser.hidden = true;
      if (opened) closeChat(false);
    }
  };

  const openChat = (): void => {
    if (chatWindow === null || launcher === null || view === null || !view.enabled) return;
    opened = true;
    launcher.teaser.hidden = true;
    chatWindow.panel.hidden = false;
    launcher.setExpanded(true);
    render();
    void chatWindow.start().then(() => chatWindow?.focusInput());
    chatWindow.focusInput();
  };

  const closeChat = (restoreFocus = true): void => {
    if (chatWindow === null || launcher === null) return;
    opened = false;
    chatWindow.panel.hidden = true;
    launcher.setExpanded(false);
    if (restoreFocus) launcher.button.focus();
  };

  const fire = (trigger: Trigger): void => {
    triggered = true;
    if (trigger.action === "SHOW_TEASER" && launcher !== null && trigger.teaser_text) {
      launcher.teaser.textContent = trigger.teaser_text;
      launcher.teaser.hidden = false;
    }
    render();
    if (trigger.action === "OPEN_CHAT") openChat();
  };

  const evaluate = (): void => {
    if (config === null) return;
    lastPath = win.location.pathname;
    view = viewFor(config, lastPath);
    stopTriggers();
    if (!opened) triggered = false;
    stopTriggers = startTriggers(view.triggers, fire, win);
    render();
  };

  const build = (loaded: PublicConfig): void => {
    const dark =
      loaded.appearance.theme === "DARK" ||
      (loaded.appearance.theme === "AUTO" && (win.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false));
    host = el(doc, "div", "", { "data-microhub": "" });
    const shadow = host.attachShadow({ mode: "open" });
    const style = el(doc, "style");
    style.textContent = buildStyles(loaded.appearance, { dark });
    const root = el(doc, "div", "root");
    launcher = createLauncher(doc, loaded.appearance, texts, () => (opened ? closeChat() : openChat()));
    chatWindow = createChatWindow({
      doc,
      appearance: loaded.appearance,
      texts,
      chat,
      page: () => ({
        greeting: view?.greeting ?? null,
        suggestedQuestions: view?.suggestedQuestions ?? [],
        ...pageInfo(),
      }),
      onClose: () => closeChat(),
    });
    root.append(chatWindow.panel, launcher.teaser, launcher.button);
    shadow.append(style, root);
    doc.body.appendChild(host);
  };

  const watchUrl = (): void => {
    const check = (): void => {
      if (win.location.pathname !== lastPath) evaluate();
    };
    const timer = win.setInterval(check, WATCH_URL_MS);
    win.addEventListener("popstate", check);
    win.addEventListener("hashchange", check);
    stopWatching = () => {
      win.clearInterval(timer);
      win.removeEventListener("popstate", check);
      win.removeEventListener("hashchange", check);
    };
  };

  const controls: Controls = {
    open: openChat,
    close: () => closeChat(),
    show: () => {
      manualHide = false;
      manualShow = true;
      render();
    },
    hide: () => {
      manualHide = true;
      render();
    },
  };
  (win as unknown as { MicroHub: Controls }).MicroHub = controls;

  const ready = (async (): Promise<void> => {
    try {
      config = await api.config();
      if (destroyed) return;
      build(config);
      evaluate();
      watchUrl();
    } catch {
      /* the server is down or the key is wrong: no launcher, and nothing thrown into the page */
    }
  })();

  return {
    ready,
    destroy() {
      destroyed = true;
      stopTriggers();
      stopWatching();
      host?.remove();
      delete (win as unknown as { MicroHub?: Controls }).MicroHub;
    },
  };
}
