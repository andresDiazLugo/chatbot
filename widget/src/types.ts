/** The public configuration served by GET /widget/v1/config. */

export type Size = "SMALL" | "MEDIUM" | "LARGE";
export type Icon = { kind: "PRESET"; name: string } | { kind: "URL"; url: string };

export type TriggerAction = "SHOW_LAUNCHER" | "OPEN_CHAT" | "SHOW_TEASER";
export type Trigger = (
  | { event: "CLICK"; selector: string }
  | { event: "TIME_ON_PAGE"; seconds: number }
  | { event: "SCROLL"; percent: number }
  | { event: "EXIT_INTENT" }
) & { action: TriggerAction; teaser_text?: string | null };

export interface Appearance {
  launcher: {
    shape: "CIRCLE" | "ROUNDED_SQUARE" | "BUBBLE" | "PILL";
    size: Size;
    icon: Icon;
    label: string | null;
    position: "BOTTOM_RIGHT" | "BOTTOM_LEFT";
    offset: { x: number; y: number };
  };
  window: {
    title: string;
    subtitle: string | null;
    avatar: Icon | null;
    welcome_message: string;
    input_placeholder: string;
    size: Size;
    corner_radius: number;
  };
  colors: { primary: string; background: string; bot_bubble: string; user_bubble: string };
  theme: "AUTO" | "LIGHT" | "DARK";
  font: "SYSTEM" | "SERIF" | "MONO";
  show_powered_by: boolean;
}

export interface PageRule {
  url_pattern: string;
  enabled: boolean;
  triggers: Trigger[];
  greeting: string | null;
  suggested_questions: string[];
}

export interface PublicConfig {
  appearance: Appearance;
  behavior: { activation: "ALWAYS" | "ON_EVENT"; triggers: Trigger[] };
  page_rules: PageRule[];
}

export interface ChatMessage {
  id: string;
  role: "visitor" | "bot";
  text: string;
  created_at: string;
}
