import { vi } from "vitest";

export const API = "https://api.example.test/widget/v1";
export const KEY = "pk_test_key";

export interface Call {
  url: string;
  method: string;
  body: Record<string, unknown> | null;
  headers: Record<string, string>;
}

export type Handler = (call: Call) => { status?: number; body?: unknown; headers?: Record<string, string> };

export function baseConfig(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    appearance: {
      launcher: {
        shape: "CIRCLE",
        size: "MEDIUM",
        icon: { kind: "PRESET", name: "chat-1" },
        label: null,
        position: "BOTTOM_RIGHT",
        offset: { x: 20, y: 20 },
      },
      window: {
        title: "Barber Shop",
        subtitle: "We usually reply in a minute",
        avatar: null,
        welcome_message: "Hi! How can I help?",
        input_placeholder: "Write a message",
        size: "MEDIUM",
        corner_radius: 16,
      },
      colors: { primary: "#1E6FD9", background: "#FFFFFF", bot_bubble: "#F1F3F5", user_bubble: "#1E6FD9" },
      theme: "LIGHT",
      font: "SYSTEM",
      show_powered_by: true,
    },
    behavior: { activation: "ALWAYS", triggers: [] },
    page_rules: [],
    ...overrides,
  };
}

/** A fake backend. Unknown routes answer 404; pass `handlers` keyed by "METHOD /path". */
export function fakeApi(handlers: Record<string, Handler> = {}) {
  const calls: Call[] = [];
  const fetchFn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    const call: Call = {
      url,
      method,
      body: init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : null,
      headers: Object.fromEntries(Object.entries((init?.headers as Record<string, string>) ?? {})),
    };
    calls.push(call);
    const path = new URL(url).pathname.replace("/widget/v1", "");
    const handler = handlers[`${method} ${path}`];
    const answer = handler ? handler(call) : { status: 404, body: { error: { code: "nope", message: "no" } } };
    return new Response(JSON.stringify(answer.body ?? {}), {
      status: answer.status ?? 200,
      headers: { "Content-Type": "application/json", ...(answer.headers ?? {}) },
    });
  });
  return { fetchFn: fetchFn as unknown as typeof fetch, calls };
}

export const flush = async (times = 8): Promise<void> => {
  for (let i = 0; i < times; i += 1) await Promise.resolve();
  await new Promise((resolve) => setTimeout(resolve, 0));
};
