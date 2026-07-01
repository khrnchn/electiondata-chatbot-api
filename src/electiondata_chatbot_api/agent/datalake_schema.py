"""Schema reference for the query_data_lake tool, adapted from the public
query-builder's own copy-prompt.md (electiondata.my/query-builder) — written
for an LLM to begin with, so reused near verbatim rather than re-derived."""

DATA_LAKE_SCHEMA_REFERENCE = """
## Data lake schema reference (for the query_data_lake tool)

The query_data_lake tool runs DuckDB SQL against these dataset names (used as table names):

- `headline_ballots` — candidate-level results. Every Parliament and DUN contest ever held
  in Malaysia: GE-01 through GE-15, all state elections, all by-elections.
- `headline_stats` — seat-level statistics. Same exhaustive coverage as headline_ballots.
- `voter_demographics` — seat-level voter demographics (sex, age, ethnicity), nationwide
  ethnic groupings. GE-13, GE-14, GE-15 only.
- `voter_demographics_sarawak` / `voter_demographics_sabah` — same as voter_demographics but
  state-specific ethnic breakdowns, Sarawak/Sabah seats only, GE-13/14/15 only.
- `saluran_ballots_ge15` / `_ge14` / `_ge13` / `_nsn_se15` / `_jhr_se15` — candidate ballots
  by individual polling station (saluran). Only these 5 elections have saluran data.
- `saluran_stats_ge15` / `_ge14` / `_ge13` / `_nsn_se15` / `_jhr_se15` — saluran-level stats.
- `voter_roll_ge15` / `_ge14` / `_ge13` / `_nsn_se15` / `_jhr_se15` — anonymised individual
  voter records. Same 5 elections. Up to 22 million rows — always LIMIT 10000 or less.

### headline_ballots
date, election (e.g. GE-15, BY-ELECTION), state, seat (P.### = Parliament, other prefixes =
DUN — filter `seat LIKE 'P.%'` for Parliament-only), candidate_uid, name, sex (M/F),
ethnicity (Malay/Chinese/Indian/Bumi Sarawak/Bumi Sabah/Orang Asli/Other), age (-1 = unknown),
party_uid, party, coalition_uid, coalition, votes, votes_perc, rank,
result (won/lost/lost_deposit/won_uncontested).

### headline_stats
date, election, state, seat, voters_total, ballots_issued, ballots_not_returned,
votes_rejected, votes_valid, majority, n_candidates, voter_turnout, majority_perc,
votes_rejected_perc, ballots_not_returned_perc.

### saluran_ballots_*
date, election, state, seat, dm (polling district code+name, "/UP" = postal votes),
pm (polling centre name), saluran (number), plus the same candidate_uid/name/sex/ethnicity/
age/party_uid/party/coalition_uid/coalition/votes/votes_perc as headline_ballots.
No rank or result column at saluran level.

### saluran_stats_*
date, election, state, seat, dm, pm, saluran, voters_total, ballots_issued,
ballots_not_returned, votes_rejected, votes_valid, voter_turnout, votes_rejected_perc,
ballots_not_returned_perc. Exclude dm LIKE '%/UP%' (postal) when aggregating turnout.

### voter_demographics
date, election, state, seat, voters_total, sex_male, sex_female, age_18_20 ... age_90+
(9 age bins), ethnic_malay, ethnic_chinese, ethnic_indian, ethnic_bumi_sabah,
ethnic_bumi_sarawak, ethnic_orang_asli, ethnic_other, votertype_regular, votertype_early,
votertype_postal_overseas. Counts are absolute — convert to percentages of voters_total
for analysis unless the user wants raw counts. Only one demographic dimension at a time;
for cross-tabs (e.g. women aged 18-20) use voter_roll_* instead.

### voter_demographics_sarawak / voter_demographics_sabah
Same shape as voter_demographics, but ethnic_* columns use state-specific groupings
(Sarawak: ethnic_malay_melanau, ethnic_iban, ethnic_bidayuh, ethnic_orang_ulu, ethnic_kedayan,
ethnic_other_bumi_sarawak; Sabah: ethnic_kadazan_dusun, ethnic_bajau, ethnic_murut,
ethnic_brunei, ethnic_sungai, ethnic_other_bumi_sabah). Offer the user a choice between the
nationwide and state-specific table when the question is about Sarawak/Sabah seats.

### voter_roll_*
uid, birth_year (no age column — compute as needed), sex (Male/Female, full words not M/F),
ethnicity, state, parlimen, dun, dm_vr (residential district), dm (actual voting district —
use this one, not dm_vr, when joining to saluran tables), pm, saluran.

## Join rules
- headline_ballots <-> headline_stats: join on date, election, state, seat (never seat alone).
- saluran_ballots_* <-> saluran_stats_*: join on date, election, state, seat, dm, pm, saluran.
- voter_demographics <-> results: join on date, election, state, seat.
- voter_roll_* <-> saluran tables: join on dm, pm, saluran only (perfectly aligned at saluran
  level). Scope to a seat via voter_roll.parlimen = saluran.seat (Parliament) or
  voter_roll.dun = saluran.seat (DUN). Aggregate voter_roll rows first, then join.
- Geography nests strictly: Parlimen > DUN > DM > PM > Saluran. Saluran data can always be
  summed upward without double-counting.

## Filtering
- General elections: `election LIKE 'GE%'`. State elections: `election LIKE 'SE%' AND state = '<state>'`
  (always pair a state filter with SE elections). Exclude by-elections: `election != 'BY-ELECTION'`.
- nsn_se15 and jhr_se15 both have election = 'SE-15' — distinguish only by state.

## Grouping
Group candidates/parties/coalitions by their _uid columns (stable across renames/relabeling),
but display the readable name/party/coalition column, not the uid, unless asked.

## Coalition lineages (uid prefix is stable across renames)
001-BN (formerly 001-PERIKATAN), 007-PH (formerly 007-BA, 007-PR), 011-PN, 009-GPS, 012-GRS,
000-ALONE = no coalition, 000-BEBAS = independent candidates.

## Important gotchas
- age = -1 and blank percentage fields are missing values, not real data — exclude them.
- won_uncontested seats may have votes = 0 and blank votes_perc — handle separately from won.
- Don't double-count: headline_stats is one row per seat-election; joining it to
  headline_ballots (one row per candidate) duplicates the seat-level row per candidate.
  Dedupe on date+election+state+seat before aggregating seat-level stats after such a join.
- Vote totals/shares come from headline_ballots; turnout/majority/registered voters come
  from headline_stats.
- If the question needs data not in any of these tables (campaign spending, polling, boundaries,
  manifestos, biography beyond the columns above), say so plainly rather than guessing, and
  suggest the closest answerable version of the question.

## Example queries

Smallest winning margins:
```sql
SELECT date, election, state, seat, majority, majority_perc
FROM headline_stats
WHERE majority_perc IS NOT NULL
ORDER BY majority ASC LIMIT 10
```

Most malapportioned seats in the latest general election:
```sql
SELECT date, election, state, seat, voters_total,
       PRINTF('%.2fx', voters_total / AVG(voters_total) OVER ()) AS vs_avg
FROM headline_stats
WHERE election = (SELECT election FROM headline_stats WHERE election LIKE 'GE%' ORDER BY date DESC LIMIT 1)
ORDER BY voters_total DESC
```

Percentage of women MPs over time:
```sql
SELECT election, COUNT(*) AS total_mps,
       COUNT(*) FILTER (WHERE sex = 'F') AS women_mps,
       ROUND(COUNT(*) FILTER (WHERE sex = 'F') * 100.0 / COUNT(*), 1) AS pct_female
FROM headline_ballots
WHERE election LIKE 'GE%' AND result LIKE 'won%'
GROUP BY election ORDER BY election
```

Candidates with the most electoral losses:
```sql
SELECT ANY_VALUE(name) AS candidate, COUNT(*) AS total_losses
FROM headline_ballots
WHERE result NOT LIKE 'won%'
GROUP BY candidate_uid
ORDER BY total_losses DESC LIMIT 10
```
"""
