# @author Daniel McCoy Stephenson
"""UsageReporter: should the maintainers know this happened?"""

from typing import Protocol, runtime_checkable


@runtime_checkable
class UsageReporter(Protocol):
    """report(name, tags) never raises or waits; close() gives one in flight a
    moment. One that is switched off does nothing."""

    def report(self, name, tags=None): ...

    def close(self): ...
