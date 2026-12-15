import pytest
from pydantic import ValidationError

from app.modules.workspaces.contract import CreateWorkspace


def valid_input(**overrides: str) -> dict[str, str]:
    data = {
        "name": "Barber Shop",
        "slug": "barber-shop",
        "timezone": "America/Argentina/Buenos_Aires",
        "locale": "es-AR",
        "currency": "ARS",
        "owner_display_name": "Gabriel",
    }
    data.update(overrides)
    return data


def test_valid_input_is_accepted() -> None:
    workspace = CreateWorkspace.model_validate(valid_input())

    assert workspace.slug == "barber-shop"
    assert workspace.plan_key == "free"


@pytest.mark.parametrize("slug", ["Barber", "a", "barber shop", "-barber", "barber_shop"])
def test_invalid_slug_is_rejected(slug: str) -> None:
    with pytest.raises(ValidationError):
        CreateWorkspace.model_validate(valid_input(slug=slug))


def test_unknown_timezone_is_rejected() -> None:
    with pytest.raises(ValidationError):
        CreateWorkspace.model_validate(valid_input(timezone="Mars/Olympus"))


@pytest.mark.parametrize("currency", ["ars", "PESO", "AR"])
def test_invalid_currency_is_rejected(currency: str) -> None:
    with pytest.raises(ValidationError):
        CreateWorkspace.model_validate(valid_input(currency=currency))
