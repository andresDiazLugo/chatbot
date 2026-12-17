"""Names of the API operations, which generated clients use as method names."""

from fastapi.routing import APIRoute


def operation_id(route: APIRoute) -> str:
    """``<tag>-<function name>``, for example ``knowledge-analyze_page``. FastAPI's default
    repeats the whole path and changes whenever the path does."""
    return f"{route.tags[0]}-{route.name}" if route.tags else route.name
