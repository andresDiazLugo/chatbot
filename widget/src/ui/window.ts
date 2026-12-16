import { ApiError } from "../api";
import type { Chat } from "../chat";
import type { Texts } from "../config";
import type { Appearance, ChatMessage } from "../types";
import { el } from "./dom";
import { renderIcon } from "./icons";

export interface ChatWindow {
  panel: HTMLElement;
  /** Loads the conversation the first time the window opens. */
  start(): Promise<void>;
  focusInput(): void;
}

export interface WindowDeps {
  doc: Document;
  appearance: Appearance;
  texts: Texts;
  chat: Chat;
  /** Greeting and suggested questions of the page the visitor is on. */
  page: () => { greeting: string | null; suggestedQuestions: readonly string[]; url: string; title: string };
  onClose: () => void;
}

export function createChatWindow(deps: WindowDeps): ChatWindow {
  const { doc, appearance, texts, chat } = deps;
  const win = appearance.window;

  const panel = el(doc, "div", "panel", { role: "dialog", "aria-label": win.title, hidden: true });
  const header = el(doc, "div", "header");
  if (win.avatar !== null) {
    const avatar = renderIcon(doc, win.avatar, "chat-1");
    avatar.classList.add("avatar");
    header.appendChild(avatar);
  }
  const titles = el(doc, "div", "titles");
  titles.appendChild(el(doc, "div", "title", {}, win.title));
  if (win.subtitle) titles.appendChild(el(doc, "div", "subtitle", {}, win.subtitle));
  header.appendChild(titles);
  const close = el(doc, "button", "close", { type: "button", "aria-label": texts.close }, "×");
  close.addEventListener("click", deps.onClose);
  header.appendChild(close);

  const log = el(doc, "div", "log", { role: "log", "aria-live": "polite", "aria-relevant": "additions" });
  const chips = el(doc, "div", "chips", { hidden: true });
  const form = el(doc, "form", "composer");
  const input = el(doc, "input", "input", {
    type: "text",
    maxlength: "1000",
    autocomplete: "off",
    "aria-label": win.input_placeholder,
    placeholder: win.input_placeholder,
  });
  const send = el(doc, "button", "send", { type: "submit" }, texts.send);
  form.append(input, send);
  panel.append(header, log, chips, form);
  if (appearance.show_powered_by) panel.appendChild(el(doc, "div", "powered", {}, texts.poweredBy));

  panel.addEventListener("keydown", (event) => {
    if (event.key === "Escape") deps.onClose();
  });

  const append = (role: "bot" | "visitor" | "notice", text: string): void => {
    log.appendChild(el(doc, "div", `msg ${role}`, {}, text));
    log.scrollTop = log.scrollHeight;
  };

  const hideChips = (): void => {
    chips.hidden = true;
    chips.replaceChildren();
  };

  const submit = async (text: string): Promise<void> => {
    const clean = text.trim();
    if (!clean) return;
    hideChips();
    append("visitor", clean);
    input.value = "";
    send.disabled = true;
    try {
      const page = deps.page();
      const reply = await chat.send(clean, { url: page.url, title: page.title });
      if (reply !== null) append("bot", reply.text);
      else append("notice", texts.error);
    } catch (error) {
      if (error instanceof ApiError && error.status === 429) append("notice", texts.slowDown);
      else if (error instanceof ApiError && (error.status === 403 || error.status === 404)) append("notice", texts.unavailable);
      else append("notice", texts.error);
    } finally {
      send.disabled = false;
    }
  };

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    void submit(input.value);
  });

  let started = false;
  return {
    panel,
    focusInput: () => input.focus(),
    async start() {
      if (started) return;
      started = true;
      let history: ChatMessage[] = [];
      try {
        history = await chat.history();
      } catch {
        append("notice", texts.unavailable);
        started = false; // try again the next time the window opens
        return;
      }
      for (const message of history) append(message.role === "visitor" ? "visitor" : "bot", message.text);
      if (history.length === 0) {
        const page = deps.page();
        append("bot", page.greeting ?? win.welcome_message);
        for (const question of page.suggestedQuestions) {
          const chip = el(doc, "button", "chip", { type: "button" }, question);
          chip.addEventListener("click", () => void submit(question));
          chips.appendChild(chip);
        }
        chips.hidden = chips.childElementCount === 0;
      }
    },
  };
}
