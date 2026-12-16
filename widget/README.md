# widget

The embeddable web chat script. It builds one file, `dist/widget.js`, which the backend serves at `/widget/v1/widget.js`. See the [design](../docs/superpowers/specs/2026-12-16-web-chat-widget-design.md) and [ADR-0011](../docs/decisions/0011-web-chat-widget.md).

A tenant embeds it with one tag; the API is the origin the script was loaded from:

```html
<script src="https://API_HOST/widget/v1/widget.js" data-key="pk_..." defer></script>
```

## Commands

```bash
npm ci
npm run check   # typecheck, tests, build and the gzip size budget (40 KB)
npm test        # vitest + jsdom
npm run build   # writes dist/widget.js (not committed)
```

The backend reads the bundle from `WIDGET_DIST_DIR` (default `../widget/dist`). Without a build it answers `404 widget_not_built`.

## How it behaves

- Everything lives in a Shadow DOM under one host element. The only global added to the page is `window.MicroHub` with `open()`, `close()`, `show()` and `hide()`.
- It sends no cookies and talks only to its own API. Icon and avatar images are the one exception: a tenant may configure an `https` image URL, which the browser loads without a referrer.
- Texts from the configuration and from visitors are always set as text, never parsed as HTML. Colors, sizes and fonts are validated before they reach a style.
- Any failure (server down, wrong key, blocked storage) leaves the page untouched: no launcher and nothing thrown.
- Page rules use the same pattern semantics as the backend, pinned by [`test-vectors/page-patterns.json`](test-vectors/page-patterns.json), which both test suites read.

## Layout

| Path | Contents |
|---|---|
| `src/widget.ts` | Lifecycle: configuration, page rules, triggers, open and close |
| `src/api.ts`, `src/chat.ts`, `src/store.ts` | The API client, the visitor and conversation protocol, localStorage |
| `src/pages.ts`, `src/triggers.ts`, `src/config.ts` | Page patterns, activation triggers, per-page view and default texts |
| `src/theme.ts`, `src/ui/` | Colors and contrast, the launcher, the chat window and the styles |
