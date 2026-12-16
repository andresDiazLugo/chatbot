import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    environment: "jsdom",
    environmentOptions: { jsdom: { url: "https://shop.example.test/" } },
    include: ["test/**/*.test.ts"],
    setupFiles: ["test/setup.ts"],
  },
});
