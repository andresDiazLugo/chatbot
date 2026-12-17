"""The registry of every micro-app manifest, and the rules for using their tools.

Tool rules are enforced here, in code, both when choosing the tools offered to a model
and again before running a tool call. Prompts are not a security boundary.
"""

from collections.abc import Iterable
from enum import StrEnum
from functools import lru_cache

from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import ChannelType
from app.chatbot.knowledge.tool import KNOWLEDGE_MANIFEST
from app.chatbot.manifests import Manifest, ToolSpec
from app.modules.contacts.contract import IdentityLevel
from app.shared.errors import AppError


class ToolDenial(StrEnum):
    UNKNOWN = "UNKNOWN"
    NOT_ENABLED = "NOT_ENABLED"  # not in the chatbot's published configuration
    MICROAPP_OFF = "MICROAPP_OFF"  # the workspace has not enabled the micro-app
    CHANNEL = "CHANNEL"  # the tool does not run on this channel
    IDENTITY = "IDENTITY"  # the contact's identity level is too low


class ToolNotAllowedError(AppError):
    code = "tool_not_allowed"

    def __init__(self, tool_name: str, reason: ToolDenial) -> None:
        super().__init__(f"Tool {tool_name} is not allowed: {reason}")
        self.tool_name = tool_name
        self.reason = reason


class ManifestRegistry:
    """Micro-app tools follow the chatbot's ``enabled_tools``. The platform's own tools (page
    knowledge) are not micro-apps: the code offers them when their data exists, and no
    chatbot configuration can turn them on or off."""

    def __init__(self, manifests: Iterable[Manifest], platform: Manifest | None = None) -> None:
        self._manifests: dict[str, Manifest] = {}
        self._tools: dict[str, ToolSpec] = {}
        self._platform_tools: dict[str, ToolSpec] = {}
        for manifest in manifests:
            if manifest.key in self._manifests:
                raise ValueError(f"Micro-app {manifest.key!r} is registered twice")
            self._manifests[manifest.key] = manifest
            self._tools.update({spec.full_name: spec for spec in manifest.tool_specs()})
        if platform is not None:
            if platform.key in self._manifests:
                raise ValueError(f"Micro-app {platform.key!r} uses a platform key")
            self._platform_tools = {spec.full_name: spec for spec in platform.tool_specs()}

    def manifests(self) -> list[Manifest]:
        return list(self._manifests.values())

    def manifest(self, key: str) -> Manifest | None:
        return self._manifests.get(key)

    def tool(self, full_name: str) -> ToolSpec | None:
        return self._tools.get(full_name) or self._platform_tools.get(full_name)

    def unknown_tools(self, names: Iterable[str]) -> list[str]:
        """The names a chatbot may not list in ``enabled_tools``: platform tools are not
        among the known ones, since a configuration cannot enable them."""
        return sorted(name for name in set(names) if name not in self._tools)

    def authorize(
        self,
        full_name: str,
        config: ChatbotConfig,
        *,
        enabled_microapps: frozenset[str],
        channel: ChannelType,
        identity_level: IdentityLevel,
        knowledge_enabled: bool = False,
    ) -> ToolSpec:
        """Return the tool if this call is allowed; raise ``ToolNotAllowedError`` if not.
        ``knowledge_enabled`` says the chatbot has approved page knowledge."""
        platform_spec = self._platform_tools.get(full_name)
        if platform_spec is not None:
            if not knowledge_enabled:
                raise ToolNotAllowedError(full_name, ToolDenial.NOT_ENABLED)
            self._check_caller(platform_spec, config, channel, identity_level)
            return platform_spec
        spec = self._tools.get(full_name)
        if spec is None:
            raise ToolNotAllowedError(full_name, ToolDenial.UNKNOWN)
        if full_name not in config.enabled_tools:
            raise ToolNotAllowedError(full_name, ToolDenial.NOT_ENABLED)
        if spec.microapp_key not in enabled_microapps:
            raise ToolNotAllowedError(full_name, ToolDenial.MICROAPP_OFF)
        self._check_caller(spec, config, channel, identity_level)
        return spec

    @staticmethod
    def _check_caller(
        spec: ToolSpec, config: ChatbotConfig, channel: ChannelType, identity_level: IdentityLevel
    ) -> None:
        if spec.channels is not None and channel not in spec.channels:
            raise ToolNotAllowedError(spec.full_name, ToolDenial.CHANNEL)
        # The chatbot may demand more than the tool's own minimum, never less.
        required = max(
            spec.min_identity_level,
            config.identity.tool_requirements.get(spec.full_name, IdentityLevel.ANONYMOUS),
            key=lambda level: level.rank,
        )
        if identity_level.rank < required.rank:
            raise ToolNotAllowedError(spec.full_name, ToolDenial.IDENTITY)

    def available_tools(
        self,
        config: ChatbotConfig,
        *,
        enabled_microapps: frozenset[str],
        channel: ChannelType,
        identity_level: IdentityLevel,
        knowledge_enabled: bool = False,
    ) -> list[ToolSpec]:
        """The tools this contact may use now: the chatbot's configured micro-app tools in
        order, then the platform tools whose data exists."""
        available: list[ToolSpec] = []
        for name in config.enabled_tools:  # micro-app tools only: no flag, so a platform tool
            try:  # named here is refused and is offered once, below
                available.append(
                    self.authorize(
                        name,
                        config,
                        enabled_microapps=enabled_microapps,
                        channel=channel,
                        identity_level=identity_level,
                    )
                )
            except ToolNotAllowedError:
                continue
        for name in self._platform_tools:
            try:
                available.append(
                    self.authorize(
                        name,
                        config,
                        enabled_microapps=enabled_microapps,
                        channel=channel,
                        identity_level=identity_level,
                        knowledge_enabled=knowledge_enabled,
                    )
                )
            except ToolNotAllowedError:
                continue
        return available


@lru_cache
def get_registry() -> ManifestRegistry:
    """The application registry, built from ``app/microapps/manifests.py``."""
    from app.microapps.manifests import MANIFESTS

    return ManifestRegistry(MANIFESTS, platform=KNOWLEDGE_MANIFEST)
