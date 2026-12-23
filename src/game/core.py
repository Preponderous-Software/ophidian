# @author Daniel McCoy Stephenson
"""The rules of the game: moving, eating, colliding, levels, power-ups, scores.

No window, keyboard, file, clock or chance of its own: those are the ports in
game.ports, handed in by whoever builds it.
"""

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
    pointsForFood,
)
from snake.snakePart import SnakePart
from progression.cosmetics import (
    checkForNewUnlocks,
    getNextCosmeticId,
    getSkinColor,
    getSkinName,
)
from progression.shop import currencyEarnedForRun, getActiveUpgradeLabels
from progression.lore import getBiome
from progression.ascension import (
    computeGridSizeForLevel,
    shouldAscend,
    applyAscension,
    computeAscensionBonus,
)
from controls.keybindings import OPPOSITE_DIRECTIONS

# The arcade's board for the best score on one level; the gateway's
# config/play/boards.yaml declares it under this id.
SCORE_BOARD = "highest-score"


class Game:
    """One player's game. What it has to show it says to its `ui`, a
    game.ports.Stage (ui.interface.Interface and those that extend it)."""

    def __init__(
        self,
        config,
        saveManager,
        usageReporter,
        gameClock,
        dice,
        ui,
        arcadeScores=None,
    ):
        """`arcadeScores` is None where there is no leaderboard."""
        self.config = config
        self.saveManager = saveManager
        self.usageReporter = usageReporter
        self.gameClock = gameClock
        self.dice = dice
        self.ui = ui
        self.arcadeScores = arcadeScores
        # a RunRecorder while the session is being recorded (--record)
        self.recording = None
        self.lastObituary = None
        self.running = True
        self.level = 1
        # base tick speed captured once so shop/ascension bonuses can derive
        # an effective tick speed each run without compounding across restarts
        self.baseTickSpeed = self.config.tickSpeed
        # rebuilt from the saved level so the bonus survives a relaunch
        self.ascensionBonus = computeAscensionBonus(
            self.saveManager.data["ascensionLevel"]
        )
        # timers for collected power-ups; must exist before initialize(),
        # which clears them for the starting run
        self.activePowerUps = ActivePowerUps()
        self.changedDirectionThisTick = False
        self.initialize()

    def getActiveUpgradesSummary(self):
        return getActiveUpgradeLabels(
            self.saveManager.data, self.secondWindAvailableThisRun
        )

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
        for powerUpType, _ in self.activePowerUps.statuses(self.gameClock.now()):
            multiplier *= getScoreMultiplier(powerUpType)
        return multiplier

    def getScoreLabel(self):
        """The current score, annotated with any multiplier now running.

        The same string the text UI's stats block shows, so neither UI has to
        restate when a multiplier is worth annotating.
        """
        return formatScoreLabel(self.score, self.getActiveScoreMultiplier())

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
        biome = getBiome(self.level)
        self.ui.boardChanged(biome)
        self.selectedSnakePart = SnakePart(self.resolveSelectedCosmeticColor())
        self.environment.addEntity(self.selectedSnakePart)
        self.snakeParts.append(self.selectedSnakePart)
        # head_start upgrade: begin the run with 2 extra pre-grown segments
        startingSegments = 2 if "head_start" in purchasedUpgrades else 0
        if self.ascensionBonus is not None:
            startingSegments += self.ascensionBonus["startingBonusSegments"]
        self.spawnStartingSegments(startingSegments)
        ophidianName = self.saveManager.data["ophidianName"]
        self.ui.notify(f"{ophidianName} enters {biome['name']}. {biome['flavorText']}")
        if (
            self.level == 1
            and self.saveManager.data["lifetimeStats"].get("highestLevelReached", 1)
            <= 1
        ):
            # until a level has been cleared, every UI says what the run is for
            self.ui.notify(self.goalMessage())
        # after the body, so that no segment is ever laid over the pickup
        self.spawnPickup()

    def goalMessage(self):
        """What a run is for, in one line: how to grow and when a level ends
        (the share the progress bar fills towards)."""
        required = int(round(self.config.levelProgressPercentageRequired * 100))
        return f"Eat food to grow. Fill {required}% of the board to clear the level."

    def reportScore(self):
        """Offers the score just finished to the arcade's leaderboard.

        Called by checkForLevelProgressAndReinitialize, which every score
        ends in - a collision, a restart, a level cleared - before it is
        reset. The client sends it only for a player signed in to the arcade, and keeps
        this browser's best for everyone (see arcade_scores.py).
        """
        if self.arcadeScores is None or self.score <= 0:
            return
        best = self.arcadeScores.personalBest(SCORE_BOARD)
        self.arcadeScores.submit(SCORE_BOARD, self.score)
        if self.score > best:
            self.arcadeScores.keepBest(SCORE_BOARD, self.score)
            if best > 0:
                self.ui.notify(f"New best score: {self.score}!")

    def reachMilestone(self, milestone):
        if self.arcadeScores is not None:
            self.arcadeScores.reached(milestone)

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
                self.reachMilestone("ascended")
                self.ui.notify(
                    f"The ophidian ascends! (Ascension {self.saveManager.data['ascensionLevel']})"
                )
            else:
                self.level += 1
                self.reachMilestone("level-%d" % self.level)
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
                self.ui.notify("New skin unlocked: " + getSkinName(skinId) + "!")
            self.saveManager.save()
        # presentedByRenderer says a renderer is about to show this same
        # obituary as part of a frame. In graphical mode the console copy is
        # a log kept beside the window and is wanted either way; in text mode
        # the console *is* the screen, so the two would be one stream and the
        # obituary would appear twice in any redirected output.
        if not (presentedByRenderer and self.config.useTextUI):
            self.ui.printObituaryToConsole()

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

    def getLocationDirection(self, direction, grid, location):
        if direction == 0:
            return grid.getUp(location)
        elif direction == 1:
            return grid.getLeft(location)
        elif direction == 2:
            return grid.getDown(location)
        elif direction == 3:
            return grid.getRight(location)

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

    def moveSelectedSnakePart(self):
        """The one movement step of a tick, shared by both UI loops.

        Kept in one place (rather than duplicated as a direction if/elif
        chain per loop) so the graphical and text UIs cannot drift apart on
        what a tick does - the recurring problem behind PRs #92, #95 and
        #99.
        """
        self.moveEntity(self.selectedSnakePart, self.selectedSnakePart.getDirection())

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
                    self.ui.notify("The ophidian narrowly survives!")
                    return
                # we have a collision
                self.collision = True
                self.ui.say("The ophidian collides with itself and ceases to be.")
                self.recordCurrentRun("collision", presentedByRenderer=True)
                self.ui.renderCollisionFrame()
                self.ui.holdFrame(self.config.tickSpeed * 20)
                # a no-op in the text UI, whose collision frame carries the
                # obituary; the 2D and 3D windows show a screen of their own
                self.ui.renderObituaryScreen()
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
            self.ui.say(
                f"[EVENT]  {entity.getName()} moved to ( {newLocation.getX()} , {newLocation.getY()} )"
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
            self.ui.say("Error: A previous snake part's location was unexpectantly -1.")
            self.gameClock.sleep(1)
            self.ui.quitApplication()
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
            self.dice.shuffle(candidates)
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
            return self.dice.choice(emptyCandidates)
        if onGridNeighbors:
            # every unoccupied neighbor is taken (or the only one is
            # excluded) - fall back to any on-grid neighbor rather than
            # looping forever or crashing on a full grid. Stacking on the
            # body is preferred to covering a pickup, which moveEntity()
            # would treat as a collision (see issues #109 and #188)
            fallbackCandidates = [
                neighbor for neighbor in onGridNeighbors if neighbor != excludedLocation
            ] or onGridNeighbors
            return self.dice.choice(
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
        if self.dice.random() < self.config.growthFoodSpawnRate:
            pickup = Food(self.config.red, FOOD_TYPE_GROWTH)
        else:
            pickup = PowerUp(rollPowerUpType(self.dice))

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
            self.environment.addEntityToLocation(
                pickup, self.dice.choice(emptyLocations)
            )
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
            powerUpType,
            getPowerUpDurationSeconds(powerUpType),
            now=self.gameClock.now(),
        )
        if newlyActivated:
            self.applyPowerUpEffect(powerUpType)
        self.ui.notify(getPowerUpDefinition(powerUpType)["activationMessage"])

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
        for powerUpType in self.activePowerUps.expire(self.gameClock.now()):
            self.revertPowerUpEffect(powerUpType)
            self.ui.notify(getPowerUpDefinition(powerUpType)["expiryMessage"])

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
        for powerUpType, secondsRemaining in self.activePowerUps.statuses(
            self.gameClock.now()
        ):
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
            self.dice.randrange(50, 200),
            self.dice.randrange(50, 200),
            self.dice.randrange(50, 200),
        )

    def cycleSelectedCosmetic(self):
        currentCosmetic = self.saveManager.data.get("selectedCosmetic", "default")
        nextCosmetic = getNextCosmeticId(self.saveManager.data, currentCosmetic)
        self.saveManager.data["selectedCosmetic"] = nextCosmetic
        self.saveManager.save()
        # apply immediately to the live snake part, not just on next restart
        self.selectedSnakePart.setColor(self.resolveSelectedCosmeticColor())
        self.ui.notify("Skin selected: " + getSkinName(nextCosmetic))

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
            self.pausedAt = self.gameClock.now()
        else:
            if self.pausedAt is not None:
                self.activePowerUps.shiftDeadlines(self.gameClock.now() - self.pausedAt)
            self.pausedAt = None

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
        self.activePowerUps.shiftDeadlines(self.gameClock.now() - leftAt)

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
            self.gameClock.sleep(delay)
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
