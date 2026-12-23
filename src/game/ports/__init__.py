# @author Daniel McCoy Stephenson
"""What the rules need from outside: one interface per file (see game)."""

from game.ports.clock import Clock
from game.ports.dice import Dice
from game.ports.leaderboard import Leaderboard
from game.ports.run_recorder import RunRecorder
from game.ports.save_store import SaveStore
from game.ports.stage import Stage
from game.ports.usage_reporter import UsageReporter

__all__ = [
    "Clock",
    "Dice",
    "Leaderboard",
    "RunRecorder",
    "SaveStore",
    "Stage",
    "UsageReporter",
]
