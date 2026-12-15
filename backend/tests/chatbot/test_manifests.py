import pytest

from tests.fakes.microapp import manifest, tool


def test_tools_are_named_after_their_microapp() -> None:
    echo = manifest("echo", tool("say"), tool("shout"))

    assert [t.full_name for t in echo.tool_specs()] == ["echo.say", "echo.shout"]


@pytest.mark.parametrize("key", ["Echo", "e", "echo app", "echo.app", "1echo"])
def test_invalid_microapp_key_is_rejected(key: str) -> None:
    with pytest.raises(ValueError, match="key"):
        manifest(key)


@pytest.mark.parametrize("name", ["Say", "say it", "say.it", ""])
def test_invalid_tool_name_is_rejected(name: str) -> None:
    with pytest.raises(ValueError, match="name"):
        tool(name)


def test_duplicate_tool_names_are_rejected() -> None:
    with pytest.raises(ValueError, match="duplicated"):
        manifest("echo", tool("say"), tool("say"))


def test_empty_description_is_rejected() -> None:
    spec = tool("say")
    with pytest.raises(ValueError, match="description"):
        type(spec)(**{**spec.__dict__, "description": " "})
