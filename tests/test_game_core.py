# @author Daniel McCoy Stephenson
"""The rules played with no screen, files, waiting or shared randomness."""

import ast
import pathlib

import pytest

from arcade_scores import ArcadeScores
from game import ports
from game.adapters import SystemClock, SystemDice
from game.core import SCORE_BOARD, Game
from game_fakes import (
    FakeClock,
    FakeLeaderboard,
    FakeRecorder,
    FakeSaves,
    FakeUsage,
    HeadlessGame,
    HeadlessUi,
    SeededDice,
)
from lib.trace_client import TraceClient
from powerup.powerup import PowerUpType
from progression.save import SaveManager
from recording.usd_recording import UsdRecording

GAME = pathlib.Path(__file__).resolve().parent.parent / "src" / "game"
INNER = [GAME / "core.py"] + sorted((GAME / "ports").glob("*.py"))
FILES = [
    p
    for folder in ("ports", "adapters")
    for p in sorted((GAME / folder).glob("*.py"))
    if p.name != "__init__.py"
]
OUTSIDE = (
    "arcade_scores",
    "asyncio",
    "game.adapters",
    "ophidian",
    "os",
    "preponderous",
    "pygame",
    "random",
    "recording",
    "reporting",
    "strata_view",
    "sys",
    "textui",
    "time",
    "ui",
)


# no file in the package, adapters included, may know of a way to show the game
DISPLAYS = ("ophidian", "preponderous", "pygame", "strata_view", "textui", "ui")
UI_FILES = [
    GAME.parent / "ui" / (name + ".py")
    for name in ("interface", "text_interface", "pygame_interface")
]


def reachesOut(source):
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.append(node.module)
        elif isinstance(node, ast.Call) and getattr(node.func, "id", "") in (
            "print",
            "input",
            "open",
        ):
            found.append(node.func.id)
    calls = ("print", "input", "open")
    return sorted(
        n
        for n in found
        if n in calls or n.startswith(tuple(o + "." for o in OUTSIDE)) or n in OUTSIDE
    )


@pytest.mark.parametrize("path", INNER, ids=lambda p: p.name)
def test_the_rules_never_reach_outside(path):
    assert reachesOut(path.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_one_class_per_port_or_adapter_file(path):
    body = ast.parse(path.read_text(encoding="utf-8")).body
    assert len([n for n in body if isinstance(n, ast.ClassDef)]) == 1


@pytest.mark.parametrize(
    "path", sorted(GAME.rglob("*.py")), ids=lambda p: str(p.relative_to(GAME))
)
def test_nothing_in_the_game_package_knows_a_display(path):
    found = reachesOut(path.read_text(encoding="utf-8"))
    assert [n for n in found if n.split(".")[0] in DISPLAYS] == []


def test_the_rules_are_handed_a_user_interface_rather_than_being_one():
    assert not issubclass(Game, ports.Stage)
    stage = {n for n in vars(ports.Stage) if not n.startswith("_")}
    tree = ast.parse((GAME / "core.py").read_text(encoding="utf-8"))
    asked = [
        (node.attr, ast.unparse(node.value))
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and node.attr in stage
    ]
    assert {name for name, _ in asked} == stage
    assert {owner for _, owner in asked} == {"self.ui"}


@pytest.mark.parametrize("path", UI_FILES, ids=lambda p: p.name)
def test_one_class_per_user_interface_file(path):
    body = ast.parse(path.read_text(encoding="utf-8")).body
    assert len([n for n in body if isinstance(n, ast.ClassDef)]) == 1


def test_the_check_can_fail():
    source = "import random\nfrom game.adapters import SystemDice\nprint(1)\n"
    assert reachesOut(source) == ["game.adapters", "print", "random"]


@pytest.mark.parametrize(
    "port, real, fake",
    [
        (ports.Clock, SystemClock, FakeClock),
        (ports.Dice, SystemDice, SeededDice),
        (ports.Leaderboard, ArcadeScores, FakeLeaderboard),
        (ports.RunRecorder, UsdRecording, FakeRecorder),
        (ports.SaveStore, SaveManager, FakeSaves),
        (ports.UsageReporter, TraceClient, FakeUsage),
    ],
    ids=lambda x: x.__name__,
)
def test_the_real_one_and_the_stand_in_answer_the_port(port, real, fake):
    names = [n for n in vars(port) if not n.startswith("_")]
    assert names
    for name in names:
        assert callable(getattr(real, name)) and callable(getattr(fake, name)), name


def test_a_user_interface_must_answer_every_stage_call():
    for name in (n for n in vars(ports.Stage) if not n.startswith("_")):
        assert name in vars(HeadlessUi), name


def play(seed, ticks):
    """Turns taken from the seed; returns everything that can be seen."""
    game = HeadlessGame(seed=seed)
    keys = SeededDice(seed)
    seen = []
    for _ in range(ticks):
        game.setDirectionIfAllowed(keys.randrange(0, 4))
        game.moveSelectedSnakePart()
        game.updatePowerUps()
        game.endOfTick()
        seen.append((game.level, game.score, len(game.snakeParts), game.tick))
    return seen, game


def test_play_ends_runs_and_starts_new_ones():
    seen, game = play(3, 2000)
    assert game.saveManager.runs, "nobody ever died"
    assert max(length for _, _, length, _ in seen) > 1, "nothing was ever eaten"
    assert game.usageReporter.reports[0] == ("run-ended", {"cause": "collision"})
    i = game.ui.shown.index("collision")
    assert game.ui.shown[i - 1 : i + 3] == [
        "obituary on the console",
        "collision",
        "hold",
        "obituary",
    ]


def test_a_boost_ends_by_the_clock_and_a_pause_does_not_use_it_up():
    game = HeadlessGame()
    normal = game.config.tickSpeed
    game.activatePowerUp(PowerUpType.SPEED)
    assert game.config.tickSpeed < normal
    game.togglePause()
    game.gameClock.time += 3600
    game.togglePause()
    game.updatePowerUps()
    assert game.config.tickSpeed < normal
    game.gameClock.time += 3600
    game.updatePowerUps()
    assert game.config.tickSpeed == normal


def test_a_finished_score_reaches_the_leaderboard():
    board = FakeLeaderboard(best=5)
    game = HeadlessGame(arcadeScores=board)
    game.score = 9
    game.restartRun()
    assert (board.submitted, board.best) == ([(SCORE_BOARD, 9)], 9)
    assert "New best score: 9!" in game.ui.messages


def test_a_new_level_and_an_ascension_are_milestones():
    board = FakeLeaderboard()
    game = HeadlessGame(arcadeScores=board)
    game.restartRun()
    assert board.milestones == [], "dying is not progress"
    for level in range(2, 10):
        game.snakeParts = [game.selectedSnakePart] * len(
            game.environment.grid.getLocations()
        )
        game.checkForLevelProgressAndReinitialize()
        if game.level == 1:
            break
        assert board.milestones[-1] == "level-%d" % level
    assert board.milestones[-1] == "ascended"


def test_ticks_are_recorded_unless_the_run_is_held():
    game = HeadlessGame()
    game.recording = FakeRecorder()
    game.endOfTick()
    game.togglePause()
    game.endOfTick()
    assert game.recording.ticks == [0]
