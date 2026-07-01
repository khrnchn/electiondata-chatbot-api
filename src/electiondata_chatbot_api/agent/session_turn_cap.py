"""Cap the number of turns a single chat session can take.

Bounds how much conversation history accumulates in the agent's in-memory
session store, since num_history_runs replays prior turns (including tool
calls) into every subsequent request.
"""

import logging
from dataclasses import dataclass

from agno.db.base import SessionType

logger = logging.getLogger(__name__)

SESSION_TURN_CAP_MESSAGE = (
    "This conversation has reached its message limit. Please start a new chat to continue."
)


@dataclass(frozen=True)
class SessionTurnCapResult:
    blocked: bool
    current_turns: int
    max_turns: int


async def evaluate_session_turn_cap(*, agent_db, session_id: str, max_turns: int) -> SessionTurnCapResult:
    if max_turns <= 0:
        return SessionTurnCapResult(blocked=False, current_turns=0, max_turns=max_turns)

    try:
        session = agent_db.get_session(session_id=session_id, session_type=SessionType.AGENT)
        turns = len(session.runs) if session and session.runs else 0
    except Exception:
        logger.debug("Failed to evaluate session turn cap for %s", session_id, exc_info=True)
        return SessionTurnCapResult(blocked=False, current_turns=0, max_turns=max_turns)

    return SessionTurnCapResult(blocked=turns >= max_turns, current_turns=turns, max_turns=max_turns)
