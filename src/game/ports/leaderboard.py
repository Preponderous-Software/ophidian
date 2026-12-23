# @author Daniel McCoy Stephenson
"""Leaderboard: what is this player's best, and who else should know?"""

from typing import Protocol, runtime_checkable


@runtime_checkable
class Leaderboard(Protocol):
    """personalBest(board) -> the best kept here, 0 for none; keepBest(board, value)
    keeps a new one; submit(board, value) offers a score to everybody's board.
    reached(milestone) says how far a play got, for the arcade's daily totals.
    None of them raises or waits, and a lost score is not reported."""

    def personalBest(self, board): ...

    def keepBest(self, board, value): ...

    def submit(self, board, value): ...

    def reached(self, milestone): ...
