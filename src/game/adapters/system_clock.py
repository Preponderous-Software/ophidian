# @author Daniel McCoy Stephenson
"""The machine's clock."""

import time


class SystemClock:
    def now(self):
        return time.time()

    def sleep(self, seconds):
        time.sleep(seconds)
