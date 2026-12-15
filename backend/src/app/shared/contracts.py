"""Base class for every typed input and output that crosses a module boundary.

A module's ``contract.py`` and ``events.py`` define their data with these models, so
callers always know exactly what goes in and what comes out.
"""

from pydantic import BaseModel, ConfigDict


class Contract(BaseModel):
    """Strict, immutable data model.

    - Unknown fields are rejected (``extra="forbid"``).
    - Values are not silently converted (``strict=True``): ``"1"`` is not an ``int``.
    - Instances cannot be modified after creation (``frozen=True``).
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
