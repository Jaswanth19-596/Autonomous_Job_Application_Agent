"""Elapsed-time measurement independent of output and metrics storage."""

import time


class Stopwatch:
    def __init__(self, clock=None):
        self._clock = time.monotonic if clock is None else clock
        self._started = self._clock()

    @property
    def elapsed_seconds(self):
        return max(0.0, self._clock() - self._started)
