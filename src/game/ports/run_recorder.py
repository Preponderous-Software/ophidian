# @author Daniel McCoy Stephenson
"""RunRecorder: what happened on every tick?"""

from typing import Protocol, runtime_checkable


@runtime_checkable
class RunRecorder(Protocol):
    """recordTick(game) keeps the board as it is now; close() writes it all once
    and returns where; getTicksRecorded() -> how many."""

    def recordTick(self, game): ...

    def close(self): ...

    def getTicksRecorded(self): ...
