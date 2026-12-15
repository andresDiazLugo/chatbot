"""Base class for expected business errors.

Modules raise subclasses with a stable ``code`` so callers (HTTP handlers, the CLI,
the chatbot) can react without parsing messages.
"""


class AppError(Exception):
    code: str = "app_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message
