"""Public contract of the contacts module.

Contacts, their channel identities, and conversations arrive in a later issue. The
identity level lives here already because chatbot configuration refers to it.
"""

from enum import StrEnum


class IdentityLevel(StrEnum):
    """How sure we are of who a contact is (ADR-0008, section 4)."""

    ANONYMOUS = "ANONYMOUS"
    DECLARED = "DECLARED"
    VERIFIED = "VERIFIED"
