# @author Daniel McCoy Stephenson
"""Python's shared random module, so random.seed() decides a whole game."""

import random


class SystemDice:
    def random(self):
        return random.random()

    def choice(self, options):
        return random.choice(options)

    def choices(self, options, weights=None, k=1):
        return random.choices(options, weights=weights, k=k)

    def shuffle(self, items):
        random.shuffle(items)

    def randrange(self, start, stop):
        return random.randrange(start, stop)
