"""Domain events: how a module announces that something happened.

The publisher never knows who listens. Example: ``appointments`` publishes
``AppointmentCompleted``; ``finance`` subscribes to it and records the income.

This in-process bus runs handlers immediately, inside the same request. It is not
durable: if the process stops, pending reactions are lost. Events that cause side
effects in another module must move to the transactional outbox (ADR-0002) when the
first one is implemented.
"""

from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import Field

from app.shared.contracts import Contract


class DomainEvent(Contract):
    """Base class for events. Subclasses add their own typed fields."""

    event_id: UUID = Field(default_factory=uuid4)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    workspace_id: UUID


type EventHandler[E: DomainEvent] = Callable[[E], Awaitable[None]]


class EventBus:
    """Delivers each published event to the handlers subscribed to its exact type."""

    def __init__(self) -> None:
        self._handlers: defaultdict[type[DomainEvent], list[EventHandler[Any]]] = defaultdict(list)

    def subscribe[E: DomainEvent](self, event_type: type[E], handler: EventHandler[E]) -> None:
        self._handlers[event_type].append(handler)

    async def publish(self, event: DomainEvent) -> None:
        for handler in self._handlers[type(event)]:
            await handler(event)
