import { describe, expect, it } from "vitest";
import { PALETTE, contrast, readableTextColor, safeColor } from "../src/theme";

describe("theme", () => {
  it.each([...PALETTE, "#000000", "#FFFFFF", "#777777", "#808080", "#FFFF00", "#0000FF"])(
    "readableTextColor passes contrast 4.5 on %s",
    (background) => {
      expect(contrast(background, readableTextColor(background))).toBeGreaterThanOrEqual(4.5);
    },
  );

  it("refuses anything that is not #RRGGBB, so a color cannot inject CSS", () => {
    expect(safeColor("red; } body { display:none", "#112233")).toBe("#112233");
    expect(safeColor("url(https://evil.test)", "#112233")).toBe("#112233");
    expect(safeColor("#abcdef", "#112233")).toBe("#abcdef");
  });
});
