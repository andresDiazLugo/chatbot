import pytest
from pydantic import ValidationError

from app.shared.contracts import Contract


class CreateThing(Contract):
    name: str
    quantity: int


def test_contract_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        CreateThing.model_validate({"name": "a", "quantity": 1, "unexpected": True})


def test_contract_does_not_coerce_types() -> None:
    with pytest.raises(ValidationError):
        CreateThing.model_validate({"name": "a", "quantity": "1"})


def test_contract_is_immutable() -> None:
    thing = CreateThing(name="a", quantity=1)

    with pytest.raises(ValidationError):
        thing.name = "b"  # type: ignore[misc]
