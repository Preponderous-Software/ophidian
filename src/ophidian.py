import asyncio
import math
import os
import sys
import arcade_scores
from config.config import Config
from game.adapters import SystemClock, SystemDice
from game.core import Game
from scoring.scoring import (
    getGridFillPercentage,
)
from progression.save import SaveManager
from progression.obituary import formatObituaryScreen
from progression.shop import (
    listUpgrades,
    purchaseUpgrade,
)
from progression.lore import generateOphidianName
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


# @author Daniel McCoy Stephenson
# @since August 6th, 2022
class Ophidian(Game):
    """The game in a window or a terminal: the rules are in game/core.py."""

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
        usageReporter = self.initializeUsageReporting()
        self.uiBanner = UiBanner()
        # see holdFrame(): set only while the async pygame loop is running
        self.deferFrameHolds = False
        self.heldFrames = []
        # see openShop(): the graphical shop is opened by the async loop
        self.shopRequested = False
        # where the current touch/mouse press went down (handlePointerGesture)
        self.pointerDownAt = None
        super().__init__(
            self.config,
            self.saveManager,
            usageReporter,
            gameClock=SystemClock(),
            dice=SystemDice(),
            # the arcade's leaderboard; None anywhere but the browser build
            arcadeScores=arcade_scores.start(),
        )
        # --record <path>: every tick of the session is recorded to this
        # .usda file (recording/usd_recording.py)
        if recordPath is not None:
            self.recording = UsdRecording(recordPath)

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

    def say(self, line):
        print(line)

    def boardChanged(self, biome):
        self.initializeLocationWidthAndHeight()
        if not self.config.useTextUI:
            self.pygame.display.set_caption(
                f"Ophidian - {biome['name']} (Level {self.level})"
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
            self.gameClock.sleep(seconds)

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
            openedAt = self.gameClock.now()
            self.openTextShop()
            self.restorePowerUpTimeSpentAway(openedAt)
        else:
            self.shopRequested = True

    async def visitPygameShop(self):
        """Runs the graphical shop the player asked for, and gives running
        power-ups back the time it took, as openShop() does for the text
        shop."""
        self.shopRequested = False
        openedAt = self.gameClock.now()
        await self.runPygameShop()
        self.restorePowerUpTimeSpentAway(openedAt)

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

    async def endOfTickAsync(self):
        """endOfTick for the async pygame loop: the same wait, awaited, so
        a browser gets control back every frame (even at a delay of 0)."""
        await asyncio.sleep(self.tickDelay())
        self.advanceTick()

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
