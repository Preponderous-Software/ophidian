from textui.textrenderer import TextRenderer

from ophidian import Ophidian
from ui.text_interface import TextInterface
from progression.cosmetics import SKINS_BY_ID
from snake.snakePart import SnakePart


def _makeGame(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(TextRenderer, "enableRawMode", lambda self: None)
    monkeypatch.setattr(TextRenderer, "disableRawMode", lambda self: None)
    return Ophidian(useTextUI=True)


def test_cycle_selected_cosmetic_updates_live_snake_part_color(tmp_path, monkeypatch):
    game = _makeGame(monkeypatch, tmp_path)
    game.saveManager.data["unlockedCosmetics"] = ["default", "ember"]
    game.saveManager.data["selectedCosmetic"] = "default"

    game.cycleSelectedCosmetic()

    assert game.saveManager.data["selectedCosmetic"] == "ember"
    assert game.selectedSnakePart.getColor() == SKINS_BY_ID["ember"]["color"]


def test_cycle_selected_cosmetic_wraps_and_updates_color_each_time(
    tmp_path, monkeypatch
):
    game = _makeGame(monkeypatch, tmp_path)
    game.saveManager.data["unlockedCosmetics"] = ["default", "ember", "frost"]
    game.saveManager.data["selectedCosmetic"] = "frost"

    game.cycleSelectedCosmetic()

    assert game.saveManager.data["selectedCosmetic"] == "default"
    # default has no fixed color, but it must differ from frost's fixed color
    assert game.selectedSnakePart.getColor() != SKINS_BY_ID["frost"]["color"]


def test_notify_queues_the_message_in_text_ui_mode(tmp_path, monkeypatch):
    # regression test: notify() used to only print in text mode, and
    # TextRenderer.renderGrid()'s clearScreen() wipes that print later in
    # the same tick - so speed boosts, second_wind saves, unlocks and biome
    # arrivals were all invisible to text-UI players (see issue #110)
    game = _makeGame(monkeypatch, tmp_path)
    game.ui.uiBanner.queue.clear()

    game.ui.notify("hello")

    assert list(game.ui.uiBanner.queue) == ["hello"]


def test_text_ui_loop_renders_the_queued_message(tmp_path, monkeypatch):
    # the loop itself must hand the banner's current message to the
    # renderer - queuing it in notify() alone would still leave text-UI
    # players with nothing on screen
    game = _makeGame(monkeypatch, tmp_path)
    game.ui.uiBanner.queue.clear()
    game.ui.uiBanner.expiresAt = None

    rendered = []
    monkeypatch.setattr(TextRenderer, "renderGrid", lambda self, *args: None)
    monkeypatch.setattr(TextRenderer, "renderStats", lambda self, *args: None)
    monkeypatch.setattr(TextRenderer, "renderHud", lambda self, *args: None)
    monkeypatch.setattr(TextRenderer, "renderControls", lambda self: None)
    monkeypatch.setattr(TextRenderer, "getKeyPress", lambda self, timeout=0: None)
    monkeypatch.setattr(
        TextRenderer, "renderMessage", lambda self, message: rendered.append(message)
    )
    monkeypatch.setattr(TextInterface, "quitApplication", lambda self: None)
    # one iteration only, and no real sleep between ticks
    game.config.limitTickSpeed = False
    monkeypatch.setattr(
        Ophidian,
        "moveEntity",
        lambda self, entity, direction: setattr(self, "running", False),
    )

    game.ui.notify("Speed boost!")
    game.ui.run()

    assert rendered == ["Speed boost!"]


def test_notify_queues_messages_instead_of_clobbering(tmp_path, monkeypatch):
    # regression test: checkForLevelProgressAndReinitialize's ascension
    # notify() is immediately followed by initialize()'s biome-arrival
    # notify() in the same synchronous call chain, before any frame is ever
    # drawn - a single-slot uiMessage would silently lose the first message
    game = _makeGame(monkeypatch, tmp_path)
    game.config.useTextUI = False  # pretend pygame mode without a real display
    # __init__ already queued a "<name> enters <biome>" notify()
    game.ui.uiBanner.queue.clear()

    game.ui.notify("The ophidian ascends! (Ascension 1)")
    game.ui.notify("Medusa enters The Sunken Grove.")

    assert list(game.ui.uiBanner.queue) == [
        "The ophidian ascends! (Ascension 1)",
        "Medusa enters The Sunken Grove.",
    ]


def test_display_stats_in_console_prints_length_grid_share_and_score(
    tmp_path, monkeypatch, capsys
):
    # the summary quitApplication() leaves in the console on the way out
    game = _makeGame(monkeypatch, tmp_path)
    # a fresh save starts on level 1's 5x5 grid
    assert len(game.environment.grid.getLocations()) == 25
    game.snakeParts = [game.selectedSnakePart] * 5
    game.score = 137
    capsys.readouterr()

    game.ui.displayStatsInConsole()

    assert capsys.readouterr().out.splitlines() == [
        "The ophidian had a length of 5 and took up 20 percent of the world.",
        "Score: 137",
        "-----",
    ]


def test_display_stats_in_console_rounds_the_grid_share_down(
    tmp_path, monkeypatch, capsys
):
    game = _makeGame(monkeypatch, tmp_path)
    assert len(game.environment.grid.getLocations()) == 25
    # 24 of 25 is 96 percent, never rounded up to a full grid
    game.snakeParts = [game.selectedSnakePart] * 24
    capsys.readouterr()

    game.ui.displayStatsInConsole()

    firstLine = capsys.readouterr().out.splitlines()[0]
    assert firstLine.endswith("took up 96 percent of the world.")


def test_text_ui_l_key_toggles_tick_speed_limit(tmp_path, monkeypatch):
    # regression test: the pygame branch of handleKeyDownEvent has always
    # let the player toggle config.limitTickSpeed with 'l', but the text UI
    # branch had no equivalent case at all, even though limitTickSpeed
    # gates the tick sleep in both UI loops identically (see issue #101)
    game = _makeGame(monkeypatch, tmp_path)
    startingValue = game.config.limitTickSpeed

    game.ui.handleKeyDownEvent("l")
    assert game.config.limitTickSpeed == (not startingValue)

    game.ui.handleKeyDownEvent("l")
    assert game.config.limitTickSpeed == startingValue


def test_spawn_snake_part_prefers_an_empty_neighbor_over_occupied_ones(
    tmp_path, monkeypatch
):
    # regression test: spawnSnakePart used to pick a random neighbor with no
    # occupancy check at all, so it could silently stack a new segment
    # directly on top of an existing one (head_start's 2 segments and
    # ascension's startingBonusSegments both spawn several in a row). Here
    # every neighbor except one is deliberately occupied, so a correct
    # implementation has exactly one legal cell to land on.
    game = _makeGame(monkeypatch, tmp_path)
    grid = game.environment.getGrid()

    # the head spawns at a random grid location, which may be on an edge
    # (missing some neighbors) - move it to the center so all 4 neighbors
    # are guaranteed to exist, keeping this test deterministic
    centerX, centerY = grid.getRows() // 2, grid.getColumns() // 2
    tailLocation = grid.getLocationByCoordinates(centerX, centerY)
    game.environment.removeEntity(game.selectedSnakePart)
    game.environment.addEntityToLocation(game.selectedSnakePart, tailLocation)

    # spawnPickup() during initialize() may have placed a pickup on any of
    # these cells before we moved the head here - clear them all so the
    # occupancy setup below is deterministic regardless of where it landed
    leftLocation = grid.getLeft(tailLocation)
    for neighbor in (
        grid.getUp(tailLocation),
        grid.getDown(tailLocation),
        grid.getRight(tailLocation),
        leftLocation,
    ):
        for entityId in list(neighbor.getEntities().keys()):
            neighbor.removeEntity(neighbor.getEntity(entityId))

    # selectedSnakePart's direction defaults to 0 (up), which
    # spawnSnakePart always excludes regardless of occupancy - occupy the
    # remaining two neighbors, leaving exactly "left" empty
    game.environment.addEntityToLocation(
        SnakePart((0, 0, 0)), grid.getDown(tailLocation)
    )
    game.environment.addEntityToLocation(
        SnakePart((0, 0, 0)), grid.getRight(tailLocation)
    )

    game.spawnSnakePart(game.selectedSnakePart, (1, 2, 3))

    newSegment = game.snakeParts[-1]
    assert game.getLocation(newSegment) is grid.getLeft(tailLocation)


def test_the_graphical_drawing_steps_are_noops_in_text_ui_mode(tmp_path, monkeypatch):
    # text mode never opens a window, so there is no gameDisplay or graphik
    # for these to reach for; the text renderer draws the board, banner and
    # HUD itself
    game = _makeGame(monkeypatch, tmp_path)
    game.ui.notify("A message only the text renderer should show")
    assert not hasattr(game.ui, "gameDisplay")
    assert not hasattr(game.ui, "graphik")

    # each would raise AttributeError if it got past its text-UI guard
    game.ui.drawEnvironment()
    game.ui.drawUiMessage()
    game.ui.drawHud()

    # the banner is left queued, its timer unstarted, for the text renderer
    assert game.ui.uiBanner.queue[-1] == "A message only the text renderer should show"
    assert game.ui.uiBanner.expiresAt is None


def test_a_first_level_run_says_what_the_run_is_for(tmp_path, monkeypatch):
    # nothing on screen said that eating grows the snake or that filling a
    # share of the board ends the level; until a level has been cleared,
    # each run starts by saying so (after its biome line)
    game = _makeGame(monkeypatch, tmp_path)
    game.ui.uiBanner.queue.clear()

    game.initialize()

    assert game.ui.uiBanner.queue[-1] == (
        "Eat food to grow. Fill 50% of the board to clear the level."
    )
    assert "enters" in game.ui.uiBanner.queue[-2]


def test_the_goal_line_stops_once_a_level_has_been_cleared(tmp_path, monkeypatch):
    game = _makeGame(monkeypatch, tmp_path)
    game.saveManager.data["lifetimeStats"]["highestLevelReached"] = 2
    game.ui.uiBanner.queue.clear()

    game.initialize()

    assert not any(m.startswith("Eat food to grow") for m in game.ui.uiBanner.queue)
    game.level = 2
    game.saveManager.data["lifetimeStats"]["highestLevelReached"] = 1
    game.ui.uiBanner.queue.clear()
    game.initialize()
    assert not any(m.startswith("Eat food to grow") for m in game.ui.uiBanner.queue)
