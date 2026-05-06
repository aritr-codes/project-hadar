class HadarError(Exception):
    pass


class StaleEntityError(HadarError):
    pass


class UnknownEntityError(HadarError):
    pass


class ComponentMissingError(HadarError):
    pass


class ComponentAlreadyPresentError(HadarError):
    pass


class SystemContractError(HadarError):
    pass


class PhaseError(HadarError):
    pass


class ReactionDepthExceededError(HadarError):
    pass


class DeterminismError(HadarError):
    pass
