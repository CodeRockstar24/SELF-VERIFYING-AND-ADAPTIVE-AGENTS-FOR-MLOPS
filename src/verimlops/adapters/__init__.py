"""Protocol boundaries and explicitly synthetic in-memory adapters."""

from verimlops.adapters.fakes import InMemoryExecutor, InMemoryProbeSource, StaticProposer
from verimlops.adapters.protocols import Executor, ProbeSource, Proposer

__all__ = [
    "Executor",
    "InMemoryExecutor",
    "InMemoryProbeSource",
    "ProbeSource",
    "Proposer",
    "StaticProposer",
]
