import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createWidget } from "../src/widget";
import { API, KEY, baseConfig, fakeApi, flush, type Handler } from "./helpers";

const host = (): HTMLElement | null => document.querySelector("[data-microhub]");
const shadow = (): ShadowRoot => host()!.shadowRoot!;
const launcher = (): HTMLButtonElement | null => shadow().querySelector("button.launcher");

const okRoutes = (config: Record<string, unknown> = baseConfig()): Record<string, Handler> => ({
  "GET /config": () => ({ body: config }),
  "POST /visitors": () => ({ status: 201, body: { token: "mhv_abc" } }),
  "GET /messages": () => ({ body: { messages: [] } }),
  "POST /messages": (call) => ({
    body: {
      message: {
        id: "m2",
        role: "bot",
        text: `echo: ${String(call.body?.text)}`,
        created_at: "2026-12-16T10:00:00+00:00",
      },
    },
  }),
});

let current: { destroy(): void } | null = null;

async function start(routes = okRoutes(), path = "/") {
  window.history.replaceState({}, "", path);
  const api = fakeApi(routes);
  const widget = createWidget({ key: KEY, apiBase: API, win: window, fetchFn: api.fetchFn });
  current = widget;
  await widget.ready;
  await flush();
  return { api, widget };
}

describe("widget", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
    window.localStorage.clear();
  });
  afterEach(() => {
    current?.destroy();
    current = null;
    host()?.remove();
    vi.useRealTimers();
  });

  it("ALWAYS shows the launcher", async () => {
    await start();
    expect(launcher()).not.toBeNull();
    expect(launcher()!.hidden).toBe(false);
  });

  it("ON_EVENT hides the launcher until the trigger fires", async () => {
    const config = baseConfig({
      behavior: { activation: "ON_EVENT", triggers: [{ event: "CLICK", selector: "#hero", action: "SHOW_LAUNCHER" }] },
    });
    document.body.innerHTML = `<img id="hero">`;
    await start(okRoutes(config));
    expect(launcher()!.hidden).toBe(true);
    document.getElementById("hero")!.click();
    expect(launcher()!.hidden).toBe(false);
  });

  it("a page rule can hide the chat on a page and its triggers override the default", async () => {
    const config = baseConfig({
      page_rules: [{ url_pattern: "/checkout/**", enabled: false, triggers: [], greeting: null, suggested_questions: [] }],
    });
    await start(okRoutes(config), "/checkout/pay");
    expect(launcher()!.hidden).toBe(true);
  });

  it("re-evaluates the page rules when the URL changes without a reload", async () => {
    vi.useFakeTimers();
    const config = baseConfig({
      page_rules: [{ url_pattern: "/checkout/**", enabled: false, triggers: [], greeting: null, suggested_questions: [] }],
    });
    window.history.replaceState({}, "", "/home");
    const api = fakeApi(okRoutes(config));
    const widget = createWidget({ key: KEY, apiBase: API, win: window, fetchFn: api.fetchFn });
    current = widget;
    await vi.advanceTimersByTimeAsync(10);
    await widget.ready;
    expect(launcher()!.hidden).toBe(false);
    window.history.pushState({}, "", "/checkout/pay");
    await vi.advanceTimersByTimeAsync(1500);
    expect(launcher()!.hidden).toBe(true);
    window.history.pushState({}, "", "/home");
    await vi.advanceTimersByTimeAsync(1500);
    expect(launcher()!.hidden).toBe(false);
  });

  it("everything lives in a shadow root and only window.MicroHub is added to the page", async () => {
    const before = new Set(Object.getOwnPropertyNames(window));
    await start();
    const added = Object.getOwnPropertyNames(window).filter((name) => !before.has(name));
    expect(added).toEqual(["MicroHub"]);
    expect(document.body.children).toHaveLength(1);
    expect(host()!.shadowRoot).not.toBeNull();
    expect(document.querySelector("button.launcher")).toBeNull();
    expect(document.head.querySelector("style")).toBeNull();
  });

  it("tenant texts and visitor messages with <script> are text, not HTML", async () => {
    const config = baseConfig();
    (config.appearance as { window: Record<string, unknown> }).window.title = "<img src=x onerror=alert(1)>";
    const routes = okRoutes(config);
    routes["POST /messages"] = () => ({
      body: { message: { id: "m3", role: "bot", text: "<script>alert(2)</script>", created_at: "2026-12-16T10:00:00+00:00" } },
    });
    await start(routes);
    launcher()!.click();
    await flush();
    const input = shadow().querySelector<HTMLInputElement>("input.input")!;
    input.value = "<script>alert(1)</script>";
    shadow().querySelector<HTMLFormElement>("form")!.dispatchEvent(new Event("submit", { cancelable: true }));
    await flush();
    expect(shadow().querySelector("script")).toBeNull();
    expect(shadow().querySelector("img[src='x']")).toBeNull();
    const text = shadow().textContent ?? "";
    expect(text).toContain("<img src=x onerror=alert(1)>");
    expect(text).toContain("<script>alert(1)</script>");
    expect(text).toContain("<script>alert(2)</script>");
  });

  it("a network failure leaves no launcher and throws nothing", async () => {
    window.history.replaceState({}, "", "/");
    const fetchFn = vi.fn(async () => {
      throw new TypeError("network down");
    }) as unknown as typeof fetch;
    const widget = createWidget({ key: KEY, apiBase: API, win: window, fetchFn });
    current = widget;
    await expect(widget.ready).resolves.toBeUndefined();
    expect(host()?.shadowRoot?.querySelector("button.launcher") ?? null).toBeNull();
  });

  it("Escape closes the window and focus returns to the launcher", async () => {
    await start();
    launcher()!.click();
    await flush();
    const panel = shadow().querySelector<HTMLElement>(".panel")!;
    expect(panel.hidden).toBe(false);
    panel.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    expect(panel.hidden).toBe(true);
    expect(shadow().activeElement).toBe(launcher());
  });

  it("new messages are announced in an aria-live region", async () => {
    await start();
    launcher()!.click();
    await flush();
    const log = shadow().querySelector("[role='log']")!;
    expect(log.getAttribute("aria-live")).toBe("polite");
    shadow().querySelector<HTMLInputElement>("input.input")!.value = "hello";
    shadow().querySelector<HTMLFormElement>("form")!.dispatchEvent(new Event("submit", { cancelable: true }));
    await flush();
    expect(log.textContent).toContain("echo: hello");
  });

  it("reduced motion disables animations", async () => {
    await start();
    const css = shadow().querySelector("style")!.textContent ?? "";
    expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\)[^}]*\{[^}]*animation:\s*none/);
  });

  it("keeps the conversation after a reload: the visitor token is reused and history loaded", async () => {
    const first = await start();
    launcher()!.click();
    await flush();
    expect(first.api.calls.filter((c) => c.url.includes("/visitors"))).toHaveLength(1);
    first.widget.destroy();

    const routes = okRoutes();
    routes["GET /messages"] = () => ({
      body: { messages: [{ id: "m1", role: "visitor", text: "earlier question", created_at: "2026-12-16T09:00:00+00:00" }] },
    });
    const second = await start(routes);
    launcher()!.click();
    await flush();
    expect(second.api.calls.filter((c) => c.url.includes("/visitors"))).toHaveLength(0);
    expect(shadow().textContent).toContain("earlier question");
    expect(second.api.calls.find((c) => c.method === "GET" && c.url.includes("/messages"))!.headers.Authorization).toBe(
      "Bearer mhv_abc",
    );
  });

  it("no request goes to a host other than the script's own API", async () => {
    const config = baseConfig();
    (config.appearance as { launcher: Record<string, unknown> }).launcher.icon = {
      kind: "URL",
      url: "https://cdn.example.test/icon.png",
    };
    const { api } = await start(okRoutes(config));
    launcher()!.click();
    await flush();
    shadow().querySelector<HTMLInputElement>("input.input")!.value = "hi";
    shadow().querySelector<HTMLFormElement>("form")!.dispatchEvent(new Event("submit", { cancelable: true }));
    await flush();
    expect(api.calls.length).toBeGreaterThan(2);
    for (const call of api.calls) expect(call.url.startsWith(API + "/")).toBe(true);
  });

  it("sends the page url and title, and a stable client_message_id", async () => {
    const { api } = await start(okRoutes(), "/services/hair");
    document.title = "Hair cuts";
    launcher()!.click();
    await flush();
    shadow().querySelector<HTMLInputElement>("input.input")!.value = "price?";
    shadow().querySelector<HTMLFormElement>("form")!.dispatchEvent(new Event("submit", { cancelable: true }));
    await flush();
    const sent = api.calls.find((c) => c.method === "POST" && c.url.endsWith("/messages"))!;
    expect(sent.body).toMatchObject({ key: KEY, text: "price?", page: { title: "Hair cuts" } });
    expect(String((sent.body!.page as { url: string }).url)).toContain("/services/hair");
    expect(String(sent.body!.client_message_id)).toMatch(/^[A-Za-z0-9_-]{1,100}$/);
  });

  it("a rate limit shows a friendly message instead of throwing", async () => {
    const routes = okRoutes();
    routes["POST /messages"] = () => ({
      status: 429,
      headers: { "Retry-After": "30" },
      body: { error: { code: "rate_limited", message: "Too many requests" } },
    });
    await start(routes);
    launcher()!.click();
    await flush();
    shadow().querySelector<HTMLInputElement>("input.input")!.value = "hi";
    shadow().querySelector<HTMLFormElement>("form")!.dispatchEvent(new Event("submit", { cancelable: true }));
    await flush();
    expect(shadow().querySelector("[role='log']")!.textContent).toMatch(/wait|espera/i);
  });

  it("sends no cookies and no referrer to the API", async () => {
    const { api } = await start();
    launcher()!.click();
    await flush();
    const inits = (api.fetchFn as unknown as { mock: { calls: [unknown, RequestInit][] } }).mock.calls.map((c) => c[1]);
    expect(inits.length).toBeGreaterThan(1);
    for (const init of inits) {
      expect(init.credentials).toBe("omit");
      expect(init.referrerPolicy).toBe("no-referrer");
    }
  });

  it("closes an open chat when the visitor reaches a page where the chat is disabled", async () => {
    vi.useFakeTimers();
    const config = baseConfig({
      page_rules: [{ url_pattern: "/checkout/**", enabled: false, triggers: [], greeting: null, suggested_questions: [] }],
    });
    window.history.replaceState({}, "", "/home");
    const api = fakeApi(okRoutes(config));
    const widget = createWidget({ key: KEY, apiBase: API, win: window, fetchFn: api.fetchFn });
    current = widget;
    await vi.advanceTimersByTimeAsync(10);
    await widget.ready;
    launcher()!.click();
    await vi.advanceTimersByTimeAsync(10);
    expect(shadow().querySelector<HTMLElement>(".panel")!.hidden).toBe(false);
    window.history.pushState({}, "", "/checkout/pay");
    await vi.advanceTimersByTimeAsync(1500);
    expect(shadow().querySelector<HTMLElement>(".panel")!.hidden).toBe(true);
  });

  it("MicroHub.open/close/show/hide drive the widget", async () => {
    const { widget } = await start();
    const api = (window as unknown as { MicroHub: Record<string, () => void> }).MicroHub;
    expect(Object.keys(api).sort()).toEqual(["close", "hide", "open", "show"]);
    api.hide!();
    expect(launcher()!.hidden).toBe(true);
    api.show!();
    expect(launcher()!.hidden).toBe(false);
    api.open!();
    await flush();
    expect(shadow().querySelector<HTMLElement>(".panel")!.hidden).toBe(false);
    api.close!();
    expect(shadow().querySelector<HTMLElement>(".panel")!.hidden).toBe(true);
    widget.destroy();
  });

  it("untrusted appearance values cannot reach the styles", async () => {
    const config = baseConfig();
    (config.appearance as { colors: Record<string, unknown> }).colors.primary = "red;} .panel{display:none";
    await start(okRoutes(config));
    const css = shadow().querySelector("style")!.textContent ?? "";
    expect(css).not.toContain("red;}");
    expect(css).not.toContain(".panel{display:none");
  });
});
