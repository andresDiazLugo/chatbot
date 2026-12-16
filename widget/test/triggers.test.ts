import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { startTriggers } from "../src/triggers";
import type { Trigger } from "../src/types";

const action = { action: "SHOW_LAUNCHER" } as const;

describe("triggers", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    document.body.innerHTML = `<img id="hero" class="x"><p id="other"></p>`;
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("CLICK fires when an element matching the selector (or inside it) is clicked", () => {
    const fired = vi.fn();
    startTriggers([{ event: "CLICK", selector: "#hero", ...action }], fired, window);
    document.getElementById("other")!.click();
    expect(fired).not.toHaveBeenCalled();
    document.getElementById("hero")!.click();
    expect(fired).toHaveBeenCalledTimes(1);
  });

  it("TIME_ON_PAGE fires after the seconds and only once", () => {
    const fired = vi.fn();
    startTriggers([{ event: "TIME_ON_PAGE", seconds: 5, ...action }], fired, window);
    vi.advanceTimersByTime(4900);
    expect(fired).not.toHaveBeenCalled();
    vi.advanceTimersByTime(200);
    vi.advanceTimersByTime(10_000);
    expect(fired).toHaveBeenCalledTimes(1);
  });

  it("SCROLL fires once the page is scrolled that far", () => {
    const fired = vi.fn();
    Object.defineProperty(document.documentElement, "scrollHeight", { value: 2000, configurable: true });
    Object.defineProperty(window, "innerHeight", { value: 1000, configurable: true });
    startTriggers([{ event: "SCROLL", percent: 50, ...action }], fired, window);
    Object.defineProperty(window, "scrollY", { value: 400, configurable: true });
    window.dispatchEvent(new Event("scroll"));
    expect(fired).not.toHaveBeenCalled();
    Object.defineProperty(window, "scrollY", { value: 500, configurable: true });
    window.dispatchEvent(new Event("scroll"));
    expect(fired).toHaveBeenCalledTimes(1);
  });

  it("EXIT_INTENT fires when the pointer leaves through the top of the page", () => {
    const fired = vi.fn();
    startTriggers([{ event: "EXIT_INTENT", ...action }], fired, window);
    document.dispatchEvent(new MouseEvent("mouseout", { clientY: 300, relatedTarget: null }));
    expect(fired).not.toHaveBeenCalled();
    document.dispatchEvent(new MouseEvent("mouseout", { clientY: 0, relatedTarget: null }));
    expect(fired).toHaveBeenCalledTimes(1);
  });

  it("a bad selector disables only that trigger and throws nothing", () => {
    const fired = vi.fn();
    const triggers: Trigger[] = [
      { event: "CLICK", selector: "###[", ...action },
      { event: "CLICK", selector: "#hero", ...action },
    ];
    expect(() => startTriggers(triggers, fired, window)).not.toThrow();
    expect(() => document.getElementById("hero")!.click()).not.toThrow();
    expect(fired).toHaveBeenCalledTimes(1);
  });

  it("stop removes every listener and timer", () => {
    const fired = vi.fn();
    const stop = startTriggers(
      [
        { event: "CLICK", selector: "#hero", ...action },
        { event: "TIME_ON_PAGE", seconds: 1, ...action },
      ],
      fired,
      window,
    );
    stop();
    document.getElementById("hero")!.click();
    vi.advanceTimersByTime(5000);
    expect(fired).not.toHaveBeenCalled();
  });
});
