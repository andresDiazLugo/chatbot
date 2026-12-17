"""The API contracts for the frontends, generated from the code into ``contracts/``.

``openapi.json`` is the backend's OpenAPI. The streamed events are not part of OpenAPI, so
their JSON Schema is exported next to it. Both are committed, and a test fails when they are
out of date, so the dashboard and the Flutter app can generate their types from them.
"""

import json
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from app.chatbot.knowledge.contract import AnalysisMessage
from app.shared.errors import AppError

CONTRACTS_DIR = Path(__file__).resolve().parents[3] / "contracts"
OPENAPI_FILE = "openapi.json"
ANALYSIS_EVENTS_FILE = "events/knowledge-analysis.schema.json"


class ContractsStaleError(AppError):
    code = "contracts_stale"


def _dump(data: Any) -> str:
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def build() -> dict[str, str]:
    """Every contract file, by path inside ``contracts/``, as it should be written."""
    from app.main import create_app  # imported here: it loads the whole application

    events = TypeAdapter(AnalysisMessage).json_schema()
    events["title"] = "KnowledgeAnalysisEvent"
    return {OPENAPI_FILE: _dump(create_app().openapi()), ANALYSIS_EVENTS_FILE: _dump(events)}


def _present(directory: Path) -> set[str]:
    return {str(path.relative_to(directory)) for path in directory.rglob("*.json")}


def stale_files(directory: Path) -> list[str]:
    """The files that differ from what the code generates: changed, missing or not ours."""
    expected = build()
    stale = {
        name
        for name, text in expected.items()
        if not (directory / name).is_file() or (directory / name).read_text() != text
    }
    stale |= (_present(directory) if directory.is_dir() else set()) - set(expected)
    return sorted(stale)


def write(directory: Path) -> list[str]:
    """Write the contract files and remove the JSON files that no longer belong."""
    expected = build()
    for name, text in expected.items():
        target = directory / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, newline="\n")  # the same bytes on every system
    for name in _present(directory) - set(expected):
        (directory / name).unlink()
    return list(expected)
