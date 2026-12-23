# @author Daniel McCoy Stephenson
"""Stand-ins for game.ports, and a Game with no screen: its ui notes what it shows."""

import random

from config.config import Config
from game.core import Game
from game.ports import Stage


class FakeClock:
    def __init__(self):
        self.time = 1000.0

    def now(self):
        return self.time

    def sleep(self, seconds):
        self.time += seconds


class SeededDice(random.Random):
    """Random itself, apart from the shared one."""


class FakeSaves:
    def __init__(self, **data):
        self.data = {
            "ophidianName": "Test",
            "ascensionLevel": 0,
            "currency": 0,
            "purchasedUpgrades": [],
            "unlockedCosmetics": ["default"],
            "selectedCosmetic": "default",
            "lifetimeStats": {},
            **data,
        }
        self.saves = 0
        self.runs = []

    def save(self):
        self.saves += 1

    def recordRun(self, length, level, ticks, score, causeOfDeath):
        self.runs.append((length, level, ticks, score, causeOfDeath))
        self.save()
        return {"causeOfDeath": causeOfDeath}


class FakeLeaderboard:
    def __init__(self, best=0):
        self.best = best
        self.submitted = []
        self.milestones = []

    def personalBest(self, board):
        return self.best

    def keepBest(self, board, value):
        self.best = value

    def submit(self, board, value):
        self.submitted.append((board, value))

    def reached(self, milestone):
        self.milestones.append(milestone)


class FakeUsage:
    def __init__(self):
        self.reports = []

    def report(self, name, tags=None):
        self.reports.append((name, tags))

    def close(self):
        pass


class FakeRecorder:
    def __init__(self):
        self.ticks = []

    def recordTick(self, game):
        self.ticks.append(game.tick)

    def getTicksRecorded(self):
        return len(self.ticks)

    def close(self):
        return "nowhere"


class HeadlessUi(Stage):
    def __init__(self):
        self.shown = []
        self.messages = []

    def say(self, line):
        self.shown.append("say")

    def notify(self, message):
        self.messages.append(message)

    def boardChanged(self, biome):
        self.shown.append("board " + biome["name"])

    def renderCollisionFrame(self):
        self.shown.append("collision")

    def holdFrame(self, seconds):
        self.shown.append("hold")

    def renderObituaryScreen(self):
        self.shown.append("obituary")

    def printObituaryToConsole(self):
        self.shown.append("obituary on the console")

    def quitApplication(self):
        self.shown.append("quit")


class HeadlessGame(Game):
    def __init__(self, saves=None, seed=1, **ports):
        super().__init__(
            Config(),
            saves or FakeSaves(),
            FakeUsage(),
            gameClock=FakeClock(),
            dice=SeededDice(seed),
            ui=HeadlessUi(),
            **ports,
        )
