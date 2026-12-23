# @author Daniel McCoy Stephenson
"""SaveStore: what has this player done so far?"""

from typing import Protocol, runtime_checkable


@runtime_checkable
class SaveStore(Protocol):
    """data: the player's progress, a dict changed in place; save() keeps it.
    recordRun(length, level, ticks, score, causeOfDeath) adds a finished run
    to it, saves, and returns the obituary."""

    def save(self): ...

    def recordRun(self, length, level, ticks, score, causeOfDeath): ...
