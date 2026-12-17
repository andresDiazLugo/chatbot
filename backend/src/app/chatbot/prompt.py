"""The system prompt of a chatbot, built from the sections of its configuration."""

from app.chatbot.config import ChatbotConfig

# Titles and order belong to the platform. A tenant's text is placed under its title as is, so
# a section that contains "## Role" cannot move or hide another section.
_SECTIONS = (
    ("## Role", "role"),
    ("## Tone", "tone"),
    ("## About the business", "business"),
    ("## Rules", "rules"),
)
_ADDITIONAL = "## Additional instructions"


def render_system_prompt(config: ChatbotConfig) -> str:
    parts = [
        f"{title}\n{text.strip()}"
        for title, name in _SECTIONS
        if (text := getattr(config.prompt, name)) and text.strip()
    ]
    if not parts:
        return config.instructions  # a chatbot that uses no section sends its text unchanged
    if config.instructions.strip():
        parts.append(f"{_ADDITIONAL}\n{config.instructions.strip()}")
    return "\n\n".join(parts)
