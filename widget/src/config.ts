import { matchPageRule } from "./pages";
import type { PageRule, PublicConfig, Trigger } from "./types";

export interface PageView {
  rule: PageRule | null;
  /** The chat is allowed on this page. */
  enabled: boolean;
  triggers: readonly Trigger[];
  greeting: string | null;
  suggestedQuestions: readonly string[];
}

/** What applies on `pathname`: the first matching rule overrides the channel's defaults. */
export function viewFor(config: PublicConfig, pathname: string): PageView {
  const rule = matchPageRule(config.page_rules, pathname);
  const own = rule !== null && rule.triggers.length > 0;
  return {
    rule,
    enabled: rule === null || rule.enabled,
    triggers: own ? rule.triggers : config.behavior.triggers,
    greeting: rule?.greeting ?? null,
    suggestedQuestions: rule?.suggested_questions ?? [],
  };
}

export interface Texts {
  open: string;
  close: string;
  send: string;
  typing: string;
  error: string;
  unavailable: string;
  slowDown: string;
  poweredBy: string;
}

const EN: Texts = {
  open: "Open chat",
  close: "Close chat",
  send: "Send",
  typing: "Typing…",
  error: "We could not send your message. Please try again.",
  unavailable: "The chat is not available right now.",
  slowDown: "Too many messages. Please wait a moment.",
  poweredBy: "Powered by MicroHub",
};

const ES: Texts = {
  open: "Abrir chat",
  close: "Cerrar chat",
  send: "Enviar",
  typing: "Escribiendo…",
  error: "No pudimos enviar tu mensaje. Intenta de nuevo.",
  unavailable: "El chat no está disponible en este momento.",
  slowDown: "Demasiados mensajes. Espera un momento.",
  poweredBy: "Con tecnología de MicroHub",
};

export function textsFor(language: string): Texts {
  return language.toLowerCase().startsWith("es") ? ES : EN;
}
