import json

import pytest

from electiondata_chatbot_api.agent import tools
from electiondata_chatbot_api.config import Settings
from electiondata_chatbot_api.services.electiondata import ElectionDataAPIError, ElectionDataClient


async def test_client_requires_api_key() -> None:
    client = ElectionDataClient(Settings(electiondata_api_key=None))

    with pytest.raises(ElectionDataAPIError, match="ELECTIONDATA_API_KEY"):
        await client.get("candidates/dropdown")


async def test_search_seats_filters_results(monkeypatch) -> None:
    class FakeClient:
        async def get(self, path, params=None):
            assert path == "seats/dropdown"
            return {
                "seats": [
                    {"seat": "P.001 Padang Besar, Perlis", "slug": "p001-padang-besar-perlis"},
                    {"seat": "P.052 Bayan Baru, Pulau Pinang", "slug": "p052-bayan-baru"},
                ]
            }

    monkeypatch.setattr(tools, "_client", lambda: FakeClient())

    result = json.loads(await tools.search_seats("Padang"))

    assert result["seats"] == [
        {"seat": "P.001 Padang Besar, Perlis", "slug": "p001-padang-besar-perlis"}
    ]


async def test_show_ui_returns_activity_payload() -> None:
    result = json.loads(await tools.show_ui("card", {"title": "Winner", "body": "PAS"}))

    assert result["__ui__"] is True
    assert result["activity_type"] == "ui:card"
    assert result["content"]["title"] == "Winner"
