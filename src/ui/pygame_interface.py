# @author Daniel McCoy Stephenson
"""The game in the 2D pygame window, on the desktop and in the browser."""

import asyncio
import math
import os
import sys

from controls.keybindings import (
    ACTION_QUIT,
    RESTART_SENTINEL,
    SWIPE_THRESHOLD_PIXELS,
    buildPygameActionKeys,
    buildPygameDirectionKeys,
    directionTowards,
)
from progression.obituary import formatObituaryScreen
from ui.interface import Interface
from ui.shop_screen import PygameShopScreen
from ui.text_wrap import wrapLinesToWidth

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

# The window icon, found from this file rather than through the working
# directory, so the game starts the same from the repository root (run.sh),
# from src/, and from the browser build, whose root is src/ itself.
ICON_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "media",
    "icon.PNG",
)

# True when running as a pygbag build in a web browser. There is no window
# to close and no process to quit there - the tab is closed instead - so the
# quit key is not bound in the browser (see initializeKeyBindings).
RUNNING_IN_BROWSER = sys.platform == "emscripten"


class PygameInterface(Interface):
    def __init__(self, game):
        # see holdFrame(): set only while the async pygame loop is running
        self.deferFrameHolds = False
        self.heldFrames = []
        # see openShop(): the graphical shop is opened by the async loop
        self.shopRequested = False
        # where the current touch/mouse press went down (handlePointerGesture)
        self.pointerDownAt = None
        super().__init__(game)

    def openDisplay(self):
        # pygame and graphik are imported here, so text mode never needs them
        import pygame

        self.pygame = pygame
        from preponderous.graphik import Graphik

        pygame.init()
        self.initializeGameDisplay()
        pygame.display.set_icon(pygame.image.load(ICON_PATH))
        self.graphik = Graphik(self.gameDisplay)

    def closeDisplay(self):
        self.pygame.quit()

    def initializeGameDisplay(self):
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

    def boardChanged(self, biome):
        self.initializeLocationWidthAndHeight()
        self.pygame.display.set_caption(
            f"Ophidian - {biome['name']} (Level {self.game.level})"
        )

    def initializeLocationWidthAndHeight(self):
        x, y = self.gameDisplay.get_size()
        self.locationWidth = x / self.game.environment.getGrid().getRows()
        self.locationHeight = y / self.game.environment.getGrid().getColumns()

    # Draws the environment in its entirety.
    def drawEnvironment(self):
        for locationId in self.game.environment.getGrid().getLocations():
            location = self.game.environment.getGrid().getLocation(locationId)
            self.drawLocation(
                location,
                location.getX() * self.locationWidth - 1,
                location.getY() * self.locationHeight - 1,
                self.locationWidth + 2,
                self.locationHeight + 2,
            )

    # Draws a location at a specified position.
    def drawLocation(self, location, xPos, yPos, width, height):
        if self.game.collision == True:
            color = self.config.red
        else:
            color = self.getColorOfLocation(location)
        self.graphik.drawRectangle(xPos, yPos, width, height, color)

    def drawUiMessage(self):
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
        width, _ = self.gameDisplay.get_size()
        currency = self.game.saveManager.data.get("currency", 0)
        self.graphik.drawText(
            f"Score: {self.game.getScoreLabel()} | Currency: {currency}",
            width // 2,
            45,
            14,
            self.config.black,
        )
        lineY = 63
        labels = self.game.getActiveUpgradesSummary()
        if labels:
            self.graphik.drawText(
                " | ".join(labels), width // 2, lineY, 12, self.config.black
            )
            lineY += 18
        for status in self.game.getActivePowerUpStatuses():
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

    def drawPauseNotice(self):
        """Says so, over the middle of the board, while the run is held.

        The graphical counterpart of TextRenderer.renderPauseNotice: a held
        run redraws every frame exactly like a running one, so without this
        the only difference on screen is that nothing moves.
        """
        if not self.game.paused:
            return
        width, height = self.gameDisplay.get_size()
        self.graphik.drawText(
            "PAUSED - press space to resume",
            width // 2,
            height // 2,
            20,
            self.config.black,
        )

    def renderCollisionFrame(self):
        """Presents the one frame a run died on.

        Called while the game's collision flag is still set and before the
        pause that lets the player read it, so the board is drawn as it stood
        at the moment of death rather than the replacement one that
        initialize() puts up straight afterwards. The obituary gets a screen
        of its own after the pause (renderObituaryScreen).
        """
        self.drawEnvironment()
        self.pygame.display.update()

    def renderObituaryScreen(self):
        """Briefly overlays the obituary + chronicle screen on the pygame display.

        No-op when there's nothing recorded yet. The text UI has no such
        screen (see Interface.renderObituaryScreen).

        The narrative line is more than twice as wide as the window when it
        is rendered as one string, and graphik centres it, so both ends -
        the ophidian's name and its cause of death - used to be clipped away
        (see issue #139). It is therefore wrapped to the window here, using
        the font drawText will render it with. The wrapping lives here
        rather than in formatObituaryScreen because the text UI shares that
        formatting and has no pixel width to wrap against - its terminal
        wraps for it.
        """
        if self.game.lastObituary is None:
            return
        lines = formatObituaryScreen(
            self.game.lastObituary, self.game.saveManager.data["lifetimeStats"]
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

        Outside the async pygame loop (tests, and the obituary shown on the
        way out of the desktop game) this is a plain sleep, as in the text UI.
        In the loop it must not block: a browser only paints a canvas once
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
            super().holdFrame(seconds)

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
        super().quitApplication()

    def openShop(self):
        """Asks for the upgrade shop: a real in-window screen (runPygameShop)
        rather than blocking on stdin behind the graphical window.

        The shop is a loop of its own that has to yield to the event loop
        every frame (it is async so it can run in a browser), and a key press
        is handled synchronously, so this only asks for it: the run loop
        opens it before the next frame (visitPygameShop). The key still
        returns RESTART_SENTINEL, so that frame does not advance the snake
        either way.
        """
        self.shopRequested = True

    async def visitPygameShop(self):
        """Runs the graphical shop the player asked for, and gives running
        power-ups back the time it took, as TextInterface.openShop() does
        for the text shop."""
        self.shopRequested = False
        openedAt = self.game.gameClock.now()
        await self.runPygameShop()
        self.game.restorePowerUpTimeSpentAway(openedAt)

    async def runPygameShop(self):
        """Delegates to PygameShopScreen: its own poll/handle/draw loop,
        scoped to just the shop, so purchasing upgrades stays visible and
        interactive without blocking on stdin behind the graphical window."""
        await PygameShopScreen(
            self.pygame,
            self.graphik,
            lambda: self.gameDisplay,
            self.config,
            self.game.saveManager,
            self.quitApplication,
        ).run()

    def initializeKeyBindings(self):
        """This window's key tables, spelled as pygame's key codes."""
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
            headLocation = self.game.getLocation(self.game.selectedSnakePart)
            if headLocation == -1:
                return
            headX = (headLocation.getX() + 0.5) * self.locationWidth
            headY = (headLocation.getY() + 0.5) * self.locationHeight
            dx = upAt[0] - headX
            dy = upAt[1] - headY
        direction = directionTowards(dx, dy)
        if direction is not None:
            self.game.setDirectionIfAllowed(direction)

    async def endOfTickAsync(self):
        """endOfTick for the async pygame loop: the same wait, awaited, so
        a browser gets control back every frame (even at a delay of 0)."""
        await asyncio.sleep(self.game.tickDelay())
        self.game.advanceTick()

    def run(self):
        asyncio.run(self.runAsync())

    async def runAsync(self):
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
        while self.game.running:
            # mirrors TextInterface.run: nothing about a held run ages, and both
            # loops have to agree on that as much as on anything else
            if not self.game.paused:
                self.game.updatePowerUps()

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

            if not restarted and not self.game.paused:
                self.game.moveSelectedSnakePart()

            # a run that just ended set its collision frame and obituary
            # aside rather than sleeping on them (see holdFrame)
            await self.replayHeldFrames()

            self.gameDisplay.fill(self.config.white)
            self.drawEnvironment()
            x, y = self.gameDisplay.get_size()

            # draw progress bar
            percentage = len(self.game.snakeParts) / len(
                self.game.environment.grid.getLocations()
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
