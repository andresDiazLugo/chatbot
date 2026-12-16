"""The module rules of AGENTS.md, enforced instead of remembered (ADR-0006).

* A module, the chatbot and a micro-app reach another area only through its ``contract`` or
  ``events`` (the chatbot also reads micro-apps' ``manifests``).
* Platform modules never import the chatbot or a micro-app.
* ``shared`` depends on no other area.
* Files at the root of ``app`` (``main``, ``models``, ``setup``, ...) wire everything together
  and may import anything.
"""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "src" / "app"
PUBLIC = {"contract", "events"}
# Known debt, to be removed (issue: the chatbot and micro-apps import each other's manifest types).
KNOWN_EXCEPTIONS = {("microapps/manifests.py", "app.chatbot.manifests")}


def area_of(module: str) -> tuple[str, str]:
    """``(area, submodule)`` of a dotted module name; the area is a platform module, a
    micro-app, ``chatbot``, ``shared`` or ``root``."""
    parts = module.split(".")
    if parts[:3] == ["app", "microapps", "manifests"]:
        return "microapps", "manifests"  # the list of manifests the chatbot reads, not a micro-app
    if parts[:2] in (["app", "modules"], ["app", "microapps"]) and len(parts) > 2:
        return f"{parts[1]}.{parts[2]}", parts[3] if len(parts) > 3 else ""
    if parts[:2] == ["app", "chatbot"]:
        return "chatbot", parts[2] if len(parts) > 2 else ""
    if parts[:2] == ["app", "shared"]:
        return "shared", ""
    return "root", ""


def imports(path: Path) -> Iterator[tuple[int, str]]:
    """Every ``app.*`` module a file imports, with the line; ``from pkg import name`` also
    counts ``pkg.name``, since ``name`` may be a submodule."""
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("app."):
                    yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app"):
            yield node.lineno, node.module
            for alias in node.names:
                yield node.lineno, f"{node.module}.{alias.name}"


def violations(root: Path = APP) -> list[str]:
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        me, _ = area_of("app." + relative.removesuffix(".py").replace("/", "."))
        if me == "root":
            continue
        for line, target in imports(path):
            other, submodule = area_of(target)
            if other in (me, "root", "shared") or any(
                relative == file and target.startswith(excepted)
                for file, excepted in KNOWN_EXCEPTIONS
            ):
                continue
            where = f"{relative}:{line} imports {target}"
            if me == "shared":
                found.append(f"{where}: shared must not depend on another area")
            elif me.startswith("modules.") and not other.startswith("modules."):
                found.append(f"{where}: platform modules never import the chatbot or micro-apps")
            elif submodule == "":
                continue  # the area's package itself; its names were checked as submodules
            elif submodule not in PUBLIC and not (me == "chatbot" and submodule == "manifests"):
                found.append(f"{where}: use {other}'s contract or events, not its internals")
    return found


def test_areas_only_talk_through_contracts_and_events() -> None:
    assert violations() == []


def test_the_known_exceptions_still_exist() -> None:
    """When the debt is paid, delete its entry: an exception that no longer applies hides
    nothing but also teaches the wrong thing."""
    for relative, target in KNOWN_EXCEPTIONS:
        assert any(t == target for _, t in imports(APP / relative)), (relative, target)


@pytest.mark.parametrize(
    ("file", "source", "broken"),
    [
        ("modules/plans/a.py", "from app.modules.identity.auth import x", True),
        ("modules/plans/a.py", "from app.modules.identity import auth", True),
        ("modules/plans/a.py", "import app.modules.identity.models", True),
        ("modules/plans/a.py", "from app.chatbot import service", True),
        ("modules/plans/a.py", "from app.microapps.finance import contract", True),
        ("shared/a.py", "from app.modules.workspaces import contract", True),
        ("chatbot/a.py", "from app.modules.executions.service import record", True),
        ("chatbot/a.py", "from app.microapps.finance.service import x", True),
        ("microapps/finance/a.py", "from app.chatbot.service import x", True),
        ("chatbot/a.py", "from app.modules.identity import contract", False),
        ("chatbot/a.py", "from app.modules.identity.contract import X", False),
        ("chatbot/a.py", "from app.modules.executions import events", False),
        ("chatbot/a.py", "from app.microapps.manifests import MANIFESTS", False),
        ("chatbot/a.py", "from app.chatbot.knowledge import service", False),
        ("modules/plans/a.py", "from app.shared.errors import AppError", False),
        ("main.py", "from app.chatbot.widget.router import router", False),
    ],
)
def test_the_rule_catches_what_it_should(
    tmp_path: Path, file: str, source: str, broken: bool
) -> None:
    path = tmp_path / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source + "\n")

    assert bool(violations(tmp_path)) is broken
