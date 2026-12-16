import { describe, expect, it } from "vitest";
import { matchPageRule } from "../src/pages";

import vectors from "../test-vectors/page-patterns.json";

describe("page patterns", () => {
  it.each(vectors.cases)("matches the shared vectors: $name", ({ pattern, path, match }) => {
    expect(matchPageRule([{ url_pattern: pattern }], path) !== null).toBe(match);
  });

  it("the first matching rule wins", () => {
    const rules = [{ url_pattern: "/a" }, { url_pattern: "/**" }, { url_pattern: "/b" }];
    expect(matchPageRule(rules, "/b")).toBe(rules[1]);
  });

  it("many double stars finish fast (no backtracking)", () => {
    const pattern = "/" + Array(8).fill("**").join("/") + "/x";
    const path = "/" + Array(60).fill("a").join("/");
    const started = Date.now();
    expect(matchPageRule([{ url_pattern: pattern }], path)).toBeNull();
    expect(Date.now() - started).toBeLessThan(500);
  });
});
