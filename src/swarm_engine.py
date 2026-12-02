"""Compatibility notice for the retired local-source mutation demo."""

class SRESwarmEngine:
    def __init__(self, *args, **kwargs):
        raise RuntimeError(
            "The source-mutating demo engine is retired. Run python -m src.repair api "
            "and python -m src.repair worker. See docs/OPERATIONS.md."
        )
