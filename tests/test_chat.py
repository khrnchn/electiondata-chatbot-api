import json

from httpx import ASGITransport, AsyncClient

from electiondata_chatbot_api.main import app


async def test_chat_short_circuits_greeting() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/chat",
            json={"threadId": "t1", "messages": [{"role": "user", "content": "hi"}]},
        )

    assert response.status_code == 200
    events = [
        json.loads(frame.removeprefix("data: "))
        for frame in response.text.split("\n\n")
        if frame.startswith("data: ")
    ]

    assert [event["type"] for event in events] == [
        "RUN_STARTED",
        "TEXT_MESSAGE_START",
        "TEXT_MESSAGE_CONTENT",
        "TEXT_MESSAGE_END",
        "RUN_FINISHED",
    ]
    assert "Malaysian election results" in events[2]["delta"]
