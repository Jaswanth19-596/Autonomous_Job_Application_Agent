"""Measure successful node execution and pass the result to a caller-supplied sink."""

from functools import wraps
from inspect import iscoroutinefunction

from .clock import Stopwatch


def measure_node(function, *, on_complete):
    node_name = function.__name__
    if iscoroutinefunction(function):
        @wraps(function)
        async def async_wrapper(state, *args, **kwargs):
            timer = Stopwatch()
            result = await function(state, *args, **kwargs)
            return on_complete(state, result, node_name, timer.elapsed_seconds)
        return async_wrapper

    @wraps(function)
    def sync_wrapper(state, *args, **kwargs):
        timer = Stopwatch()
        result = function(state, *args, **kwargs)
        return on_complete(state, result, node_name, timer.elapsed_seconds)
    return sync_wrapper
