/**
 * Page patterns, with the same semantics as the backend (`widget/pages.py`) and checked against
 * the same vectors: path only, case-sensitive, trailing slash ignored, `*` inside one segment,
 * `**` across segments, no wildcard means an exact path. Matching is linear (no regular
 * expressions, no backtracking) because patterns are tenant-authored.
 */

function stripTrailingSlash(path: string): string {
  return path.length <= 1 ? path : path.replace(/\/+$/, "") || "/";
}

function tokens(pattern: string): string[] {
  return stripTrailingSlash(pattern)
    .split(/(\*\*|\*)/)
    .filter((part) => part !== "");
}

function globMatch(parts: string[], path: string): boolean {
  const size = path.length;
  let reach: boolean[] = new Array<boolean>(size + 1).fill(false);
  reach[0] = true;
  for (const token of parts) {
    const next: boolean[] = new Array<boolean>(size + 1).fill(false);
    if (token === "**") {
      let carry = false;
      for (let k = 0; k <= size; k += 1) {
        carry = carry || reach[k] === true;
        next[k] = carry;
      }
    } else if (token === "*") {
      let carry = false;
      for (let k = 0; k <= size; k += 1) {
        carry = reach[k] === true || (carry && path[k - 1] !== "/");
        next[k] = carry;
      }
    } else {
      for (let k = 0; k + token.length <= size; k += 1) {
        if (reach[k] === true && path.startsWith(token, k)) next[k + token.length] = true;
      }
    }
    reach = next;
  }
  return reach[size] === true;
}

export function matchPageRule<R extends { url_pattern: string }>(rules: readonly R[], pathname: string): R | null {
  const path = stripTrailingSlash(pathname || "/");
  return rules.find((rule) => globMatch(tokens(rule.url_pattern), path)) ?? null;
}
