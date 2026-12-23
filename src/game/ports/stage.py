# @author Daniel McCoy Stephenson
"""Stage: how does the player see and hear what happened?"""


class Stage:
    """What the rules ask of a user interface. A base class, not a Protocol:
    a user interface extends game.core.Game and overrides these."""

    def say(self, line):
        """One line for the console."""
        raise NotImplementedError

    def notify(self, message):
        """Tell the player, wherever they are looking."""
        raise NotImplementedError

    def boardChanged(self, biome):
        """A new, still empty board: `environment` was replaced."""
        raise NotImplementedError

    def renderCollisionFrame(self):
        raise NotImplementedError

    def holdFrame(self, seconds):
        """Leave what was just shown on screen this long."""
        raise NotImplementedError

    def renderObituaryScreen(self):
        raise NotImplementedError

    def printObituaryToConsole(self):
        raise NotImplementedError

    def quitApplication(self):
        raise NotImplementedError
