# @author Daniel McCoy Stephenson
"""What every display shares: the banner, the console, the keys and leaving."""

from controls.keybindings import (
    ACTION_CYCLE_COSMETIC,
    ACTION_OPEN_SHOP,
    ACTION_QUIT,
    ACTION_RESTART_RUN,
    ACTION_TOGGLE_FULLSCREEN,
    ACTION_TOGGLE_PAUSE,
    ACTION_TOGGLE_TICK_SPEED_LIMIT,
    RESTART_SENTINEL,
    TEXT_UI_ACTION_KEYS,
    TEXT_UI_DIRECTION_KEYS,
)
from game.ports import Stage
from progression.obituary import formatObituaryScreen
from scoring.scoring import (
    getGridFillPercentage,
)
from ui.banner import UiBanner


class Interface(Stage):
    """How one game is shown and played. Each display extends it.

    It is built before its game has a board, so that the game's first
    initialize() already has somewhere to show what it does."""

    def __init__(self, game):
        self.game = game
        self.config = game.config
        self.uiBanner = UiBanner()
        # set by the display that draws with it (PygameInterface)
        self.pygame = None
        self.openDisplay()
        self.initializeKeyBindings()

    # -- the display itself; one with nothing to open, size or draw keeps these

    def openDisplay(self):
        pass

    def closeDisplay(self):
        pass

    def initializeGameDisplay(self):
        pass

    def initializeLocationWidthAndHeight(self):
        pass

    def boardChanged(self, biome):
        pass

    def drawEnvironment(self):
        pass

    def drawUiMessage(self):
        pass

    def drawHud(self):
        pass

    def drawPauseNotice(self):
        pass

    def renderObituaryScreen(self):
        """No screen of its own: the text UI gets its obituary either from
        renderCollisionFrame (a run that ended in a collision, where the
        epitaph belongs to the death frame) or from printObituaryToConsole
        (a run the player quit or restarted)."""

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

    def openShop(self):
        raise NotImplementedError

    def run(self):
        raise NotImplementedError

    # -- the console and the banner

    def say(self, line):
        print(line)

    def displayStatsInConsole(self):
        length = len(self.game.snakeParts)
        numLocations = len(self.game.environment.grid.getLocations())
        percentage = getGridFillPercentage(length, numLocations)
        print(
            "The ophidian had a length of",
            length,
            "and took up",
            percentage,
            "percent of the world.",
        )
        print("Score:", self.game.score)
        print("-----")

    def printObituaryToConsole(self):
        """Prints the just-recorded obituary and lifetime chronicle to the console.

        Called at most once per run-ending event (from recordCurrentRun), so
        this never doubles up even when restartUponCollision immediately
        starts a new life.
        """
        for line in formatObituaryScreen(
            self.game.lastObituary, self.game.saveManager.data["lifetimeStats"]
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

    def holdFrame(self, seconds):
        """Leaves what was just presented on screen for `seconds`."""
        self.game.gameClock.sleep(seconds)

    # -- leaving

    def quitApplication(self):
        if not self.game.collision:
            self.game.recordCurrentRun("quit")
            self.renderObituaryScreen()
        self.displayStatsInConsole()
        self.finishRecording()
        # gives a report still in flight a moment to finish; nothing waits
        # on one that has not started
        self.game.usageReporter.close()
        self.closeDisplay()
        quit()

    def finishRecording(self):
        """Writes the --record stage, once, on the way out."""
        if self.game.recording is None:
            return
        path = self.game.recording.close()
        print(f"Recorded {self.game.recording.getTicksRecorded()} ticks to {path}")
        self.game.recording = None

    # -- keys

    def initializeKeyBindings(self):
        """Builds this run's key tables, spelled as a terminal reads them (the
        graphical window builds its own, PygameInterface).

        Only the spelling of a key differs between the UIs, so this is the
        one place either of them is consulted; every rule the keys trigger
        lives once, below.
        """
        # copied rather than referenced so a table belongs to the instance
        # either way - the pygame builders hand back a fresh dict, and
        # rebinding a key on one game must not reach into the module-level
        # table every other game reads
        self.directionKeys = dict(TEXT_UI_DIRECTION_KEYS)
        self.actionKeys = dict(TEXT_UI_ACTION_KEYS)

    def handleKeyDownEvent(self, key):
        """Turns one key press into the gameplay rule it stands for.

        Every run loop calls this - the key is a character in text mode and
        a pygame key code in graphical mode, and the tables built by
        initializeKeyBindings() are the only part that knows the
        difference. Keys bound to nothing are ignored.

        Returns RESTART_SENTINEL when the press left a board that must not
        be advanced in the same frame; both loops have to honour that
        identically (issue #117).
        """
        if key in self.directionKeys:
            self.game.setDirectionIfAllowed(self.directionKeys[key])
            return None
        action = self.actionKeys.get(key)
        if action is None:
            return None
        return self.performAction(action)

    def performAction(self, action):
        """Carries out one non-directional action, whichever UI its key was
        pressed in. Returns RESTART_SENTINEL for the actions that leave a
        board the current frame must not advance.
        """
        if action == ACTION_QUIT:
            self.game.running = False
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
            self.game.cycleSelectedCosmetic()
        elif action == ACTION_RESTART_RUN:
            self.game.restartRun()
            return RESTART_SENTINEL
        elif action == ACTION_OPEN_SHOP:
            self.openShop()
            return RESTART_SENTINEL
        elif action == ACTION_TOGGLE_PAUSE:
            self.game.togglePause()
        else:
            # an action a key table can produce but nothing here handles is
            # a binding that would silently do nothing - the same drift
            # this dispatch exists to remove, so it is raised rather than
            # swallowed. No key press can reach here without having been
            # found in a table first, so this is a programming error and
            # never player input.
            raise ValueError("Unhandled action: " + str(action))
        return None
