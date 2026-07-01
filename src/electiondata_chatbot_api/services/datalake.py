"""Read-only DuckDB access to the public ElectionData.MY data lake (Parquet over HTTP).

This is the same data source and the same datasets as the public query-builder
(lake.electiondata.my / electiondata.my/query-builder) — queried server-side instead
of in-browser DuckDB-WASM. Safety mirrors that query-builder's own validator.ts:
only SELECT/WITH statements, dataset names substituted for fixed parquet URLs (no
raw URLs in agent-supplied SQL), and a forced row cap on the voter-roll datasets.
"""

import re
from functools import lru_cache
from typing import Any

import duckdb

LAKE_BASE = "https://lake.electiondata.my"

DATASETS: dict[str, str] = {
    "headline_ballots": f"{LAKE_BASE}/results_headline/headline_ballots.parquet",
    "headline_stats": f"{LAKE_BASE}/results_headline/headline_stats.parquet",
    "voter_demographics": f"{LAKE_BASE}/seat_info/demographics.parquet",
    "voter_demographics_sarawak": f"{LAKE_BASE}/seat_info/demographics_sarawak.parquet",
    "voter_demographics_sabah": f"{LAKE_BASE}/seat_info/demographics_sabah.parquet",
    "saluran_ballots_ge15": f"{LAKE_BASE}/results_saluran/ge15_ballots.parquet",
    "saluran_ballots_ge14": f"{LAKE_BASE}/results_saluran/ge14_ballots.parquet",
    "saluran_ballots_ge13": f"{LAKE_BASE}/results_saluran/ge13_ballots.parquet",
    "saluran_ballots_nsn_se15": f"{LAKE_BASE}/results_saluran/nsn_se15_ballots.parquet",
    "saluran_ballots_jhr_se15": f"{LAKE_BASE}/results_saluran/jhr_se15_ballots.parquet",
    "saluran_stats_ge15": f"{LAKE_BASE}/results_saluran/ge15_stats.parquet",
    "saluran_stats_ge14": f"{LAKE_BASE}/results_saluran/ge14_stats.parquet",
    "saluran_stats_ge13": f"{LAKE_BASE}/results_saluran/ge13_stats.parquet",
    "saluran_stats_nsn_se15": f"{LAKE_BASE}/results_saluran/nsn_se15_stats.parquet",
    "saluran_stats_jhr_se15": f"{LAKE_BASE}/results_saluran/jhr_se15_stats.parquet",
    "voter_roll_ge15": f"{LAKE_BASE}/voter_rolls/ge15_2022.parquet",
    "voter_roll_ge14": f"{LAKE_BASE}/voter_rolls/ge14_2018.parquet",
    "voter_roll_ge13": f"{LAKE_BASE}/voter_rolls/ge13_2013.parquet",
    "voter_roll_nsn_se15": f"{LAKE_BASE}/voter_rolls/nsn_se15_2023.parquet",
    "voter_roll_jhr_se15": f"{LAKE_BASE}/voter_rolls/jhr_se15_2022.parquet",
}

# Older aliases the public query-builder still accepts; kept so SQL copied from
# its example prompts (which predate the per-election saluran split) still works.
LEGACY_ALIASES: dict[str, str] = {
    "results_ballots": "headline_ballots",
    "results_stats": "headline_stats",
    "saluran_ballots": "saluran_ballots_ge15",
    "saluran_stats": "saluran_stats_ge15",
}

VOTER_ROLL_DATASETS = [name for name in DATASETS if name.startswith("voter_roll")]
VOTER_ROLL_LIMIT = 10_000

_URL_PATTERN = re.compile(r"https?://|ftp://", re.IGNORECASE)
_LIMIT_PATTERN = re.compile(r"\bLIMIT\s+(\d+)", re.IGNORECASE)
_READ_ONLY_PATTERN = re.compile(r"^\s*(WITH|SELECT)\b", re.IGNORECASE)
_FORBIDDEN_PATTERN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ATTACH|DETACH|COPY|PRAGMA|INSTALL|LOAD|EXPORT|IMPORT|CALL|CREATE|ALTER|SET)\b",
    re.IGNORECASE,
)


class QueryNotAllowedError(ValueError):
    """Raised when agent-supplied SQL fails the safety gate before reaching DuckDB."""


def prepare_query(raw_sql: str) -> str:
    """Validate raw_sql and substitute dataset names for their parquet URLs.

    Mirrors the public query-builder's validator.ts: no raw URLs, read-only
    statements only, and a forced row cap on voter-roll datasets.
    """
    sql = raw_sql.strip().rstrip(";")

    if ";" in sql:
        raise QueryNotAllowedError("Only a single statement is allowed — remove the extra ';'.")
    if not _READ_ONLY_PATTERN.match(sql):
        raise QueryNotAllowedError("Only SELECT or WITH ... SELECT statements are allowed.")
    if _FORBIDDEN_PATTERN.search(sql):
        raise QueryNotAllowedError("This statement contains a keyword that isn't allowed in a read-only query.")
    if _URL_PATTERN.search(sql):
        raise QueryNotAllowedError("Raw URLs are not allowed — use one of the approved dataset names instead.")

    referenced_voter_rolls = [name for name in VOTER_ROLL_DATASETS if re.search(rf"\b{name}\b", sql, re.IGNORECASE)]
    if referenced_voter_rolls:
        limit_match = _LIMIT_PATTERN.search(sql)
        if not limit_match:
            raise QueryNotAllowedError(
                "Voter roll datasets contain up to 22 million rows — add LIMIT 10000 or less to this query."
            )
        if int(limit_match.group(1)) > VOTER_ROLL_LIMIT:
            raise QueryNotAllowedError(f"LIMIT on a voter roll dataset must be {VOTER_ROLL_LIMIT} or less.")

    aliases = {**DATASETS, **{alias: DATASETS[target] for alias, target in LEGACY_ALIASES.items()}}
    for name, url in aliases.items():
        sql = _substitute_table(sql, name, url)
    return sql


# Words that can follow a table name in a FROM/JOIN clause without being an alias for it.
_NON_ALIAS_KEYWORDS = (
    "WHERE|GROUP|ORDER|LIMIT|HAVING|JOIN|ON|USING|UNION|INNER|LEFT|RIGHT|FULL|CROSS|"
    "OFFSET|QUALIFY|WINDOW|AS\\s+SELECT"
)


def _substitute_table(sql: str, name: str, url: str) -> str:
    """Replace `name` with read_parquet('url') only where it names a table (after FROM/JOIN),
    preserving whatever alias already follows it there. Every other occurrence of `name`
    (e.g. `name.column` qualified references elsewhere in the query) is left untouched,
    since it now resolves against that same alias — read_parquet() itself can't be
    dot-qualified, only a proper alias can.
    """
    pattern = re.compile(
        rf"(\bFROM\b|\bJOIN\b|,)\s*{name}\b(?:\s+(?:AS\s+)?(?!(?:{_NON_ALIAS_KEYWORDS})\b)([A-Za-z_]\w*))?",
        re.IGNORECASE,
    )

    def replace(match: re.Match[str]) -> str:
        keyword, alias = match.group(1), match.group(2)
        sep = ", " if keyword == "," else f"{keyword} "
        return f"{sep}read_parquet('{url}') AS {alias or name}"

    return pattern.sub(replace, sql)


@lru_cache
def _connection() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs;")
    return con


def query(sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    """Run sql with bound params on an isolated cursor and return rows as dicts."""
    cursor = _connection().cursor()
    cursor.execute(sql, params or [])
    columns = [d[0] for d in cursor.description]
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def run_validated_query(raw_sql: str, row_cap: int) -> list[dict[str, Any]]:
    """prepare_query + query, with a hard server-side row cap regardless of LIMIT."""
    sql = prepare_query(raw_sql)
    rows = query(sql)
    return rows[:row_cap]
