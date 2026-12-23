# @author Daniel McCoy Stephenson
"""Dice: what does chance decide?"""

from typing import Protocol, runtime_checkable


@runtime_checkable
class Dice(Protocol):
    """The parts of Python's random module the rules use, meaning the same. The
    order they are asked in decides what a seed plays like.

    One draw is not made here: the vendored lib/pyenvlib picks the cell of the
    head, and of a pickup on a full board, with the random module itself.
    """

    def random(self): ...

    def choice(self, options): ...

    def choices(self, options, weights=None, k=1): ...

    def shuffle(self, items): ...

    def randrange(self, start, stop): ...
