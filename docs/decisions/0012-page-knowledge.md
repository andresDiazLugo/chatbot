# ADR-0012: Page knowledge

- Status: Accepted
- Date: 2026-12-16

## Context

Tenants should not retype their website into the chatbot. A model can read a page and extract the facts a visitor may ask about, but a page is someone else's text: it must not reach visitors, or steer the chatbot, before a person has seen it. The full design is in [the page knowledge design](../superpowers/specs/2026-12-16-page-knowledge-design.md).

## Decision

- **Draft, then approve.** An analysis writes chunks as a draft revision. Only a person's approval makes them searchable. Re-analyzing keeps the active revision answering until the new one is approved, and approval swaps revisions in one transaction.
- **Found by topic, not by page.** The chatbot gets a platform tool, `knowledge.search`, that returns the best-matching active chunks of that chatbot. The chunks keep their source URL.
- **Retrieval with PostgreSQL full-text search** (a text-search configuration per source, from the workspace locale). The tables keep text and URL so a vector column and an embedding step can be added later without changing the API or the tool. Embeddings need a Postgres image with an extension and paid calls on every chunk and question, so they wait for evidence of failed searches ([AGENTS.md](../../AGENTS.md), rule 9).
- **Search matches any word and ignores accents.** The question is turned into a query where any of its words may match, and chunks matching more words rank first, because a visitor asks full questions and an AND of every word would find nothing. Text and question both pass through `unaccent` (a contrib extension bundled with PostgreSQL, created by a migration), so "cancion" finds "canción" in every language, not only where the stemmer happens to fold accents.
- **Starting an analysis replaces the page's unapproved draft.** The active revision keeps answering; a failed or cancelled analysis leaves it untouched. An analysis that has run for more than 5 minutes without finishing is treated as abandoned.
- **Trust boundary of the fetcher.** Only pages of an origin that one of the chatbot's web channels already allows, never an internal address, with the connection pinned to the address that was checked and every redirect re-checked.
- **Progress over the same request.** The analysis runs in the request that streams its events (SSE), section by section, because the worker arrives in MVP step 2. A disconnect cancels it and deletes the draft.
- **Page text and model output are data.** They are delimited, validated against a strict schema, never logged, and never decide tools or permissions.

## Alternatives

- **Knowledge by the visitor's page (a context per URL):** simpler, but a question about prices asked from the home page finds nothing.
- **Embeddings first:** better recall, but new infrastructure and cost before there is evidence they are needed.
- **A background job with polling:** needs the worker and a queue that do not exist yet.
- **Entering approved knowledge directly:** faster for the tenant, but one injected sentence on a page would reach every visitor.

## Consequences

- The tool registry gains a built-in tool that is offered when a chatbot has approved knowledge, without being listed in `enabled_tools`. The code decides this once per reply and checks it again when the model calls the tool; no chatbot configuration can add or remove the tool (`unknown_tools` still rejects `knowledge.search` there), and what it returns is data in a JSON string that cannot change the tools or their permissions.
- The `context_source` value `ANALYZED` planned for page rules is not used; manual page context stays as it is.
- The hand-written FAQ ("business knowledge" in the product definition) can reuse these tables later.

## Known limits

- **Addresses are tried in order.** The fetcher checks every address a host resolves to before any connection, then tries them in the order the resolver gave. A connection that is refused, unreachable or times out moves on to the next checked address; an HTTP answer, or a failure after connecting, is final. Every attempt is pinned to its own address with the host as SNI, and all attempts share the one total time limit. If none connects, the fetch fails with `fetch_failed`.
- **Long analyses.** `analysis_started_at` is not renewed, so an analysis that runs past the 5 minutes can be replaced by a second one of the same page. The first then ends as cancelled; chunks it wrote in between are not searchable and go away with the page.
- **Cost is recorded, not capped.** Each source stores its tokens and cost; the limits are analyses per hour and pages per plan.
