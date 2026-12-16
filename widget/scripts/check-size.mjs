import { readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";

const BUDGET_BYTES = 40 * 1024; // the whole script, gzipped
const file = new URL("../dist/widget.js", import.meta.url);
const gzipped = gzipSync(readFileSync(file), { level: 9 }).length;
console.log(`widget.js: ${(gzipped / 1024).toFixed(1)} KB gzipped (budget ${BUDGET_BYTES / 1024} KB)`);
if (gzipped > BUDGET_BYTES) {
  console.error("widget.js is over its size budget");
  process.exit(1);
}
