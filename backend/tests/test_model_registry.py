import pkgutil
import subprocess
import sys

import pytest

import app

# Each check runs in a fresh interpreter: inside pytest, other tests have already
# imported every model, which would hide a missing one.
CHECK = """
import importlib, sys
import app.cli, app.main
importlib.import_module(sys.argv[1])  # services import their models lazily, like this
from app.shared.database import Base
for table in Base.metadata.tables.values():
    for foreign_key in table.foreign_keys:
        foreign_key.column  # raises NoReferencedTableError if the target model is not loaded
"""

MODEL_MODULES = sorted(
    module.name
    for module in pkgutil.walk_packages(app.__path__, prefix="app.")
    if module.name.endswith(".models")
)


def test_model_modules_are_discovered() -> None:
    assert "app.chatbot.models" in MODEL_MODULES


@pytest.mark.parametrize("models_module", MODEL_MODULES)
def test_foreign_key_targets_are_loaded_by_the_entry_points(models_module: str) -> None:
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", CHECK, models_module],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
