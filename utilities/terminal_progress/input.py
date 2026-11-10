"""Interactive terminal input, including its response deadline."""

import asyncio
import math
import select
import sys
import time

HUMAN_INPUT_TIMEOUT_SECONDS = 300
TIMEOUT_RESPONSE = {"human_input_timed_out": True}


async def timed_human_input(prompt, timeout_seconds=HUMAN_INPUT_TIMEOUT_SECONDS,
                            *, stream=None, output=None, clock=time.monotonic):
    """Read without a background input thread that could consume the next reply."""
    stream = sys.stdin if stream is None else stream
    output = sys.stdout if output is None else output
    print(prompt, file=output, flush=True)
    deadline = clock() + timeout_seconds
    seconds = math.ceil(timeout_seconds)
    # Terminal echo owns the response line. Redrawing a countdown with \r
    # moves the cursor over the user's unfinished input and corrupts its display.
    print(f"Time to respond: {seconds // 60}:{seconds % 60:02d}",
          file=output, flush=True)
    print("> ", end="", file=output, flush=True)
    try:
        while True:
            remaining = deadline - clock()
            if remaining <= 0:
                print("\nTime expired — continuing automatically.", file=output, flush=True)
                return dict(TIMEOUT_RESPONSE)
            if select.select([stream], [], [], 0)[0]:
                reply = stream.readline()
                if clock() >= deadline or not reply:
                    return dict(TIMEOUT_RESPONSE)
                if reply.strip():
                    return reply.rstrip("\r\n")
            await asyncio.sleep(min(0.1, max(0, deadline - clock())))
    finally:
        # Discard an unfinished terminal line so it cannot answer a later job.
        if stream.isatty():
            import termios
            termios.tcflush(stream, termios.TCIFLUSH)
