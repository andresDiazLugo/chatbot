"""The look and behavior of a web widget, stored in the channel ``settings``.

Everything is validated and bounded: the script renders these values in the visitor's
browser, so nothing here may be free-form markup, a non-HTTPS URL or an unbounded text.
"""

import json
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, Field, StringConstraints, ValidationError, model_validator

from app.modules.identity.contract import is_storable_text
from app.shared.contracts import Contract

MAX_SETTINGS_BYTES = 16 * 1024
MAX_TRIGGERS = 5


def _storable(value: str) -> str:
    if not is_storable_text(value):
        raise ValueError("Text contains characters that cannot be stored")
    return value


Text = Annotated[str, AfterValidator(_storable)]


def short_text(max_length: int, min_length: int = 0) -> type[str]:
    return Annotated[  # type: ignore[return-value]
        str,
        StringConstraints(min_length=min_length, max_length=max_length),
        AfterValidator(_storable),
    ]


Color = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]
HttpsUrl = Annotated[
    str, StringConstraints(min_length=9, max_length=500, pattern=r"^https://[^\s]+$")
]
ICON_PRESETS = frozenset(
    {"chat-1", "chat-2", "chat-3", "message", "help", "question", "sparkle", "headset"}
)


class Shape(StrEnum):
    CIRCLE = "CIRCLE"
    ROUNDED_SQUARE = "ROUNDED_SQUARE"
    BUBBLE = "BUBBLE"
    PILL = "PILL"


class Size(StrEnum):
    SMALL = "SMALL"
    MEDIUM = "MEDIUM"
    LARGE = "LARGE"


class Position(StrEnum):
    BOTTOM_RIGHT = "BOTTOM_RIGHT"
    BOTTOM_LEFT = "BOTTOM_LEFT"


class Theme(StrEnum):
    AUTO = "AUTO"
    LIGHT = "LIGHT"
    DARK = "DARK"


class Font(StrEnum):
    SYSTEM = "SYSTEM"
    SERIF = "SERIF"
    MONO = "MONO"


class TriggerAction(StrEnum):
    SHOW_LAUNCHER = "SHOW_LAUNCHER"
    OPEN_CHAT = "OPEN_CHAT"
    SHOW_TEASER = "SHOW_TEASER"


class PresetIcon(Contract):
    kind: Literal["PRESET"] = "PRESET"
    name: str

    @model_validator(mode="after")
    def known_preset(self) -> Self:
        if self.name not in ICON_PRESETS:
            raise ValueError(f"Unknown icon preset: {self.name}")
        return self


class UrlIcon(Contract):
    kind: Literal["URL"] = "URL"
    url: HttpsUrl


Icon = Annotated[PresetIcon | UrlIcon, Field(discriminator="kind")]


class Offset(Contract):
    x: int = Field(default=20, ge=0, le=200)
    y: int = Field(default=20, ge=0, le=200)


class Launcher(Contract):
    shape: Shape = Shape.CIRCLE
    size: Size = Size.MEDIUM
    icon: Icon = PresetIcon(name="chat-1")
    label: short_text(40) | None = None  # type: ignore[valid-type]
    position: Position = Position.BOTTOM_RIGHT
    offset: Offset = Offset()


class WindowAppearance(Contract):
    title: short_text(60) = "Chat"  # type: ignore[valid-type]
    subtitle: short_text(120) | None = None  # type: ignore[valid-type]
    avatar: Icon | None = None
    welcome_message: short_text(300) = "Hi! How can I help you?"  # type: ignore[valid-type]
    input_placeholder: short_text(80) = "Write a message"  # type: ignore[valid-type]
    size: Size = Size.MEDIUM
    corner_radius: int = Field(default=16, ge=0, le=32)


class Colors(Contract):
    primary: Color = "#1E6FD9"
    background: Color = "#FFFFFF"
    bot_bubble: Color = "#F1F3F5"
    user_bubble: Color = "#1E6FD9"


class Appearance(Contract):
    launcher: Launcher = Launcher()
    window: WindowAppearance = WindowAppearance()
    colors: Colors = Colors()
    theme: Theme = Theme.AUTO
    font: Font = Font.SYSTEM
    show_powered_by: bool = True


class _TriggerBase(Contract):
    action: TriggerAction
    teaser_text: short_text(120) | None = None  # type: ignore[valid-type]

    @model_validator(mode="after")
    def teaser_has_text(self) -> Self:
        if (self.action is TriggerAction.SHOW_TEASER) != bool(self.teaser_text):
            raise ValueError("teaser_text is required for SHOW_TEASER and only allowed there")
        return self


class ClickTrigger(_TriggerBase):
    event: Literal["CLICK"] = "CLICK"
    selector: short_text(200, min_length=1)  # type: ignore[valid-type]


class TimeOnPageTrigger(_TriggerBase):
    event: Literal["TIME_ON_PAGE"] = "TIME_ON_PAGE"
    seconds: int = Field(ge=1, le=600)


class ScrollTrigger(_TriggerBase):
    event: Literal["SCROLL"] = "SCROLL"
    percent: int = Field(ge=1, le=100)


class ExitIntentTrigger(_TriggerBase):
    event: Literal["EXIT_INTENT"] = "EXIT_INTENT"


Trigger = Annotated[
    ClickTrigger | TimeOnPageTrigger | ScrollTrigger | ExitIntentTrigger,
    Field(discriminator="event"),
]


class Behavior(Contract):
    activation: Literal["ALWAYS", "ON_EVENT"] = "ALWAYS"
    triggers: tuple[Trigger, ...] = Field(default=(), max_length=MAX_TRIGGERS)
    daily_message_cap: int = Field(default=500, ge=1, le=100_000)


class WidgetSettings(Contract):
    schema_version: Literal[1] = 1
    appearance: Appearance = Appearance()
    behavior: Behavior = Behavior()


DEFAULT_SETTINGS = WidgetSettings()


def parse_settings(raw: dict[str, Any]) -> WidgetSettings:
    """Validate stored or submitted settings. Raises ``ValidationError``.

    Parsed as JSON so that strings become enums and arrays become tuples under strict mode.
    """
    text = json.dumps(raw)
    if len(text.encode("utf-8", errors="replace")) > MAX_SETTINGS_BYTES:
        raise ValidationError.from_exception_data(
            "WidgetSettings",
            [
                {
                    "type": "value_error",
                    "loc": (),
                    "input": "",
                    "ctx": {"error": ValueError(f"Settings exceed {MAX_SETTINGS_BYTES} bytes")},
                }
            ],
        )
    return WidgetSettings.model_validate_json(text)
