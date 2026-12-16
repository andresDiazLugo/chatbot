"""Web widget channels: key, origins, settings and page rules."""

import argparse
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import cli, contract
from app.chatbot.config import ChatbotConfig
from app.chatbot.contract import (
    AddWebChannel,
    ChannelNotFoundError,
    ChannelStatus,
    ChannelType,
    CreateChatbot,
    TooManyPageRulesError,
    UpdateWebChannel,
)
from app.chatbot.widget.pages import PageRule
from app.chatbot.widget.settings import DEFAULT_SETTINGS, parse_settings
from app.modules.plans.contract import PlanLimitExceededError
from tests.factories import create_workspace

pytestmark = pytest.mark.integration
ORIGIN = "https://shop.example.com"


async def chatbot_in(session: AsyncSession, workspace_id: UUID) -> UUID:
    chatbot = await contract.create_chatbot(
        session,
        workspace_id,
        CreateChatbot(name="Front desk", config=ChatbotConfig(instructions="Help customers.")),
    )
    return chatbot.id


async def web_channel(
    session: AsyncSession, slug: str, origins: tuple[str, ...] = (ORIGIN,)
) -> tuple[UUID, contract.WebChannelInfo]:
    workspace_id = (await create_workspace(session, slug)).workspace.id
    chatbot_id = await chatbot_in(session, workspace_id)
    channel = await contract.add_web_channel(
        session, workspace_id, chatbot_id, AddWebChannel(allowed_origins=origins)
    )
    return workspace_id, channel


async def test_add_web_channel_returns_public_key_and_resolves(db_session: AsyncSession) -> None:
    workspace_id, channel = await web_channel(db_session, "wc-add")

    assert channel.type is ChannelType.WEB_WIDGET
    assert channel.public_key.startswith("pk_")
    assert channel.external_account_id == channel.public_key
    assert channel.allowed_origins == (ORIGIN,)
    assert channel.settings == DEFAULT_SETTINGS
    resolved = await contract.resolve_web_channel(db_session, channel.public_key)
    assert resolved is not None
    assert (resolved.channel_id, resolved.workspace_id) == (channel.id, workspace_id)
    assert resolved.allowed_origins == (ORIGIN,)
    assert resolved.settings == DEFAULT_SETTINGS


async def test_unknown_key_does_not_resolve(db_session: AsyncSession) -> None:
    assert await contract.resolve_web_channel(db_session, "pk_unknown") is None


async def test_disabled_channel_does_not_resolve(db_session: AsyncSession) -> None:
    workspace_id, channel = await web_channel(db_session, "wc-disabled")
    await contract.disable_channel(db_session, workspace_id, channel.id)
    assert await contract.resolve_web_channel(db_session, channel.public_key) is None


async def test_other_workspace_cannot_see_or_edit_channel(db_session: AsyncSession) -> None:
    _, channel = await web_channel(db_session, "wc-owner")
    other = (await create_workspace(db_session, "wc-other")).workspace.id

    with pytest.raises(ChannelNotFoundError):
        await contract.get_web_channel(db_session, other, channel.id)
    with pytest.raises(ChannelNotFoundError):
        await contract.update_web_channel(
            db_session, other, channel.id, UpdateWebChannel(allowed_origins=("https://x.com",))
        )
    with pytest.raises(ChannelNotFoundError):
        await contract.rotate_public_key(db_session, other, channel.id)
    with pytest.raises(ChannelNotFoundError):
        await contract.list_page_rules(db_session, other, channel.id)
    with pytest.raises(ChannelNotFoundError):
        await contract.replace_page_rules(db_session, other, channel.id, ())


async def test_a_whatsapp_channel_is_not_a_web_channel(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "wc-wa")).workspace.id
    chatbot_id = await chatbot_in(db_session, workspace_id)
    whatsapp = await contract.add_whatsapp_channel(
        db_session,
        workspace_id,
        chatbot_id,
        contract.AddWhatsAppChannel(
            phone_number_id="111", display_phone_number="+1", business_account_id="222"
        ),
    )
    with pytest.raises(ChannelNotFoundError):
        await contract.get_web_channel(db_session, workspace_id, whatsapp.id)


@pytest.mark.parametrize(
    "origin",
    ["https://x.com/path", "https://x.com/", "https://*.x.com", "x.com", "ftp://x.com", ""],
)
def test_origin_must_be_exact(origin: str) -> None:
    with pytest.raises(ValidationError):
        AddWebChannel(allowed_origins=(origin,))


def test_origins_are_normalized_deduplicated_and_bounded() -> None:
    data = AddWebChannel(allowed_origins=("HTTPS://Shop.Example.com:443", ORIGIN))
    assert data.allowed_origins == (ORIGIN,)
    with pytest.raises(ValidationError):
        AddWebChannel(allowed_origins=())
    with pytest.raises(ValidationError):
        AddWebChannel(allowed_origins=tuple(f"https://s{i}.example.com" for i in range(21)))


async def test_update_changes_only_what_is_given(db_session: AsyncSession) -> None:
    workspace_id, channel = await web_channel(db_session, "wc-update")
    new_settings = parse_settings(
        {**json.loads(DEFAULT_SETTINGS.model_dump_json()), "behavior": {"activation": "ON_EVENT"}}
    )

    updated = await contract.update_web_channel(
        db_session, workspace_id, channel.id, UpdateWebChannel(settings=new_settings)
    )
    assert updated.settings.behavior.activation == "ON_EVENT"
    assert updated.allowed_origins == (ORIGIN,)

    updated = await contract.update_web_channel(
        db_session,
        workspace_id,
        channel.id,
        UpdateWebChannel(allowed_origins=("https://www.example.com",)),
    )
    assert updated.allowed_origins == ("https://www.example.com",)
    assert updated.settings.behavior.activation == "ON_EVENT"
    again = await contract.get_web_channel(db_session, workspace_id, channel.id)
    assert again == updated


async def test_rotate_key_invalidates_old_key(db_session: AsyncSession) -> None:
    workspace_id, channel = await web_channel(db_session, "wc-rotate")

    rotated = await contract.rotate_public_key(db_session, workspace_id, channel.id)

    assert rotated.public_key != channel.public_key
    assert await contract.resolve_web_channel(db_session, channel.public_key) is None
    assert await contract.resolve_web_channel(db_session, rotated.public_key) is not None


async def test_replace_page_rules_orders_and_replaces(db_session: AsyncSession) -> None:
    workspace_id, channel = await web_channel(db_session, "wc-rules")
    first = PageRule(name="Services", url_pattern="/services", context="We sell haircuts.")
    second = PageRule(name="Blog", url_pattern="/blog/**", greeting="Hi!")

    saved = await contract.replace_page_rules(db_session, workspace_id, channel.id, (first, second))
    assert [(r.position, r.name) for r in saved] == [(0, "Services"), (1, "Blog")]

    replaced = await contract.replace_page_rules(db_session, workspace_id, channel.id, (second,))
    listed = await contract.list_page_rules(db_session, workspace_id, channel.id)
    assert [r.name for r in replaced] == [r.name for r in listed] == ["Blog"]
    assert listed[0].greeting == "Hi!"
    assert listed[0].context == ""


async def test_page_rules_are_capped_at_50(db_session: AsyncSession) -> None:
    workspace_id, channel = await web_channel(db_session, "wc-cap")
    rules = tuple(PageRule(name=f"r{i}", url_pattern=f"/p{i}") for i in range(51))
    with pytest.raises(TooManyPageRulesError):
        await contract.replace_page_rules(db_session, workspace_id, channel.id, rules)
    await contract.replace_page_rules(db_session, workspace_id, channel.id, rules[:50])


async def test_channel_limit_counts_web_channels(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "wc-limit")).workspace.id
    chatbot_id = await chatbot_in(db_session, workspace_id)
    with pytest.raises(PlanLimitExceededError):
        for _ in range(100):
            await contract.add_web_channel(
                db_session, workspace_id, chatbot_id, AddWebChannel(allowed_origins=(ORIGIN,))
            )


async def test_unknown_chatbot_is_rejected(db_session: AsyncSession) -> None:
    workspace_id = (await create_workspace(db_session, "wc-nobot")).workspace.id
    with pytest.raises(contract.ChatbotNotFoundError):
        await contract.add_web_channel(
            db_session, workspace_id, uuid4(), AddWebChannel(allowed_origins=(ORIGIN,))
        )


# ----------------------------------------------------------------------------- commands


@pytest.fixture
def _same_session(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    @asynccontextmanager
    async def _factory() -> AsyncIterator[AsyncSession]:
        yield db_session

    monkeypatch.setattr(cli, "get_session_factory", lambda: _factory)


@pytest.mark.usefixtures("_same_session")
async def test_commands_create_and_configure_a_channel(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    workspace_id = (await create_workspace(db_session, "wc-cli")).workspace.id
    chatbot_id = await chatbot_in(db_session, workspace_id)

    out = await cli.add_web_channel(
        argparse.Namespace(workspace_id=workspace_id, chatbot_id=chatbot_id, origin=[ORIGIN])
    )
    key = next(word for word in out.split() if word.startswith("pk_"))
    resolved = await contract.resolve_web_channel(db_session, key)
    assert resolved is not None

    settings_file = tmp_path / "settings.json"
    settings_file.write_text(
        json.dumps({"behavior": {"activation": "ON_EVENT", "daily_message_cap": 10}})
    )
    await cli.set_widget_settings(
        argparse.Namespace(
            workspace_id=workspace_id, channel_id=resolved.channel_id, file=settings_file
        )
    )
    rules_file = tmp_path / "rules.json"
    rules_file.write_text(json.dumps([{"name": "Services", "url_pattern": "/services"}]))
    await cli.set_page_rules(
        argparse.Namespace(
            workspace_id=workspace_id, channel_id=resolved.channel_id, file=rules_file
        )
    )

    channel = await contract.get_web_channel(db_session, workspace_id, resolved.channel_id)
    assert channel.settings.behavior.daily_message_cap == 10
    assert channel.status is ChannelStatus.ACTIVE
    rules = await contract.list_page_rules(db_session, workspace_id, resolved.channel_id)
    assert [r.url_pattern for r in rules] == ["/services"]
