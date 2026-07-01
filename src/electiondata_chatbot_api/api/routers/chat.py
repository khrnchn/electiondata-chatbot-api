import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

from ag_ui.core import (
    ActivitySnapshotEvent,
    EventType,
    RunAgentInput,
    RunErrorEvent,
    RunFinishedEvent,
    RunStartedEvent,
    TextMessageContentEvent,
    TextMessageEndEvent,
    TextMessageStartEvent,
    UserMessage,
)
from ag_ui.encoder import EventEncoder
from agno.os.interfaces.agui.input import validate_state
from agno.os.interfaces.agui.stream import async_stream_agno_response_as_agui_events
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from electiondata_chatbot_api.agent.factory import create_agent
from electiondata_chatbot_api.agent.session_turn_cap import (
    SESSION_TURN_CAP_MESSAGE,
    evaluate_session_turn_cap,
)
from electiondata_chatbot_api.config import get_settings

logger = logging.getLogger(__name__)
router = APIRouter(tags=["chat"])
encoder = EventEncoder()
_agent = None


class SimpleMessage(BaseModel):
    role: str = "user"
    content: str = ""
    id: str | None = None


class AGUIRequest(BaseModel):
    model_config = {"populate_by_name": True}

    messages: list[SimpleMessage] = Field(default_factory=list)
    thread_id: str | None = Field(None, alias="threadId")
    run_id: str | None = Field(None, alias="runId")
    state: Any = None
    forwarded_props: Any = Field(None, alias="forwardedProps")


def get_agent():
    global _agent
    if _agent is None:
        _agent = create_agent()
    return _agent


def last_user_message(request: AGUIRequest) -> str:
    for message in reversed(request.messages):
        if message.role == "user":
            return message.content.strip()
    return ""


def is_chitchat(text: str) -> bool:
    normalized = " ".join(text.lower().split()).strip(".,!?")
    return normalized in {
        "",
        "hi",
        "hello",
        "hey",
        "yo",
        "thanks",
        "thank you",
        "bye",
        "goodbye",
    }


def direct_response(text: str) -> str:
    normalized = " ".join(text.lower().split()).strip(".,!?")
    if normalized in {"thanks", "thank you"}:
        return "You're welcome. Ask me anything about Malaysian election data."
    if normalized in {"bye", "goodbye"}:
        return "Goodbye. Come back any time you want to explore Malaysian election data."
    return "Hi! Ask me about Malaysian election results, candidates, seats, parties, elections, or by-elections."


def encode_text_response(thread_id: str, run_id: str, text: str) -> list[str]:
    message_id = str(uuid.uuid4())
    return [
        encoder.encode(RunStartedEvent(type=EventType.RUN_STARTED, thread_id=thread_id, run_id=run_id)),
        encoder.encode(
            TextMessageStartEvent(
                type=EventType.TEXT_MESSAGE_START,
                message_id=message_id,
                role="assistant",
            )
        ),
        encoder.encode(
            TextMessageContentEvent(
                type=EventType.TEXT_MESSAGE_CONTENT,
                message_id=message_id,
                delta=text,
            )
        ),
        encoder.encode(TextMessageEndEvent(type=EventType.TEXT_MESSAGE_END, message_id=message_id)),
        encoder.encode(RunFinishedEvent(type=EventType.RUN_FINISHED, thread_id=thread_id, run_id=run_id)),
    ]


def build_run_input(request: AGUIRequest) -> RunAgentInput:
    thread_id = request.thread_id or str(uuid.uuid4())
    run_id = request.run_id or str(uuid.uuid4())
    messages = [
        UserMessage(
            id=message.id or str(uuid.uuid4()),
            role="user",
            content=message.content,
        )
        for message in request.messages
        if message.role == "user" and message.content
    ]
    return RunAgentInput(
        thread_id=thread_id,
        run_id=run_id,
        state=request.state if isinstance(request.state, dict) else {},
        messages=messages,
        tools=[],
        context=[],
        forwarded_props=request.forwarded_props,
    )


def is_ui_tool_result(event: Any) -> bool:
    if getattr(event, "type", None) != EventType.TOOL_CALL_RESULT:
        return False
    content = getattr(event, "content", "")
    return isinstance(content, str) and ('"__ui__":' in content or '"__ui__": true' in content.lower())


def convert_to_activity(event: Any) -> ActivitySnapshotEvent | None:
    try:
        data = json.loads(event.content)
        if not data.get("__ui__"):
            return None
        return ActivitySnapshotEvent(
            type=EventType.ACTIVITY_SNAPSHOT,
            message_id=str(uuid.uuid4()),
            activity_type=data["activity_type"],
            content=data["content"],
        )
    except Exception:
        return None


async def run_agent(run_input: RunAgentInput) -> AsyncIterator[Any]:
    run_id = run_input.run_id or str(uuid.uuid4())
    try:
        user_input = last_user_message(
            AGUIRequest(messages=[SimpleMessage(role="user", content=m.content) for m in run_input.messages])
        )
        session_state = validate_state(run_input.state, run_input.thread_id)
        yield RunStartedEvent(
            type=EventType.RUN_STARTED,
            thread_id=run_input.thread_id,
            run_id=run_id,
        )
        agent = get_agent()
        cap = await evaluate_session_turn_cap(
            agent_db=agent.db,
            session_id=run_input.thread_id,
            max_turns=get_settings().max_turns_per_session,
        )
        if cap.blocked:
            message_id = str(uuid.uuid4())
            yield TextMessageStartEvent(type=EventType.TEXT_MESSAGE_START, message_id=message_id, role="assistant")
            yield TextMessageContentEvent(
                type=EventType.TEXT_MESSAGE_CONTENT, message_id=message_id, delta=SESSION_TURN_CAP_MESSAGE
            )
            yield TextMessageEndEvent(type=EventType.TEXT_MESSAGE_END, message_id=message_id)
            yield RunFinishedEvent(type=EventType.RUN_FINISHED, thread_id=run_input.thread_id, run_id=run_id)
            return
        response_stream = agent.arun(
            input=user_input,
            session_id=run_input.thread_id,
            stream=True,
            stream_events=True,
            session_state=session_state,
            run_id=run_id,
        )
        emitted_ui: set[str] = set()
        async for event in async_stream_agno_response_as_agui_events(
            response_stream=response_stream,
            thread_id=run_input.thread_id,
            run_id=run_id,
        ):
            if is_ui_tool_result(event):
                activity = convert_to_activity(event)
                if activity:
                    key = f"{activity.activity_type}:{json.dumps(activity.content, sort_keys=True)}"
                    if key not in emitted_ui:
                        emitted_ui.add(key)
                        yield activity
                    continue
            yield event
    except Exception as exc:
        logger.exception("agent run failed")
        yield RunErrorEvent(type=EventType.RUN_ERROR, message=str(exc))


async def encode_events(events: AsyncIterator[Any]) -> AsyncIterator[str]:
    async for event in events:
        yield encoder.encode(event)


@router.post("/chat")
async def chat(request: AGUIRequest) -> StreamingResponse:
    run_input = build_run_input(request)
    text = last_user_message(request)
    if is_chitchat(text):
        encoded = encode_text_response(run_input.thread_id, run_input.run_id, direct_response(text))

        async def direct_stream() -> AsyncIterator[str]:
            for item in encoded:
                yield item

        return StreamingResponse(direct_stream(), media_type="text/event-stream")

    return StreamingResponse(encode_events(run_agent(run_input)), media_type="text/event-stream")
