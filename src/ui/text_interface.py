# @author Daniel McCoy Stephenson
"""The game in a terminal."""

from controls.keybindings import RESTART_SENTINEL
from progression.obituary import formatObituaryScreen
from progression.shop import (
    listUpgrades,
    purchaseUpgrade,
)
from ui.interface import Interface


class TextInterface(Interface):
    def openDisplay(self):
        from textui.textrenderer import TextRenderer

        self.textRenderer = TextRenderer(self.config)
        self.textRenderer.enableRawMode()

    def closeDisplay(self):
        self.textRenderer.disableRawMode()

    def renderCollisionFrame(self):
        """Presents the one frame a run died on.

        Called while the game's collision flag is still set and before the
        pause that lets the player read it, so the board is drawn as it stood
        at the moment of death rather than the replacement one that
        initialize() puts up straight afterwards.

        The text UI previously had no counterpart to the graphical repaint
        here at all, which left it reporting nothing whatsoever when a run
        ended: the collision branch of TextRenderer.renderGrid was
        unreachable under the default restartUponCollision, and the console
        copies of the death message and the obituary are both wiped by the
        clearScreen() at the top of the next renderGrid - the same erasure
        that made notifications invisible in issue #110 (see issue #133).

        The obituary is part of this frame because the terminal has no second
        screen to give it.
        """
        self.textRenderer.renderGrid(
            self.game.environment, self.game.snakeParts, self.game.collision
        )
        self.textRenderer.renderObituary(
            formatObituaryScreen(
                self.game.lastObituary, self.game.saveManager.data["lifetimeStats"]
            )
        )

    def openShop(self):
        """Opens the upgrade shop, as a console menu (that's this UI's native
        UI).

        It blocks the run loop for as long as the player browses, so the time
        that costs is measured here and given back to the power-up timers
        afterwards - see restorePowerUpTimeSpentAway.
        """
        openedAt = self.game.gameClock.now()
        self.openTextShop()
        self.game.restorePowerUpTimeSpentAway(openedAt)

    def openTextShop(self):
        self.textRenderer.disableRawMode()
        try:
            data = self.game.saveManager.data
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
                        self.game.saveManager.save()
        finally:
            self.textRenderer.enableRawMode()

    def run(self):
        """Run the game with text-based UI"""
        while self.game.running:
            # power-ups are neither aged nor expired while the run is held;
            # togglePause() gives back the time the hold cost them
            if not self.game.paused:
                self.game.updatePowerUps()

            # Check for key press (non-blocking)
            restarted = False
            key = self.textRenderer.getKeyPress(timeout=0)
            if key:
                restarted = self.handleKeyDownEvent(key) == RESTART_SENTINEL

            # Move snake based on direction. Skipped on a restart frame so
            # the freshly initialized board is presented before it advances
            # - see PygameInterface.runAsync, which must agree (issue #117) -
            # and while the run is held, which is the whole of what pausing
            # does to gameplay.
            if not restarted and not self.game.paused:
                self.game.moveSelectedSnakePart()

            # Render the game state
            percentage = len(self.game.snakeParts) / len(
                self.game.environment.grid.getLocations()
            )
            self.textRenderer.renderGrid(
                self.game.environment, self.game.snakeParts, self.game.collision
            )
            # uiBanner.current() advances/expires the queue and must be
            # called exactly once per frame, mirroring UiBanner.draw() in
            # the pygame loop
            self.textRenderer.renderMessage(self.uiBanner.current())
            self.textRenderer.renderStats(
                self.game.level,
                len(self.game.snakeParts),
                self.game.score,
                percentage,
                self.game.getActiveScoreMultiplier(),
            )
            self.textRenderer.renderHud(
                self.game.saveManager.data.get("currency", 0),
                self.game.getActiveUpgradesSummary(),
                self.game.getActivePowerUpStatuses(),
            )
            self.textRenderer.renderPauseNotice(self.game.paused)
            self.textRenderer.renderControls()

            self.game.endOfTick()

        self.quitApplication()
