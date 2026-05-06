from enum import Enum


class Phase(Enum):
    INTENT = "intent"
    ACTION = "action"
    RESOLUTION = "resolution"
    REACTION = "reaction"
    BOOKKEEPING = "bookkeeping"
    COMMIT = "commit"


PHASE_ORDER: tuple[Phase, ...] = (
    Phase.INTENT,
    Phase.ACTION,
    Phase.RESOLUTION,
    Phase.REACTION,
    Phase.BOOKKEEPING,
    Phase.COMMIT,
)

MAX_REACTION_SUBPASSES = 4
