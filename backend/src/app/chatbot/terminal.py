"""Talk to a chatbot from the terminal: ``uv run python -m app.cli chat``.

A development tool to try a chatbot without a channel. Each message takes the same path
as a channel message (router, supervisor, conversation history) and is recorded as an
execution with its route, tokens and cost. Nothing is sent anywhere else.
"""

from collections.abc import Callable
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.chatbot import contract as chatbots
from app.chatbot import intake
from app.chatbot.contract import ChannelType
from app.chatbot.responder import Reply, ReplyContext, Responder
from app.modules.contacts.contract import IdentityLevel
from app.modules.executions import contract as executions
from app.modules.executions.contract import ExecutionStatus

type Read = Callable[[str], str]
type Write = Callable[[str], None]


def _usage(reply: Reply) -> str:
    if reply.model is None:
        return f"     {reply.route} · no model call"
    status = " · failed" if reply.failed else ""
    return (
        f"     {reply.route} · {reply.model} · {reply.input_tokens}+{reply.output_tokens} tokens"
        f" · {reply.cost_micro_usd} µUSD{status}"
    )


async def chat_loop(
    session: AsyncSession,
    responder: Responder,
    workspace_id: UUID,
    chatbot_id: UUID,
    read: Read,
    write: Write,
) -> None:
    """Read messages until end of input (Ctrl+D) or Ctrl+C. Raises ``ChatbotNotFoundError``."""
    chatbot = await chatbots.get_chatbot(session, workspace_id, chatbot_id)
    if chatbot is None:
        raise chatbots.ChatbotNotFoundError(f"Chatbot not found: {chatbot_id}")
    conversation_id = uuid4()  # one conversation, and one history, per chat session
    contact_id = uuid4()
    write(f"Chatting with {chatbot.name}. Ctrl+D or Ctrl+C to leave.")

    while True:
        try:
            text = read("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            write("")
            return
        if not text:
            continue

        execution_id = await executions.start_execution(
            session, workspace_id, conversation_id, None
        )
        await session.commit()
        context = ReplyContext(
            workspace_id=workspace_id,
            chatbot_id=chatbot_id,
            conversation_id=conversation_id,
            contact_id=contact_id,
            execution_id=execution_id,
            channel=ChannelType.WHATSAPP,  # tools are offered as they would be on WhatsApp
            identity_level=IdentityLevel.DECLARED,
            text=text,
        )
        try:
            reply = await intake.ask_responder(session, responder, context)
        except Exception as error:
            write(f"     ✗ the reply failed: {type(error).__name__} (execution {execution_id})")
            continue

        status = ExecutionStatus.FAILED if reply.failed else ExecutionStatus.SUCCEEDED
        await intake.finish_reply(session, workspace_id, execution_id, status, reply)
        write(f"bot> {reply.text}" if reply.text is not None else "bot> (no reply)")
        write(_usage(reply))
