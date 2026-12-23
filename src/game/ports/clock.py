# @author Daniel McCoy Stephenson
"""Clock: what time is it?"""

from typing import Protocol, runtime_checkable


@runtime_checkable
class Clock(Protocol):
    """now() -> seconds; only differences mean anything. sleep(seconds) blocks.
    The browser build never sleeps here: its loop awaits instead."""

    def now(self): ...

    def sleep(self, seconds): ...
