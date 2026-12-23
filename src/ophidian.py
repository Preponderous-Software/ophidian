import asyncio
import math
import os
import random
import sys
import time
import arcade_scores
from config.config import Config
from lib.pyenvlib.entity import Entity
from lib.pyenvlib.environment import Environment
from food.food import Food, FOOD_TYPE_GROWTH
from powerup.powerup import (
    PowerUp,
    PowerUpType,
    getPowerUpColor,
    getPowerUpDefinition,
    getPowerUpDurationSeconds,
    getPowerUpHudLabel,
    getPowerUpTextSymbol,
    getScoreMultiplier,
    rollPowerUpType,
)
from powerup.active import ActivePowerUps
from scoring.scoring import (
    applyScoreMultiplier,
    formatScoreLabel,
    getGridFillPercentage,
    pointsForFood,
)
from snake.snakePart import SnakePart
from progression.save import SaveManager
from progression.obituary import formatObituaryScreen
from progression.cosmetics import (
    checkForNewUnlocks,
    getNextCosmeticId,
    getSkinColor,
    getSkinName,
)
from progression.shop import (
    currencyEarnedForRun,
    getActiveUpgradeLabels,
    listUpgrades,
    purchaseUpgrade,
)
from progression.lore import generateOphidianName, getBiome
from progression.ascension import (
    computeGridSizeForLevel,
    shouldAscend,
    applyAscension,
    computeAscensionBonus,
)
from recording.usd_recording import REQUIREMENTS_HINT, UsdRecording
from reporting.usage import createUsageReporter, firstRunNotice
from ui.banner import UiBanner
from ui.shop_screen import PygameShopScreen
from ui.text_wrap import wrapLinesToWidth
from controls.keybindings import (
    ACTION_CYCLE_COSMETIC,
    ACTION_OPEN_SHOP,
    ACTION_QUIT,
    ACTION_RESTART_RUN,
    ACTION_TOGGLE_FULLSCREEN,
    ACTION_TOGGLE_PAUSE,
    ACTION_TOGGLE_TICK_SPEED_LIMIT,
    OPPOSITE_DIRECTIONS,
    RESTART_SENTINEL,
    SWIPE_THRESHOLD_PIXELS,
    TEXT_UI_ACTION_KEYS,
    TEXT_UI_DIRECTION_KEYS,
    buildPygameActionKeys,
    buildPygameDirectionKeys,
    directionTowards,
)

# Geometry of one power-up indicator in the graphical HUD: a label row with
# a duration meter tucked underneath it. The row is taller than the plain
# text rows above it because it carries the meter as well, so the rows of a
# stack of indicators don't collide.
POWER_UP_INDICATOR_ROW_HEIGHT = 24
POWER_UP_INDICATOR_METER_WIDTH = 140
POWER_UP_INDICATOR_METER_HEIGHT = 4
# the mark on the level-progress bar where the level ends
PROGRESS_GOAL_WIDTH = 4

# Type of the obituary screen's text, and the gutter left either side of it.
# The font has to be named here as well as inside Graphik.drawText, because
# the screen measures its lines with it before handing them over to be drawn.
OBITUARY_FONT_NAME = "freesansbold.ttf"
OBITUARY_FONT_SIZE = 18
OBITUARY_SCREEN_MARGIN = 20

# The window icon, found next to this file rather than through the working
# directory, so the game starts the same from the repository root (run.sh),
# from src/, and from the browser build, whose root is src/ itself.
ICON_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "media", "icon.PNG"
)

# True when running as a pygbag build in a web browser. There is no window
# to close and no process to quit there - the tab is closed instead - so the
# quit key is not bound in the browser (see initializeKeyBindings).
RUNNING_IN_BROWSER = sys.platform == "emscripten"

# The arcade's board for the best score on one level; the gateway's
# config/play/boards.yaml declares it under this id.
SCORE_BOARD = "highest-score"


# @author Daniel McCoy Stephenson
# @since August 6th, 2022
class Ophidian:
    def __init__(self, useTextUI=False, recordPath=None):
        self.config = Config()
        self.config.useTextUI = useTextUI

        # Import pygame and graphik only if not using text UI
        if not self.config.useTextUI:
            import pygame

            self.pygame = pygame
            from preponderous.graphik import Graphik

            pygame.init()
            self.initializeGameDisplay()
            pygame.display.set_icon(pygame.image.load(ICON_PATH))
            self.graphik = Graphik(self.gameDisplay)
        else:
            from textui.textrenderer import TextRenderer

            self.pygame = None
            self.textRenderer = TextRenderer(self.config)
            self.textRenderer.enableRawMode()

        self.initializeKeyBindings()
        self.saveManager = SaveManager()
        if self.saveManager.data["ophidianName"] is None:
            self.saveManager.data["ophidianName"] = generateOphidianName()
            self.saveManager.save()
        self.usageReporter = self.initializeUsageReporting()
        self.lastObituary = None
        self.running = True
        self.snakeParts = []
        self.level = 1
        # base tick speed captured once so shop/ascension bonuses can derive
        # an effective tick speed each run without compounding across restarts
        self.baseTickSpeed = self.config.tickSpeed
        # rebuilt from the saved level so the bonus survives a relaunch
        self.ascensionBonus = computeAscensionBonus(
            self.saveManager.data["ascensionLevel"]
        )
        self.uiBanner = UiBanner()
        # timers for collected power-ups; must exist before initialize(),
        # which clears them for the starting run
        self.activePowerUps = ActivePowerUps()
        self.tickSpeedBeforeBoost = None
        # see holdFrame(): set only while the async pygame loop is running
        self.deferFrameHolds = False
        self.heldFrames = []
        # see openShop(): the graphical shop is opened by the async loop
        self.shopRequested = False
        # where the current touch/mouse press went down (handlePointerGesture)
        self.pointerDownAt = None
        # the arcade's leaderboard; None anywhere but the browser build
        self.arcadeScores = arcade_scores.start()
        self.initialize()
        self.tick = 0
        self.score = 0
        self.changedDirectionThisTick = False
        self.collision = False
        # --record <path>: every tick of the session is recorded to this
        # .usda file (recording/usd_recording.py); None records nothing
        self.recording = UsdRecording(recordPath) if recordPath is not None else None

    def initializeGameDisplay(self):
        if self.config.useTextUI:
            return  # No display needed for text UI

        if self.config.fullscreen:
            self.gameDisplay = self.pygame.display.set_mode(
                (self.config.displayWidth, self.config.displayHeight),
                self.pygame.FULLSCREEN,
            )
        else:
            self.gameDisplay = self.pygame.display.set_mode(
                (self.config.displayWidth, self.config.displayHeight),
                self.pygame.RESIZABLE,
            )

    def initializeLocationWidthAndHeight(self):
        if self.config.useTextUI:
            return  # Not needed for text UI

        x, y = self.gameDisplay.get_size()
        self.locationWidth = x / self.environment.getGrid().getRows()
        self.locationHeight = y / self.environment.getGrid().getColumns()

    # Draws the environment in its entirety.
    def drawEnvironment(self):
        if self.config.useTextUI:
            return  # Rendering handled separately in text UI

        for locationId in self.environment.getGrid().getLocations():
            location = self.environment.getGrid().getLocation(locationId)
            self.drawLocation(
                location,
                location.getX() * self.locationWidth - 1,
                location.getY() * self.locationHeight - 1,
                self.locationWidth + 2,
                self.locationHeight + 2,
            )

    # Returns the color that a location should be displayed as.
    def getColorOfLocation(self, location):
        if location == -1:
            color = self.config.white
        else:
            color = self.config.white
            if location.getNumEntities() > 0:
                topEntityId = list(location.getEntities().keys())[-1]
                topEntity = location.getEntity(topEntityId)
                return topEntity.getColor()
        return color

    # Draws a location at a specified position.
    def drawLocation(self, location, xPos, yPos, width, height):
        if self.collision == True:
            color = self.config.red
        else:
            color = self.getColorOfLocation(location)
        self.graphik.drawRectangle(xPos, yPos, width, height, color)

    def awardPointsForFood(self):
        """Banks the points one growth-food pickup is worth.

        Score accumulates per pickup instead of being recalculated from the
        ophidian's current size, so the score-multiplier power-up can double
        what a bite is worth while it runs without retroactively doubling -
        and then un-doubling - everything banked before it (see issue #73).
        What a bite is worth lives in scoring/scoring.py; this method only
        decides when one is earned and at what multiplier.
        """
        basePoints = pointsForFood(
            len(self.snakeParts), len(self.environment.grid.getLocations())
        )
        self.score += applyScoreMultiplier(basePoints, self.getActiveScoreMultiplier())

    def getActiveScoreMultiplier(self):
        """The combined score multiplier of every power-up currently running.

        Multiplied together rather than picked from, so two multiplier
        power-ups running at once would compound instead of one silently
        winning. 1.0 when nothing is active, or when what is active doesn't
        touch scoring.
        """
        multiplier = 1.0
        for powerUpType, _ in self.activePowerUps.statuses():
            multiplier *= getScoreMultiplier(powerUpType)
        return multiplier

    def getScoreLabel(self):
        """The current score, annotated with any multiplier now running.

        The same string the text UI's stats block shows, so neither UI has to
        restate when a multiplier is worth annotating.
        """
        return formatScoreLabel(self.score, self.getActiveScoreMultiplier())

    def displayStatsInConsole(self):
        length = len(self.snakeParts)
        numLocations = len(self.environment.grid.getLocations())
        percentage = getGridFillPercentage(length, numLocations)
        print(
            "The ophidian had a length of",
            length,
            "and took up",
            percentage,
            "percent of the world.",
        )
        print("Score:", self.score)
        print("-----")

    def checkForLevelProgressAndReinitialize(self):
        self.reportScore()
        if (
            len(self.snakeParts)
            > len(self.environment.grid.getLocations())
            * self.config.levelProgressPercentageRequired
        ):
            if shouldAscend(
                self.level,
                self.config.gridSize,
                self.config.minGridSize,
                self.config.maxGridSize,
            ):
                self.ascensionBonus = applyAscension(self.saveManager.data)
                self.saveManager.save()
                self.level = 1
                self.notify(
                    f"The ophidian ascends! (Ascension {self.saveManager.data['ascensionLevel']})"
                )
            else:
                self.level += 1
        self.initialize()

    def restartRun(self):
        """Ends the current run on the player's 'r' key.

        The run is recorded first, so restarting banks its currency,
        obituary and lifetime stats exactly like dying or quitting does -
        previously 'r' jumped straight to reinitializing and silently threw
        all of that away (see issue #113).

        Recording lives here rather than inside
        checkForLevelProgressAndReinitialize because the collision path
        calls that method too, and has already recorded the run by then.
        """
        self.recordCurrentRun("restart")
        self.checkForLevelProgressAndReinitialize()

    def initializeUsageReporting(self):
        """Builds the usage reporter from the save's usageReporting block and
        reports that the game started.

        The one-time notice goes out first, and only while the save predates
        the block; saving right after is what stops it from showing again.
        The reporter's report() returns at once and never raises, so this
        runs on the main thread without a frame ever waiting on it, and the
        "usageReporting": {"enabled": false} switch in save.json (the notice
        says so) yields a client that does nothing at all, as do the
        TRACE_USAGE_REPORTING=off and DO_NOT_TRACK=1 environment variables,
        which the client checks first.
        """
        if self.saveManager.usageReportingNoticeDue:
            print(firstRunNotice(self.saveManager.data.get("usageReporting")))
            self.saveManager.save()
        reporter = createUsageReporter(self.saveManager.data.get("usageReporting"))
        reporter.report("startup")
        return reporter

    def recordCurrentRun(self, causeOfDeath, presentedByRenderer=False):
        # one run-ended event per run, however it ended; the cause is the
        # only tag besides the version the client adds, and nothing about the player or the machine goes with it
        self.usageReporter.report("run-ended", tags={"cause": causeOfDeath})
        # bank currency earned this run before folding it into lifetime stats;
        # recordRun() below calls saveManager.save() which persists both
        earnedCurrency = currencyEarnedForRun(len(self.snakeParts))
        self.saveManager.data["currency"] = (
            self.saveManager.data.get("currency", 0) + earnedCurrency
        )
        self.lastObituary = self.saveManager.recordRun(
            length=len(self.snakeParts),
            level=self.level,
            ticks=self.tick,
            score=self.score,
            causeOfDeath=causeOfDeath,
        )
        newlyUnlocked = checkForNewUnlocks(self.saveManager.data)
        if newlyUnlocked:
            for skinId in newlyUnlocked:
                self.notify("New skin unlocked: " + getSkinName(skinId) + "!")
            self.saveManager.save()
        # presentedByRenderer says a renderer is about to show this same
        # obituary as part of a frame. In graphical mode the console copy is
        # a log kept beside the window and is wanted either way; in text mode
        # the console *is* the screen, so the two would be one stream and the
        # obituary would appear twice in any redirected output.
        if not (presentedByRenderer and self.config.useTextUI):
            self.printObituaryToConsole()

    def printObituaryToConsole(self):
        """Prints the just-recorded obituary and lifetime chronicle to the console.

        Called at most once per run-ending event (from recordCurrentRun), so
        this never doubles up even when restartUponCollision immediately
        starts a new life.
        """
        for line in formatObituaryScreen(
            self.lastObituary, self.saveManager.data["lifetimeStats"]
        ):
            print(line)
        print("-----")

    def notify(self, message):
        """Player-facing feedback: printed to console and queued on
        self.uiBanner, which both UI loops render from.

        The queue is needed in text mode too: a bare print() is wiped by
        TextRenderer.renderGrid()'s clearScreen() later in the very same
        tick, so every notification was previously invisible there (see
        issue #110). In text mode the console copy therefore only survives
        in redirected/piped output - the banner is what the player sees.
        Gameplay code only ever calls notify(); each renderer decides how
        to show the queued message."""
        print(message)
        self.uiBanner.push(message)

    def drawUiMessage(self):
        if self.config.useTextUI:
            return
        width, _ = self.gameDisplay.get_size()
        self.uiBanner.draw(self.graphik, width, self.config.black, self.config.white)

    def getActiveUpgradesSummary(self):
        return getActiveUpgradeLabels(
            self.saveManager.data, self.secondWindAvailableThisRun
        )

    def drawHud(self):
        """Score, currency, active-upgrades and active-power-up readout,
        always visible (not just inside the shop) so the player isn't stuck
        checking their balance or what they own by reopening the shop
        mid-run. Drawn just below the banner strip so the two never overlap.

        The score shares the first line with the currency rather than taking
        a line of its own, because graphik centres each string on the x it is
        given and two centred strings on one row would sit on top of each
        other. Until it was added here the score was only ever visible in the
        text UI and in the end-of-run summary (see issue #124).

        The optional lines flow upwards into whatever space the ones above
        them left free, so a run with no upgrades owned doesn't render its
        power-up lines with a blank row above them.
        """
        if self.config.useTextUI:
            return
        width, _ = self.gameDisplay.get_size()
        currency = self.saveManager.data.get("currency", 0)
        self.graphik.drawText(
            f"Score: {self.getScoreLabel()} | Currency: {currency}",
            width // 2,
            45,
            14,
            self.config.black,
        )
        lineY = 63
        labels = self.getActiveUpgradesSummary()
        if labels:
            self.graphik.drawText(
                " | ".join(labels), width // 2, lineY, 12, self.config.black
            )
            lineY += 18
        for status in self.getActivePowerUpStatuses():
            self.drawPowerUpIndicator(status, width // 2, lineY)
            lineY += POWER_UP_INDICATOR_ROW_HEIGHT

    def drawPowerUpIndicator(self, status, centerX, centerY):
        """One power-up's indicator: symbol, label, seconds left, and a meter
        that drains as its timer does.

        The status record arrives as plain numbers from gameplay and is
        formatted here, so each renderer presents an indicator in its own
        idiom. The meter is drawn from fractionRemaining rather than from the
        rounded-up seconds beside it, which is what makes an expiring
        power-up drain smoothly instead of stepping down once a second, and
        what makes a refreshed timer visibly jump back to full.

        The filled portion takes the power-up's own color - the same one it
        was collected in on the grid - so which of several stacked
        indicators is running out is readable without stopping to read the
        labels.
        """
        self.graphik.drawText(
            f"[{status['symbol']}] {status['label']}: "
            f"{math.ceil(status['secondsRemaining'])}s",
            centerX,
            centerY,
            12,
            self.config.black,
        )
        meterX = centerX - POWER_UP_INDICATOR_METER_WIDTH // 2
        meterY = centerY + 9
        self.graphik.drawRectangle(
            meterX,
            meterY,
            POWER_UP_INDICATOR_METER_WIDTH,
            POWER_UP_INDICATOR_METER_HEIGHT,
            self.config.gray,
        )
        filledWidth = int(POWER_UP_INDICATOR_METER_WIDTH * status["fractionRemaining"])
        if filledWidth > 0:
            self.graphik.drawRectangle(
                meterX,
                meterY,
                filledWidth,
                POWER_UP_INDICATOR_METER_HEIGHT,
                status["color"],
            )

    def renderCollisionFrame(self):
        """Presents the one frame a run died on, in whichever UI is in use.

        Called while self.collision is still set and before the pause that
        lets the player read it, so each renderer gets the board as it stood
        at the moment of death rather than the replacement one that
        initialize() puts up straight afterwards.

        The text UI previously had no counterpart to the graphical repaint
        here at all, which left it reporting nothing whatsoever when a run
        ended: the collision branch of TextRenderer.renderGrid was
        unreachable under the default restartUponCollision, and the console
        copies of the death message and the obituary are both wiped by the
        clearScreen() at the top of the next renderGrid - the same erasure
        that made notifications invisible in issue #110 (see issue #133).

        The obituary is part of this frame in text mode because the terminal
        has no second screen to give it; the graphical UI keeps showing its
        own obituary screen after the pause, which is a screen of its own.
        """
        if self.config.useTextUI:
            self.textRenderer.renderGrid(
                self.environment, self.snakeParts, self.collision
            )
            self.textRenderer.renderObituary(
                formatObituaryScreen(
                    self.lastObituary, self.saveManager.data["lifetimeStats"]
                )
            )
        else:
            self.drawEnvironment()
            self.pygame.display.update()

    def renderObituaryScreen(self):
        """Briefly overlays the obituary + chronicle screen on the pygame display.

        No-op when there's nothing recorded yet, and for the text UI, which
        gets its version either from renderCollisionFrame (a run that ended
        in a collision, where the epitaph belongs to the death frame) or
        from printObituaryToConsole (a run the player quit or restarted).

        The narrative line is more than twice as wide as the window when it
        is rendered as one string, and graphik centres it, so both ends -
        the ophidian's name and its cause of death - used to be clipped away
        (see issue #139). It is therefore wrapped to the window here, using
        the font drawText will render it with. The wrapping lives here
        rather than in formatObituaryScreen because the text UI shares that
        formatting and has no pixel width to wrap against - its terminal
        wraps for it.
        """
        if self.config.useTextUI or self.lastObituary is None:
            return
        lines = formatObituaryScreen(
            self.lastObituary, self.saveManager.data["lifetimeStats"]
        )
        width, height = self.gameDisplay.get_size()
        font = self.pygame.font.Font(OBITUARY_FONT_NAME, OBITUARY_FONT_SIZE)
        lines = wrapLinesToWidth(
            lines,
            lambda text: font.size(text)[0],
            width - 2 * OBITUARY_SCREEN_MARGIN,
        )
        self.graphik.drawRectangle(0, 0, width, height, self.config.black)
        lineHeight = 24
        startY = height // 2 - (len(lines) * lineHeight) // 2
        for index, line in enumerate(lines):
            if not line:
                continue
            self.graphik.drawText(
                line,
                width // 2,
                startY + index * lineHeight,
                OBITUARY_FONT_SIZE,
                self.config.white,
            )
        self.pygame.display.update()
        self.holdFrame(1.5)

    def holdFrame(self, seconds):
        """Leaves what was just presented on screen for `seconds`.

        Outside the async pygame loop (the text UI, tests, and the obituary
        shown on the way out of the desktop game) this is a plain sleep. In
        the loop it must not block: a browser only paints a canvas once
        control returns to it, so a sleep there would freeze the tab and
        show none of the frames being held. The loop is given a copy of the
        frame instead and replays it, for the same length of time and in the
        same order, before it draws the next one (replayHeldFrames) - so
        the collision frame and the obituary screen are still shown one
        after the other, on the desktop and in the browser alike.
        """
        if self.deferFrameHolds:
            self.heldFrames.append((self.gameDisplay.copy(), seconds))
        else:
            time.sleep(seconds)

    async def replayHeldFrames(self):
        """Presents the frames holdFrame() set aside, each for as long as
        it asked to be held, yielding to the event loop throughout."""
        while self.heldFrames:
            frame, seconds = self.heldFrames.pop(0)
            self.gameDisplay.blit(frame, (0, 0))
            self.pygame.display.update()
            await asyncio.sleep(seconds)

    def quitApplication(self):
        # leaving: nothing will replay a deferred frame, so the obituary is
        # held for real (see holdFrame)
        self.deferFrameHolds = False
        if not self.collision:
            self.recordCurrentRun("quit")
            self.renderObituaryScreen()
        self.displayStatsInConsole()
        self.finishRecording()
        # gives a report still in flight a moment to finish; nothing waits
        # on one that has not started
        self.usageReporter.close()
        if self.config.useTextUI:
            self.textRenderer.disableRawMode()
        else:
            self.pygame.quit()
        quit()

    def finishRecording(self):
        """Writes the --record stage, once, on the way out."""
        if self.recording is None:
            return
        path = self.recording.close()
        print(f"Recorded {self.recording.getTicksRecorded()} ticks to {path}")
        self.recording = None

    def getLocation(self, entity: Entity):
        locationID = entity.getLocationID()
        grid = self.environment.getGrid()
        # Grid.getLocation() does a raw dict lookup and raises KeyError for
        # an ID that isn't a real location (e.g. an entity's default -1
        # sentinel from Entity.__init__ that was never overwritten by
        # addEntity) - guard so callers get the -1 sentinel they already
        # check for instead of an unhandled crash (see issue #22).
        if locationID not in grid.getLocations():
            return -1
        return grid.getLocation(locationID)

    def getLocationAndGrid(self, entity: Entity):
        locationID = entity.getLocationID()
        grid = self.environment.getGrid()
        return grid, grid.getLocation(locationID)

    def moveEntity(self, entity: Entity, direction):
        grid, location = self.getLocationAndGrid(entity)

        newLocation = -1
        # get new location
        if direction == 0:
            newLocation = grid.getUp(location)
        elif direction == 1:
            newLocation = grid.getLeft(location)
        elif direction == 2:
            newLocation = grid.getDown(location)
        elif direction == 3:
            newLocation = grid.getRight(location)

        if newLocation == -1:
            # location doesn't exist, we're at a border
            return

        # if new location has a snake part already
        for eid in newLocation.getEntities():
            e = newLocation.getEntity(eid)
            if type(e) is SnakePart:
                # invincibility power-up: collisions simply don't land while
                # it is running. The move is dropped rather than letting the
                # head share a cell with its own body (which would leave the
                # snake overlapping itself once the power-up expires) - the
                # player keeps full steering control, so this stalls for a
                # tick instead of ending the run. Checked before second_wind
                # so a power-up never burns the paid-for upgrade.
                if self.activePowerUps.isActive(PowerUpType.INVINCIBILITY):
                    return
                # second_wind upgrade: the first collision each run is
                # converted into a near-miss instead of ending the run;
                # only the second collision in the same run actually kills
                if self.secondWindAvailableThisRun:
                    self.secondWindAvailableThisRun = False
                    self.notify("The ophidian narrowly survives!")
                    return
                # we have a collision
                self.collision = True
                print("The ophidian collides with itself and ceases to be.")
                self.recordCurrentRun("collision", presentedByRenderer=True)
                self.renderCollisionFrame()
                self.holdFrame(self.config.tickSpeed * 20)
                # a no-op in the text UI, whose collision frame carries the
                # obituary; the 2D and 3D windows show a screen of their own
                self.renderObituaryScreen()
                if self.config.restartUponCollision:
                    self.checkForLevelProgressAndReinitialize()
                else:
                    self.running = False
                return

        # move entity
        location.removeEntity(entity)
        newLocation.addEntity(entity)
        entity.lastPosition = location

        # move all attached snake parts
        if entity.hasPrevious():
            self.movePreviousSnakePart(entity)

        if self.config.debug:
            print(
                "[EVENT] ",
                entity.getName(),
                "moved to (",
                newLocation.getX(),
                ",",
                newLocation.getY(),
                ")",
            )

        pickup = None
        # check for something collectible - food grows the snake, a power-up
        # grants its timed effect instead
        for eid in newLocation.getEntities():
            e = newLocation.getEntity(eid)
            if type(e) is Food or type(e) is PowerUp:
                pickup = e

        if pickup is None:
            return

        pickupColor = pickup.getColor()

        self.removeEntity(pickup)
        self.spawnPickup()
        if type(pickup) is PowerUp:
            self.activatePowerUp(pickup.getPowerUpType())
        else:
            self.spawnSnakePart(entity.getTail(), pickupColor)
            # only growth food is worth points; a power-up pays out through
            # its effect instead
            self.awardPointsForFood()

    def movePreviousSnakePart(self, snakePart):
        previousSnakePart = snakePart.previousSnakePart

        previousSnakePartLocation = self.getLocation(previousSnakePart)

        if previousSnakePartLocation == -1:
            print("Error: A previous snake part's location was unexpectantly -1.")
            time.sleep(1)
            self.quitApplication()
            return

        targetLocation = snakePart.lastPosition

        # move entity
        previousSnakePartLocation.removeEntity(previousSnakePart)
        targetLocation.addEntity(previousSnakePart)
        previousSnakePart.lastPosition = previousSnakePartLocation

        if previousSnakePart.hasPrevious():
            self.movePreviousSnakePart(previousSnakePart)

    def removeEntityFromLocation(self, entity: Entity):
        location = self.getLocation(entity)
        if location.isEntityPresent(entity):
            location.removeEntity(entity)

    def removeEntity(self, entity: Entity):
        self.removeEntityFromLocation(entity)

    def openShop(self):
        """Opens the upgrade shop. Text UI gets a console menu (that's its
        native UI); pygame mode gets a real in-window screen (runPygameShop)
        instead of blocking on stdin behind the graphical window.

        Either one blocks the run loop for as long as the player browses, so
        the time that costs is measured here and given back to the power-up
        timers afterwards - see restorePowerUpTimeSpentAway.

        The graphical shop is a loop of its own that has to yield to the
        event loop every frame (it is async so it can run in a browser), and
        a key press is handled synchronously, so in pygame mode this only
        asks for it: the run loop opens it before the next frame
        (visitPygameShop). The key still returns RESTART_SENTINEL, so that
        frame does not advance the snake either way.
        """
        if self.config.useTextUI:
            openedAt = time.time()
            self.openTextShop()
            self.restorePowerUpTimeSpentAway(openedAt)
        else:
            self.shopRequested = True

    async def visitPygameShop(self):
        """Runs the graphical shop the player asked for, and gives running
        power-ups back the time it took, as openShop() does for the text
        shop."""
        self.shopRequested = False
        openedAt = time.time()
        await self.runPygameShop()
        self.restorePowerUpTimeSpentAway(openedAt)

    def restorePowerUpTimeSpentAway(self, leftAt):
        """Gives running power-ups back the real time the loop spent away
        from the board.

        Power-up timers are wall-clock based, so anything that holds the run
        loop drains them: a 5s boost was gone after a minute spent in the
        shop, and invincibility (3s) could not survive a shop visit at all
        (issue #132). This is the same debt togglePause() settles for a held
        run, owed by the other thing that stops the board.

        Nothing is credited while the run is paused: pausedAt was recorded
        before this interval began, so the eventual resume already shifts by
        a span that contains it, and crediting here as well would hand the
        same seconds over twice.
        """
        if self.paused:
            return
        self.activePowerUps.shiftDeadlines(time.time() - leftAt)

    def openTextShop(self):
        self.textRenderer.disableRawMode()
        try:
            data = self.saveManager.data
            upgrades = listUpgrades()
            purchasedUpgrades = data.get("purchasedUpgrades", [])
            print("\n=== Ophidian Shop ===")
            print("Currency: {}".format(data.get("currency", 0)))
            for index, upgrade in enumerate(upgrades, start=1):
                ownedTag = " (owned)" if upgrade["id"] in purchasedUpgrades else ""
                print(
                    "{}. {} - cost {}{}".format(
                        index, upgrade["name"], upgrade["cost"], ownedTag
                    )
                )
                print("   {}".format(upgrade["description"]))
            print("0. Exit shop")
            choice = input("Choose an upgrade to purchase (0 to exit): ").strip()
            if choice and choice != "0":
                try:
                    selectedNumber = int(choice)
                    # bounds-checked rather than left to IndexError, since a
                    # negative index would buy an upgrade from the list's end
                    if not 1 <= selectedNumber <= len(upgrades):
                        raise IndexError(selectedNumber)
                    selectedUpgrade = upgrades[selectedNumber - 1]
                except (ValueError, IndexError):
                    print("Invalid selection.")
                else:
                    success, message = purchaseUpgrade(data, selectedUpgrade["id"])
                    print(message)
                    if success:
                        self.saveManager.save()
        finally:
            self.textRenderer.enableRawMode()

    async def runPygameShop(self):
        """Delegates to PygameShopScreen: its own poll/handle/draw loop,
        scoped to just the shop, so purchasing upgrades stays visible and
        interactive without blocking on stdin behind the graphical window."""
        await PygameShopScreen(
            self.pygame,
            self.graphik,
            lambda: self.gameDisplay,
            self.config,
            self.saveManager,
            self.quitApplication,
        ).run()

    def initializeKeyBindings(self):
        """Builds this run's key tables for whichever UI is in use.

        Only the spelling of a key differs between the two UIs, so this is
        the one place either of them is consulted; every rule the keys
        trigger lives once, below.
        """
        if self.config.useTextUI:
            # copied rather than referenced so a table belongs to the
            # instance either way - the pygame builders below hand back a
            # fresh dict, and rebinding a key on one game must not reach
            # into the module-level table every other game reads
            self.directionKeys = dict(TEXT_UI_DIRECTION_KEYS)
            self.actionKeys = dict(TEXT_UI_ACTION_KEYS)
        else:
            self.directionKeys = buildPygameDirectionKeys(self.pygame)
            self.actionKeys = buildPygameActionKeys(self.pygame)
            if RUNNING_IN_BROWSER:
                # nothing to quit to in a browser tab: the key would only
                # leave a dead canvas behind
                self.actionKeys = {
                    key: action
                    for key, action in self.actionKeys.items()
                    if action != ACTION_QUIT
                }

    def handleKeyDownEvent(self, key):
        """Turns one key press into the gameplay rule it stands for.

        Both run loops call this - the key is a character in text mode and
        a pygame key code in graphical mode, and the tables built by
        initializeKeyBindings() are the only part that knows the
        difference. Keys bound to nothing are ignored.

        Returns RESTART_SENTINEL when the press left a board that must not
        be advanced in the same frame; both loops have to honour that
        identically (issue #117).
        """
        if key in self.directionKeys:
            self.setDirectionIfAllowed(self.directionKeys[key])
            return None
        action = self.actionKeys.get(key)
        if action is None:
            return None
        return self.performAction(action)

    def handlePointerDown(self, position):
        """A touch or mouse press going down: where it went down is kept
        until it comes up (handlePointerGesture). The browser game reads a
        press on its on-screen keys here first (strata_view.web)."""
        self.pointerDownAt = position

    def handlePointerGesture(self, downAt, upAt):
        """Steers the snake from a touch (or mouse) press, for a phone,
        which has no keyboard.

        A press that travelled at least SWIPE_THRESHOLD_PIXELS is a swipe
        and steers the way it travelled. A shorter one is a tap and steers
        towards where it landed, measured from the middle of the snake's
        head. Either goes through setDirectionIfAllowed, so a gesture is
        bound by exactly the rules a direction key is: no reversing into
        the neck, one turn per tick.
        """
        dx = upAt[0] - downAt[0]
        dy = upAt[1] - downAt[1]
        if math.hypot(dx, dy) < SWIPE_THRESHOLD_PIXELS:
            headLocation = self.getLocation(self.selectedSnakePart)
            if headLocation == -1:
                return
            headX = (headLocation.getX() + 0.5) * self.locationWidth
            headY = (headLocation.getY() + 0.5) * self.locationHeight
            dx = upAt[0] - headX
            dy = upAt[1] - headY
        direction = directionTowards(dx, dy)
        if direction is not None:
            self.setDirectionIfAllowed(direction)

    def setDirectionIfAllowed(self, direction):
        """Turns the snake, unless the turn is one of the two that are not
        allowed: reversing into its own neck, or a second turn in a tick
        the snake has already turned in (which would otherwise let two keys
        pressed between ticks add up to a reversal).
        """
        if self.changedDirectionThisTick:
            return
        if self.selectedSnakePart.getDirection() == OPPOSITE_DIRECTIONS[direction]:
            return
        self.selectedSnakePart.setDirection(direction)
        self.changedDirectionThisTick = True

    def performAction(self, action):
        """Carries out one non-directional action, whichever UI its key was
        pressed in. Returns RESTART_SENTINEL for the actions that leave a
        board the current frame must not advance.
        """
        if action == ACTION_QUIT:
            self.running = False
        elif action == ACTION_TOGGLE_TICK_SPEED_LIMIT:
            self.config.limitTickSpeed = not self.config.limitTickSpeed
            # the change is only otherwise visible as the snake's pace, so
            # say which way the toggle went
            self.uiBanner.pushNow(
                "Speed limit on: normal pace."
                if self.config.limitTickSpeed
                else "Speed limit off: the snake runs as fast as it can."
            )
        elif action == ACTION_TOGGLE_FULLSCREEN:
            self.config.fullscreen = not self.config.fullscreen
            self.initializeGameDisplay()
        elif action == ACTION_CYCLE_COSMETIC:
            self.cycleSelectedCosmetic()
        elif action == ACTION_RESTART_RUN:
            self.restartRun()
            return RESTART_SENTINEL
        elif action == ACTION_OPEN_SHOP:
            self.openShop()
            return RESTART_SENTINEL
        elif action == ACTION_TOGGLE_PAUSE:
            self.togglePause()
        else:
            # an action a key table can produce but nothing here handles is
            # a binding that would silently do nothing - the same drift
            # this dispatch exists to remove, so it is raised rather than
            # swallowed. No key press can reach here without having been
            # found in a table first, so this is a programming error and
            # never player input.
            raise ValueError("Unhandled action: " + str(action))
        return None

    def togglePause(self):
        """Holds the run where it stands, or lets it go again.

        Both loops keep polling input and redrawing while held - only the
        movement step and the tick counter are suspended - so the game
        still answers the keyboard and both UIs can say that it is paused.

        Resuming pushes the power-up deadlines forward by however long the
        hold lasted. Their timers are wall-clock based rather than tick
        based, so without that a boost would quietly drain to nothing while
        the game sat still and be gone the instant play resumed (issue
        #130). Nothing else needs the same treatment: the tick counter is
        advanced by endOfTick(), which skips paused frames outright.
        """
        self.paused = not self.paused
        if self.paused:
            self.pausedAt = time.time()
        else:
            if self.pausedAt is not None:
                self.activePowerUps.shiftDeadlines(time.time() - self.pausedAt)
            self.pausedAt = None

    def drawPauseNotice(self):
        """Says so, over the middle of the board, while the run is held.

        The graphical counterpart of TextRenderer.renderPauseNotice: a held
        run redraws every frame exactly like a running one, so without this
        the only difference on screen is that nothing moves.
        """
        if self.config.useTextUI or not self.paused:
            return
        width, height = self.gameDisplay.get_size()
        self.graphik.drawText(
            "PAUSED - press space to resume",
            width // 2,
            height // 2,
            20,
            self.config.black,
        )

    def cycleSelectedCosmetic(self):
        currentCosmetic = self.saveManager.data.get("selectedCosmetic", "default")
        nextCosmetic = getNextCosmeticId(self.saveManager.data, currentCosmetic)
        self.saveManager.data["selectedCosmetic"] = nextCosmetic
        self.saveManager.save()
        # apply immediately to the live snake part, not just on next restart
        self.selectedSnakePart.setColor(self.resolveSelectedCosmeticColor())
        self.notify("Skin selected: " + getSkinName(nextCosmetic))

    def getLocationDirection(self, direction, grid, location):
        if direction == 0:
            return grid.getUp(location)
        elif direction == 1:
            return grid.getLeft(location)
        elif direction == 2:
            return grid.getDown(location)
        elif direction == 3:
            return grid.getRight(location)

    def spawnSnakePart(self, snakePart: SnakePart, color):
        self.attachSnakePart(
            snakePart, color, self.chooseLocationForNewSegment(snakePart)
        )

    def attachSnakePart(self, snakePart: SnakePart, color, location):
        newSnakePart = SnakePart(color)
        snakePart.setPrevious(newSnakePart)
        newSnakePart.setNext(snakePart)
        self.environment.addEntityToLocation(newSnakePart, location)
        self.snakeParts.append(newSnakePart)

    def spawnStartingSegments(self, count):
        """Grows the body a run starts with, as one path laid out in advance.

        Growing it a random neighbor at a time let the tail wall itself in,
        which stacked the next segment on the body (see issue #188). Only a
        board too small to hold the path falls back to that, and no board
        the game builds is: 8 parts always fit on the smallest, 5x5.
        """
        head = self.selectedSnakePart
        path = self.findStartingBodyPath(count)
        if path is None:
            for _ in range(count):
                self.spawnSnakePart(head.getTail(), head.getColor())
            return
        for location in path:
            self.attachSnakePart(head.getTail(), head.getColor(), location)

    def findStartingBodyPath(self, length):
        """A random path of `length` cells leading away from the head, or
        None if there isn't one. It shares no cell with itself or the head,
        and stays out of the cell the head enters next.

        Searches depth-first so that a walk which boxes itself in backs up
        and tries another turn. Expects the head to be alone on the board.
        """
        grid = self.environment.getGrid()
        head = self.selectedSnakePart
        headLocation = self.getLocation(head)
        excludedLocation = self.getLocationDirection(
            head.getDirection(), grid, headLocation
        )

        def extend(path):
            if len(path) == length + 1:
                return path[1:]
            neighbors = [
                self.getLocationDirection(direction, grid, path[-1])
                for direction in range(4)
            ]
            candidates = [
                neighbor
                for neighbor in neighbors
                if neighbor != -1
                and neighbor != excludedLocation
                and neighbor not in path
            ]
            random.shuffle(candidates)
            for candidate in candidates:
                found = extend(path + [candidate])
                if found is not None:
                    return found
            return None

        return extend([headLocation])

    def holdsPickup(self, location):
        for eid in location.getEntities():
            entity = location.getEntity(eid)
            if type(entity) is Food or type(entity) is PowerUp:
                return True
        return False

    def chooseLocationForNewSegment(self, snakePart: SnakePart):
        grid, location = self.getLocationAndGrid(snakePart)

        # excludedLocation keeps a new segment out of the cell the head is
        # facing, which it enters next; among the rest, prefer a cell with
        # no entities so new segments never silently stack on an existing
        # snake part or hide a food entity underneath one. Only the head's
        # direction is ever set, so it has to be the head's that is read
        head = snakePart.getHead()
        _, headLocation = self.getLocationAndGrid(head)
        excludedLocation = self.getLocationDirection(
            head.getDirection(), grid, headLocation
        )
        neighbors = [
            self.getLocationDirection(direction, grid, location)
            for direction in range(4)
        ]
        onGridNeighbors = [neighbor for neighbor in neighbors if neighbor != -1]
        emptyCandidates = [
            neighbor
            for neighbor in onGridNeighbors
            if neighbor != excludedLocation and neighbor.getNumEntities() == 0
        ]
        if emptyCandidates:
            return random.choice(emptyCandidates)
        if onGridNeighbors:
            # every unoccupied neighbor is taken (or the only one is
            # excluded) - fall back to any on-grid neighbor rather than
            # looping forever or crashing on a full grid. Stacking on the
            # body is preferred to covering a pickup, which moveEntity()
            # would treat as a collision (see issues #109 and #188)
            fallbackCandidates = [
                neighbor for neighbor in onGridNeighbors if neighbor != excludedLocation
            ] or onGridNeighbors
            return random.choice(
                [
                    neighbor
                    for neighbor in fallbackCandidates
                    if not self.holdsPickup(neighbor)
                ]
                or fallbackCandidates
            )
        # no on-grid neighbors at all (grid too small to have any) - stack on
        # the current location rather than crashing
        return location

    def spawnPickup(self):
        """Spawns the next collectible on the board.

        config.growthFoodSpawnRate of them are growth food; the rest are
        power-ups, drawn from the registry by spawn weight (see
        powerup/powerup.py).
        """
        if random.random() < self.config.growthFoodSpawnRate:
            pickup = Food(self.config.red, FOOD_TYPE_GROWTH)
        else:
            pickup = PowerUp(rollPowerUpType())

        # a pickup must land on an empty location: moveEntity() checks the
        # destination for a SnakePart before it ever looks for something
        # collectible, so a pickup spawned underneath a segment isn't just
        # hidden - it's a cell that kills the player instead of rewarding
        # them (see issue #109). Choosing from the set of empty locations,
        # rather than redrawing random locations until one happens to be
        # empty, also can't spin forever once the snake has filled the grid.
        grid = self.environment.getGrid()
        emptyLocations = [
            location
            for location in grid.getLocations().values()
            if location.getNumEntities() == 0
        ]
        if emptyLocations:
            self.environment.addEntityToLocation(pickup, random.choice(emptyLocations))
        else:
            # every cell is occupied - there is no legal spot left, but the
            # board should still have something on it for when one frees up
            self.environment.addEntity(pickup)

    def activatePowerUp(self, powerUpType):
        """Starts (or refreshes) a collected power-up.

        The effect is applied only on a fresh activation: collecting a
        power-up that is already running extends its timer instead of
        compounding the effect (e.g. halving an already-halved tick speed).
        """
        newlyActivated = self.activePowerUps.activate(
            powerUpType, getPowerUpDurationSeconds(powerUpType)
        )
        if newlyActivated:
            self.applyPowerUpEffect(powerUpType)
        self.notify(getPowerUpDefinition(powerUpType)["activationMessage"])

    def applyPowerUpEffect(self, powerUpType):
        """Applies what a power-up actually does to the running game.

        The one place a new power-up type needs gameplay code; everything
        else about it (spawning, timing, both HUDs) is driven off the
        registry. Invincibility has no entry here because it is read
        directly off activePowerUps in moveEntity().
        """
        if powerUpType == PowerUpType.SPEED:
            definition = getPowerUpDefinition(powerUpType)
            self.tickSpeedBeforeBoost = self.config.tickSpeed
            self.config.tickSpeed = (
                self.tickSpeedBeforeBoost / definition["tickSpeedMultiplier"]
            )

    def revertPowerUpEffect(self, powerUpType):
        """Undoes applyPowerUpEffect() when a power-up runs out."""
        if powerUpType == PowerUpType.SPEED and self.tickSpeedBeforeBoost is not None:
            self.config.tickSpeed = self.tickSpeedBeforeBoost
            self.tickSpeedBeforeBoost = None

    def updatePowerUps(self):
        """Expires power-ups whose timers have run out, and reverts them.

        Called once per tick from both UI loops so power-ups are time-based
        (real seconds) rather than tick-count-based, which would otherwise
        let limitTickSpeed being toggled off make one last forever.
        """
        for powerUpType in self.activePowerUps.expire():
            self.revertPowerUpEffect(powerUpType)
            self.notify(getPowerUpDefinition(powerUpType)["expiryMessage"])

    def getActivePowerUpStatuses(self):
        """One indicator record per power-up currently running.

        A power-up's activation banner expires after UiBanner.durationSeconds
        (2s) while the power-up itself can last longer, so without this the
        snake spent the tail of every boost moving faster for reasons the
        player could no longer see (see issue #114).

        Each record carries only plain data - the symbol and color that the
        power-up is already recognized by on the grid, the seconds left as
        a number, and how much of the duration those seconds are as a
        fraction of one. Nothing is pre-formatted, so each renderer presents an
        indicator in its own idiom (a drawn meter, an ASCII one) and gameplay
        code stays out of the UI. Both loops already call updatePowerUps()
        once per iteration, so the values are naturally fresh with no extra
        bookkeeping.

        fractionRemaining is what makes the countdown read smoothly: it
        falls continuously across frames, where the whole seconds beside it
        only change once a second. Clamped to at most 1 because collecting a
        power-up that is already running refreshes its timer to a full
        duration.
        """
        statuses = []
        for powerUpType, secondsRemaining in self.activePowerUps.statuses():
            durationSeconds = getPowerUpDurationSeconds(powerUpType)
            statuses.append(
                {
                    "label": getPowerUpHudLabel(powerUpType),
                    "symbol": getPowerUpTextSymbol(powerUpType),
                    "color": getPowerUpColor(powerUpType),
                    "secondsRemaining": secondsRemaining,
                    "durationSeconds": durationSeconds,
                    "fractionRemaining": (
                        min(1.0, secondsRemaining / durationSeconds)
                        if durationSeconds > 0
                        else 0.0
                    ),
                }
            )
        return statuses

    def resolveSelectedCosmeticColor(self):
        # Falls back to the original random-color behavior for "default"
        # or any unresolvable/unknown cosmetic id.
        color = getSkinColor(self.saveManager.data.get("selectedCosmetic", "default"))
        if color is not None:
            return color
        return (
            random.randrange(50, 200),
            random.randrange(50, 200),
            random.randrange(50, 200),
        )

    def reportScore(self):
        """Offers the score just finished to the arcade's leaderboard.

        Called by checkForLevelProgressAndReinitialize, which every score
        ends in - a collision, a restart, a level cleared - before it is
        reset. The
        client sends it only for a player signed in to the arcade, and keeps
        this browser's best for everyone (see arcade_scores.py).
        """
        if self.arcadeScores is None or self.score <= 0:
            return
        best = self.arcadeScores.personalBest(SCORE_BOARD)
        self.arcadeScores.submit(SCORE_BOARD, self.score)
        if self.score > best:
            self.arcadeScores.keepBest(SCORE_BOARD, self.score)
            if best > 0:
                self.notify(f"New best score: {self.score}!")

    def initialize(self):
        self.collision = False
        self.score = 0
        self.snakeParts = []
        self.tick = 0
        # a board nobody has played yet is never held: restarting out of a
        # paused run must not hand the player a frozen new one
        self.paused = False
        self.pausedAt = None
        purchasedUpgrades = self.saveManager.data.get("purchasedUpgrades", [])
        # effective tick speed is always derived from the stored base each
        # time (never mutated in place), so ascension/slow_starter bonuses
        # don't compound across restarts
        ascensionTickSpeedMultiplier = (
            self.ascensionBonus["tickSpeedMultiplier"]
            if self.ascensionBonus is not None
            else 1
        )
        effectiveTickSpeed = self.baseTickSpeed * ascensionTickSpeedMultiplier
        # slow_starter upgrade: first level only
        if "slow_starter" in purchasedUpgrades and self.level == 1:
            effectiveTickSpeed *= 1.25
        self.config.tickSpeed = effectiveTickSpeed
        # power-ups are reset on every initialize() (new run/level) so one
        # never carries over into a life the player didn't earn it in. No
        # effect needs reverting here: tickSpeed is recomputed from the
        # stored base just above.
        self.activePowerUps.clear()
        self.tickSpeedBeforeBoost = None
        # second_wind upgrade: one near-miss available per run, consumed in moveEntity()
        self.secondWindAvailableThisRun = "second_wind" in purchasedUpgrades
        gridSize = computeGridSizeForLevel(
            self.level,
            self.config.gridSize,
            self.config.minGridSize,
            self.config.maxGridSize,
        )
        self.environment = Environment("Level " + str(self.level), gridSize)
        self.initializeLocationWidthAndHeight()
        biome = getBiome(self.level)
        if not self.config.useTextUI:
            self.pygame.display.set_caption(
                f"Ophidian - {biome['name']} (Level {self.level})"
            )
        self.selectedSnakePart = SnakePart(self.resolveSelectedCosmeticColor())
        self.environment.addEntity(self.selectedSnakePart)
        self.snakeParts.append(self.selectedSnakePart)
        # head_start upgrade: begin the run with 2 extra pre-grown segments
        startingSegments = 2 if "head_start" in purchasedUpgrades else 0
        if self.ascensionBonus is not None:
            startingSegments += self.ascensionBonus["startingBonusSegments"]
        self.spawnStartingSegments(startingSegments)
        ophidianName = self.saveManager.data["ophidianName"]
        self.notify(f"{ophidianName} enters {biome['name']}. {biome['flavorText']}")
        if self.level == 1 and self.saveManager.data["lifetimeStats"].get(
            "highestLevelReached", 1
        ) <= 1:
            # until a level has been cleared, every UI says what the run is for
            self.notify(self.goalMessage())
        # after the body, so that no segment is ever laid over the pickup
        self.spawnPickup()

    def goalMessage(self):
        """What a run is for, in one line: how to grow and when a level ends
        (the share the progress bar fills towards)."""
        required = int(round(self.config.levelProgressPercentageRequired * 100))
        return f"Eat food to grow. Fill {required}% of the board to clear the level."

    def endOfTick(self):
        """Closes out one movement step, for both UI loops.

        Only the sleep is gated on limitTickSpeed - one loop iteration is
        exactly one moveEntity call either way, so the tick counter and the
        per-tick direction latch have to advance every iteration. Gating
        those on limitTickSpeed too meant that pressing 'l' left
        changedDirectionThisTick permanently True after the first turn (it
        is reset nowhere else, not even in initialize()), locking the snake
        into one direction, and froze self.tick so runs recorded a stale
        ticksSurvived (see issue #112).

        A paused frame is not a tick: nothing moved, so counting it would
        overstate the ticksSurvived the run is recorded with, and clearing
        the direction latch would hand out one extra turn per held frame.
        It sleeps regardless of limitTickSpeed, since a held game has no
        reason to spin the processor at full speed (issue #130).
        """
        delay = self.tickDelay()
        if delay:
            time.sleep(delay)
        self.advanceTick()

    def tickDelay(self):
        """How long endOfTick waits: the tick speed while the run is held
        or the tick limit is on, otherwise nothing."""
        if self.paused or self.config.limitTickSpeed:
            return self.config.tickSpeed
        return 0

    def advanceTick(self):
        """endOfTick's bookkeeping, apart from its wait, so the async pygame
        loop can await the wait instead of blocking on it."""
        if self.paused:
            return
        if self.recording is not None:
            self.recording.recordTick(self)
        self.tick += 1
        self.changedDirectionThisTick = False

    async def endOfTickAsync(self):
        """endOfTick for the async pygame loop: the same wait, awaited, so
        a browser gets control back every frame (even at a delay of 0)."""
        await asyncio.sleep(self.tickDelay())
        self.advanceTick()

    def moveSelectedSnakePart(self):
        """The one movement step of a tick, shared by both UI loops.

        Kept in one place (rather than duplicated as a direction if/elif
        chain per loop) so the graphical and text UIs cannot drift apart on
        what a tick does - the recurring problem behind PRs #92, #95 and
        #99.
        """
        self.moveEntity(self.selectedSnakePart, self.selectedSnakePart.getDirection())

    def run(self):
        if self.config.useTextUI:
            self.runTextUI()
        else:
            asyncio.run(self.runPygameUI())

    def runTextUI(self):
        """Run the game with text-based UI"""
        while self.running:
            # power-ups are neither aged nor expired while the run is held;
            # togglePause() gives back the time the hold cost them
            if not self.paused:
                self.updatePowerUps()

            # Check for key press (non-blocking)
            restarted = False
            key = self.textRenderer.getKeyPress(timeout=0)
            if key:
                restarted = self.handleKeyDownEvent(key) == RESTART_SENTINEL

            # Move snake based on direction. Skipped on a restart frame so
            # the freshly initialized board is presented before it advances
            # - see runPygameUI, which must agree (issue #117) - and while
            # the run is held, which is the whole of what pausing does to
            # gameplay.
            if not restarted and not self.paused:
                self.moveSelectedSnakePart()

            # Render the game state
            percentage = len(self.snakeParts) / len(
                self.environment.grid.getLocations()
            )
            self.textRenderer.renderGrid(
                self.environment, self.snakeParts, self.collision
            )
            # uiBanner.current() advances/expires the queue and must be
            # called exactly once per frame, mirroring UiBanner.draw() in
            # the pygame loop
            self.textRenderer.renderMessage(self.uiBanner.current())
            self.textRenderer.renderStats(
                self.level,
                len(self.snakeParts),
                self.score,
                percentage,
                self.getActiveScoreMultiplier(),
            )
            self.textRenderer.renderHud(
                self.saveManager.data.get("currency", 0),
                self.getActiveUpgradesSummary(),
                self.getActivePowerUpStatuses(),
            )
            self.textRenderer.renderPauseNotice(self.paused)
            self.textRenderer.renderControls()

            self.endOfTick()

        self.quitApplication()

    async def runPygameUI(self):
        """Run the game with pygame graphical UI.

        Async so the same loop runs as a pygbag build in a browser, which
        needs control back once a frame: every wait in it is awaited
        rather than slept (endOfTickAsync, replayHeldFrames, the shop).
        """
        self.deferFrameHolds = True
        try:
            await self.runPygameFrames()
        finally:
            self.deferFrameHolds = False
        self.quitApplication()

    async def runPygameFrames(self):
        while self.running:
            # mirrors runTextUI: nothing about a held run ages, and both
            # loops have to agree on that as much as on anything else
            if not self.paused:
                self.updatePowerUps()

            # tracked across the whole event drain rather than acted on
            # inside it: `continue` in the for loop only advanced to the
            # next event, which left the graphical UI moving the snake in
            # the very frame a run restarted while the text UI did not
            # (issue #117). The drain still finishes either way, so events
            # queued behind the restart key aren't silently dropped.
            restarted = False
            for event in self.pygame.event.get():
                if event.type == self.pygame.QUIT:
                    self.quitApplication()
                elif event.type == self.pygame.KEYDOWN:
                    if self.handleKeyDownEvent(event.key) == RESTART_SENTINEL:
                        restarted = True
                elif event.type == self.pygame.WINDOWRESIZED:
                    self.initializeLocationWidthAndHeight()
                elif event.type == self.pygame.MOUSEBUTTONDOWN:
                    # a touch arrives as a mouse press as well, in a
                    # browser and on the desktop alike
                    self.handlePointerDown(event.pos)
                elif event.type == self.pygame.MOUSEBUTTONUP:
                    if self.pointerDownAt is not None:
                        self.handlePointerGesture(self.pointerDownAt, event.pos)
                    self.pointerDownAt = None

            if self.shopRequested:
                await self.visitPygameShop()

            if not restarted and not self.paused:
                self.moveSelectedSnakePart()

            # a run that just ended set its collision frame and obituary
            # aside rather than sleeping on them (see holdFrame)
            await self.replayHeldFrames()

            self.gameDisplay.fill(self.config.white)
            self.drawEnvironment()
            x, y = self.gameDisplay.get_size()

            # draw progress bar
            percentage = len(self.snakeParts) / len(
                self.environment.grid.getLocations()
            )
            self.pygame.draw.rect(
                self.gameDisplay, self.config.black, (0, y - 20, x, 20)
            )
            if percentage < self.config.levelProgressPercentageRequired / 2:
                self.pygame.draw.rect(
                    self.gameDisplay, self.config.red, (0, y - 20, x * percentage, 20)
                )
            elif percentage < self.config.levelProgressPercentageRequired:
                self.pygame.draw.rect(
                    self.gameDisplay,
                    self.config.yellow,
                    (0, y - 20, x * percentage, 20),
                )
            else:
                self.pygame.draw.rect(
                    self.gameDisplay, self.config.green, (0, y - 20, x * percentage, 20)
                )
            self.pygame.draw.rect(
                self.gameDisplay, self.config.black, (0, y - 20, x, 20), 1
            )
            # where the level ends, so the bar shows how far there is to go
            goalX = int(x * self.config.levelProgressPercentageRequired)
            self.pygame.draw.rect(
                self.gameDisplay,
                self.config.white,
                (goalX - PROGRESS_GOAL_WIDTH // 2, y - 20, PROGRESS_GOAL_WIDTH, 20),
            )

            self.drawHud()
            self.drawUiMessage()
            self.drawPauseNotice()
            self.pygame.display.update()

            await self.endOfTickAsync()


import argparse


def parseArguments(argv=None):
    parser = argparse.ArgumentParser(description="Ophidian - A snake game")
    parser.add_argument(
        "--text-ui",
        action="store_true",
        help="Use text-based UI instead of graphical UI",
    )
    parser.add_argument(
        "--2d",
        dest="flat",
        action="store_true",
        help="Play in the classic 2D window instead of the 3D one",
    )
    parser.add_argument(
        "--strata",
        action="store_true",
        help="Insist on the 3D window: stop with the reason if it can't start, "
        "instead of falling back to 2D",
    )
    parser.add_argument(
        "--reduced-motion",
        dest="reducedMotion",
        action="store_true",
        help="In the 3D window, move pieces a cell at a time instead of "
        "sliding them between cells",
    )
    parser.add_argument(
        "--record",
        metavar="PATH",
        help="Record the session as a time-sampled OpenUSD stage (.usda); needs "
        "the optional usd-recorder package (" + REQUIREMENTS_HINT + ")",
    )
    return parser.parse_args(argv)


# Where the 3D window can run: Strata publishes libraries for these only.
STRATA_PLATFORMS = ("linux", "win32")


def chooseInterface(args, platform=None):
    """Which UI to start: "text", "2d" or "3d". 3D is the default on Linux
    and Windows desktops; the browser build doesn't come through here (it
    starts from main.py)."""
    platform = sys.platform if platform is None else platform
    if args.text_ui:
        return "text"
    if args.flat:
        return "2d"
    if args.strata or platform in STRATA_PLATFORMS:
        return "3d"
    return "2d"


if __name__ == "__main__":
    args = parseArguments()
    if args.record is not None and not UsdRecording.isAvailable():
        sys.exit(
            "--record needs the optional usd-recorder package: " + REQUIREMENTS_HINT
        )

    if chooseInterface(args) == "3d":
        from strata_view import StrataUnavailable

        try:
            try:
                from strata_view.game import runStrataGame
            except ImportError as error:
                # the 3D view is drawn by graphik's grid3d package, which
                # an older graphik doesn't have
                raise StrataUnavailable(
                    "graphik's 3D grid view isn't installed (%s)" % error
                )
            runStrataGame(recordPath=args.record, reducedMotion=args.reducedMotion)
            sys.exit(0)
        except StrataUnavailable as reason:
            if args.strata:
                sys.exit("The 3D window couldn't start: %s." % reason)
            print(
                "The 3D view isn't available here: %s.\n"
                "Starting the 2D game instead (--2d skips this check)." % reason
            )

    ophidian = Ophidian(useTextUI=args.text_ui, recordPath=args.record)
    ophidian.run()
