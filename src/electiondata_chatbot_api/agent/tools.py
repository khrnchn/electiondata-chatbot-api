import asyncio
import json
from typing import Any, Literal

import duckdb

from electiondata_chatbot_api.config import get_settings
from electiondata_chatbot_api.services import datalake
from electiondata_chatbot_api.services.electiondata import (
    ElectionDataClient,
    as_json,
    fuzzy_filter,
)


def _client() -> ElectionDataClient:
    return ElectionDataClient(get_settings())


async def search_candidates(query: str = "") -> str:
    """Search candidates by name or UID.

    Args:
        query: Candidate name or UID fragment. Leave empty only when the user asks for examples.
    """
    settings = get_settings()
    data = await _client().get("candidates/dropdown")
    items = data if isinstance(data, list) else data.get("candidates", data)
    if isinstance(items, list):
        items = fuzzy_filter(items, query, ("uid", "id", "name"))
    return as_json(items, settings.max_tool_items)


async def get_candidate_results(uid: str) -> str:
    """Get all election results for a candidate UID from the candidates dropdown."""
    settings = get_settings()
    data = await _client().get("candidates", {"uid": uid})
    return as_json(data, settings.max_tool_items)


async def search_seats(query: str = "") -> str:
    """Search current parliamentary and state seats by seat name or slug."""
    settings = get_settings()
    data = await _client().get("seats/dropdown")
    items = data.get("seats", data) if isinstance(data, dict) else data
    if isinstance(items, list):
        items = fuzzy_filter(items, query, ("seat", "slug", "type"))
    return as_json({"seats": items}, settings.max_tool_items)


async def get_seat_results(slug: str, lineage: bool = False) -> str:
    """Get election history for a current seat slug.

    Args:
        slug: Seat slug from search_seats, for example p001-padang-besar-perlis.
        lineage: Include ancestral redelineation history when true.
    """
    settings = get_settings()
    data = await _client().get("seats/results", {"slug": slug, "lineage": str(lineage).lower()})
    return as_json(data, settings.max_tool_items)


async def get_contest_result(seat: str, state: str, date: str) -> str:
    """Get full ballot and statistics for a single contest.

    Args:
        seat: Seat name without the state suffix, for example "P.001 Padang Besar".
            search_seats and seats/results return the seat with a ", State" suffix; strip it.
        state: State name exactly as returned by companion APIs.
        date: Polling day in YYYY-MM-DD format.
    """
    settings = get_settings()
    seat = seat.split(",")[0].strip()
    data = await _client().get("results", {"seat": seat, "state": state, "date": date})
    return as_json(data, settings.max_tool_items)


async def search_parties(query: str = "") -> str:
    """Search parties by party acronym, UID, or name."""
    settings = get_settings()
    data = await _client().get("parties/dropdown")
    items = data.get("parties", data) if isinstance(data, dict) else data
    if isinstance(items, list):
        items = fuzzy_filter(items, query, ("uid", "id", "party", "name", "label"))
    return as_json({"parties": items}, settings.max_tool_items)


async def get_party_results(
    uid: str,
    type: Literal["party", "coalition"] = "party",
    state: str = "Malaysia",
    election_type: Literal["parlimen", "dun"] = "parlimen",
) -> str:
    """Get time-series results for a party or coalition.

    Args:
        uid: Party or coalition UID from search_parties.
        type: Whether uid identifies a party or coalition.
        state: State filter, for example Selangor. Defaults to Malaysia for national results.
        election_type: Election type filter, parlimen or dun. Defaults to parlimen.
    """
    settings = get_settings()
    params: dict[str, Any] = {"uid": uid, "type": type, "state": state, "election_type": election_type}
    data = await _client().get("parties/results", params)
    return as_json(data, settings.max_tool_items)


async def search_elections(query: str = "") -> str:
    """Search general or state elections by name, state, date, or election code."""
    settings = get_settings()
    data = await _client().get("elections/dropdown")
    items = data.get("elections", data) if isinstance(data, dict) else data
    if isinstance(items, list):
        items = fuzzy_filter(items, query, ("election", "name", "state", "date", "type"))
    return as_json({"elections": items}, settings.max_tool_items)


async def get_election_party_summary(state: str, election: str) -> str:
    """Get party aggregates for a general or state election."""
    settings = get_settings()
    data = await _client().get("elections/by_party", {"state": state, "election": election})
    return as_json(data, settings.max_tool_items)


async def get_election_seat_results(state: str, election: str) -> str:
    """Get seat-level winner data for a general or state election."""
    settings = get_settings()
    data = await _client().get("elections/by_seat", {"state": state, "election": election})
    return as_json(data, settings.max_tool_items)


async def get_election_stats(state: str, election: str) -> str:
    """Get turnout and aggregate election statistics."""
    settings = get_settings()
    data = await _client().get("elections/stats", {"state": state, "election": election})
    return as_json(data, settings.max_tool_items)


async def get_byelections() -> str:
    """Get the list of Malaysian by-elections and winner/voting statistics."""
    settings = get_settings()
    data = await _client().get("byelections")
    return as_json(data, settings.max_tool_items)


DATA_LAKE_ROW_CAP = 200


async def query_data_lake(sql: str) -> str:
    """Run a read-only SQL query against the ElectionData.MY data lake.

    This is the same data lake the public query-builder (electiondata.my/query-builder)
    uses — it covers everything the other tools cannot: candidate-level demographics
    (age, sex, ethnicity), saluran (polling station) level results, anonymised voter
    rolls, and cross-election analytical questions (margins, malapportionment, trends
    over time). See your instructions for the full schema, join rules, and example
    queries — read that before writing SQL here.

    Only SELECT / WITH ... SELECT is allowed; no DDL, no raw URLs. Voter roll tables
    require an explicit LIMIT of 10000 or less. Results are capped at 200 rows
    regardless of LIMIT, so aggregate or rank in SQL rather than relying on this tool
    to do it.

    Args:
        sql: A single read-only DuckDB SQL statement using the documented dataset names
            as table names (e.g. headline_ballots, headline_stats, voter_roll_ge15).
    """
    settings = get_settings()
    try:
        rows = await asyncio.to_thread(datalake.run_validated_query, sql, DATA_LAKE_ROW_CAP)
    except datalake.QueryNotAllowedError as exc:
        return as_json({"error": str(exc)}, settings.max_tool_items)
    except duckdb.Error as exc:
        return as_json({"error": f"DuckDB error: {exc}"}, settings.max_tool_items)
    return as_json(rows, settings.max_tool_items)


async def show_ui(component: str, props: dict[str, Any] | None = None, **kwargs: Any) -> str:
    """Display a controlled UI component in the chat.

    Args:
        component: One of card, table, alert, candidate.
        props: Component-specific JSON props, passed as ONE dict argument, not as separate
            top-level keyword arguments. Keep props concise and derived from tool data.
            For "table", props must be exactly {"columns": [...], "rows": [...]}. Each entry in
            "columns" is either a field name string or {"key": "field_name", "title": "Display Name"}.
            Each entry in "rows" is an object keyed by those same field names, for example
            {"age": 26, "name": "Taufiq bin Johari"} — never a positional array of values, and
            never use "header" as a key.
            For "candidate", always include name, party, party_uid, coalition, coalition_uid,
            seat, state, election_name, date, type, result, votes, votes_perc from the candidate's
            most recent contest. If you also called search_candidates for this person, include their
            career record as contests, wins, losses (the c, w, l fields). If you also called
            get_seat_results for the same seat and election, include majority, majority_perc,
            voter_turnout, and voter_turnout_perc from that contest too.
    """
    # Tolerate the model passing table/card fields (rows, columns, title, ...) as top-level
    # kwargs instead of nested under props — merge them in rather than failing the call.
    props = {**kwargs, **(props or {})}
    allowed = {"card", "table", "alert", "candidate"}
    if component not in allowed:
        component = "card"
        props = {"title": "ElectionData result", "body": json.dumps(props, ensure_ascii=False)}
    elif component == "table":
        props = _normalize_table_props(props)
    return json.dumps({"__ui__": True, "activity_type": f"ui:{component}", "content": props})


def _normalize_table_props(props: dict[str, Any]) -> dict[str, Any]:
    """Tolerate a {"header": [...], "rows": [[...], ...]} shape from the model and convert
    it to the {"columns": [...], "rows": [{...}, ...]} shape the UI actually renders."""
    header = props.get("header")
    rows = props.get("rows")
    if not (isinstance(header, list) and isinstance(rows, list)):
        return props
    if not all(isinstance(row, list) for row in rows):
        return props
    keys = [str(h) for h in header]
    return {
        "columns": [{"key": key, "title": key} for key in keys],
        "rows": [dict(zip(keys, row, strict=False)) for row in rows],
    }


ELECTIONDATA_TOOLS = [
    search_candidates,
    get_candidate_results,
    search_seats,
    get_seat_results,
    get_contest_result,
    search_parties,
    get_party_results,
    search_elections,
    get_election_party_summary,
    get_election_seat_results,
    get_election_stats,
    get_byelections,
    query_data_lake,
    show_ui,
]
