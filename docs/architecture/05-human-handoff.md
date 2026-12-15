# Human handoff

## Human handoff and advisor workflow

Human handoff is a product capability, not just a notification.

When a user asks for a human or the assistant determines that escalation is required:

1. The conversation engine requests a handoff through an application service.
2. The service creates a `HandoffRequest`.
3. The conversation enters a state such as `WAITING_FOR_AGENT`.
4. Eligible advisors are identified using workspace membership, permissions, teams, availability, and routing policy.
5. Notifications are dispatched asynchronously (push and email initially).
6. An advisor accepts or is assigned the request.
7. The conversation is handled by the human.
8. The advisor closes the handoff or returns the conversation to the assistant.
9. All transitions are recorded as events.

Possible initial statuses:

```text
PENDING
NOTIFIED
ASSIGNED
IN_PROGRESS
WAITING_FOR_CUSTOMER
RESOLVED
CANCELLED
EXPIRED
```

The exact state machine should be finalized before implementation.

### Important behavior

- Once a conversation is assigned to a human, the assistant must not continue responding automatically unless an explicit policy allows it.
- Handoff assignment must prevent accidental double ownership. Use transactions/locking or another concurrency-safe strategy.
- Notification delivery must be retryable and idempotent.
- Push/email delivery failure must not erase the handoff request.
- Advisors must only see conversations they are authorized to handle.
- Handoff events must be visible in the conversation timeline and execution inspector.

Future capabilities may include queues, departments, advisor availability, routing rules, SLA, priority, and reassignment.

