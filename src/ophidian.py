import sys
import arcade_scores
from config.config import Config
from game.adapters import SystemClock, SystemDice
from game.core import Game
from progression.save import SaveManager
from progression.lore import generateOphidianName
from recording.usd_recording import REQUIREMENTS_HINT, UsdRecording
from reporting.usage import createUsageReporter, firstRunNotice
from ui.pygame_interface import PygameInterface
from ui.text_interface import TextInterface


# @author Daniel McCoy Stephenson
# @since August 6th, 2022
class Ophidian(Game):
    """The game in a window or a terminal: the rules are in game/core.py, the
    displays in ui/. This is where the two are put together."""

    def __init__(self, useTextUI=False, recordPath=None):
        self.config = Config()
        self.config.useTextUI = useTextUI
        # opens the window, or puts the terminal in raw mode
        ui = self.createInterface()
        self.saveManager = SaveManager()
        if self.saveManager.data["ophidianName"] is None:
            self.saveManager.data["ophidianName"] = generateOphidianName()
            self.saveManager.save()
        usageReporter = self.initializeUsageReporting()
        super().__init__(
            self.config,
            self.saveManager,
            usageReporter,
            gameClock=SystemClock(),
            dice=SystemDice(),
            ui=ui,
            # the arcade's leaderboard; None anywhere but the browser build
            arcadeScores=arcade_scores.start(),
        )
        # --record <path>: every tick of the session is recorded to this
        # .usda file (recording/usd_recording.py)
        if recordPath is not None:
            self.recording = UsdRecording(recordPath)

    def createInterface(self):
        """The display this game is played on."""
        if self.config.useTextUI:
            return TextInterface(self)
        return PygameInterface(self)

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

    def run(self):
        self.ui.run()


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
