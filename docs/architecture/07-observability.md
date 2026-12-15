# Observability and Execution Inspector

## Execution Inspector and observability

The administrative experience should include an **Execution Inspector** (also called Conversation Trace).

This is not intended to be a generic drag-and-drop workflow builder like n8n. Its purpose is to show what happened during a conversation or operation.

### Inspector capabilities

- Live view of an execution.
- Timeline or graph of processing stages.
- Deterministic router decisions.
- LangGraph node starts/completions.
- Tool calls and dependency relationships.
- Parallel branches and fan-in.
- Model/provider and token usage metadata.
- Latency per step.
- HTTP status and sanitized integration results.
- Errors, retries, and partial failures.
- Human handoff transitions.
- Historical execution view and replay of recorded events.

Node detail panels may show:

- Node/tool name and version.
- Connection group and endpoint (sanitized).
- HTTP method and status.
- Sanitized parameters and response summary.
- Duration and retry count.
- Model name and token usage.
- Structured routing result.
- Error category and safe diagnostic information.

Never show:

- Plaintext secrets or authorization headers.
- Unnecessary personal data.
- Private chain-of-thought.
- Raw untrusted payloads without sanitization and access controls.

### Normalized event model

Publish application-level events independent from LangGraph so deterministic routes, UI actions, background jobs, and future voice operations can also be inspected.

Illustrative event names:

```text
conversation.message.received
conversation.context.loaded
router.classification.completed
graph.node.started
graph.node.completed
llm.request.started
llm.request.completed
tool.execution.started
tool.execution.completed
tool.execution.failed
handoff.requested
handoff.assigned
handoff.resolved
conversation.response.generated
conversation.message.sent
```

Each event should include, as appropriate:

- `event_id`
- `workspace_id`
- `execution_id`
- `conversation_id`
- `contact_id`
- `event_type`
- `occurred_at`
- `sequence_number`
- `node_id` / `tool_id`
- `correlation_id` / `causation_id`
- Sanitized metadata

Do not force every event to contain every optional identifier. Define a versioned event schema.

### Delivery and persistence

Initial direction:

- PostgreSQL: durable event history and execution records.
- PostgreSQL `LISTEN/NOTIFY`: live distribution to SSE subscribers (Redis only if a measured need appears).
- SSE: initial server-to-dashboard live updates.
- OpenTelemetry: distributed traces, metrics, and correlation across backend/worker/provider boundaries.

SSE is sufficient for a primarily one-way live inspector. Do not add WebSockets unless a genuine bidirectional real-time requirement appears.

The UI must recover after disconnects by requesting events after its last known sequence number. Live pub/sub alone is not durable and must not be the only source of truth.

### Replay safety

Historical replay should replay the recorded visualization/events, not re-execute real tools by default. Re-running an old execution could create duplicate orders, payments, messages, or other irreversible side effects.
