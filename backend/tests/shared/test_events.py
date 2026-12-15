from uuid import uuid4

from app.shared.events import DomainEvent, EventBus


class SomethingHappened(DomainEvent):
    value: int


class SomethingElseHappened(DomainEvent):
    pass


async def test_published_event_reaches_every_subscriber_of_its_type() -> None:
    bus = EventBus()
    received: list[str] = []

    async def first(event: SomethingHappened) -> None:
        received.append(f"first:{event.value}")

    async def second(event: SomethingHappened) -> None:
        received.append(f"second:{event.value}")

    bus.subscribe(SomethingHappened, first)
    bus.subscribe(SomethingHappened, second)

    await bus.publish(SomethingHappened(workspace_id=uuid4(), value=7))

    assert received == ["first:7", "second:7"]


async def test_subscribers_of_other_event_types_are_not_called() -> None:
    bus = EventBus()
    received: list[DomainEvent] = []

    async def handler(event: SomethingElseHappened) -> None:
        received.append(event)

    bus.subscribe(SomethingElseHappened, handler)

    await bus.publish(SomethingHappened(workspace_id=uuid4(), value=1))

    assert received == []


async def test_publishing_without_subscribers_does_nothing() -> None:
    bus = EventBus()

    await bus.publish(SomethingHappened(workspace_id=uuid4(), value=1))


def test_event_carries_identity_and_timestamp() -> None:
    event = SomethingHappened(workspace_id=uuid4(), value=1)

    assert event.event_id != SomethingHappened(workspace_id=uuid4(), value=1).event_id
    assert event.occurred_at.tzinfo is not None
