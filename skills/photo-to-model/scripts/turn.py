"""Wait for a file, but never longer than one turn of an agent can wait. MIT licence.

  python3 turn.py FILE      stops when FILE exists, or when the turn must end

Many agents stop a command after 2 minutes, so one wait is 100 seconds at most. The saved context of an agent can
expire 5 minutes after the start of a model call, and the next call then uses more of the user's allowance. The time that the agent uses to think and write counts too, so a long
gap since the last wait gives a short wait. Long commands that follow each other in less than 1 second are one
turn, and they share one wait.
"""
import os
import sys
import tempfile
import time

STATE = os.path.join("/tmp" if os.path.isdir("/tmp") else tempfile.gettempdir(), "p2m_turn")


def seconds(gap):
    """How long a turn can wait. gap: seconds from the end of the last wait to now. After 290 s or more, or on the
    first wait, the length of the last model call is not known. It can be a long build.py, so wait a short time."""
    return 60 if gap > 290 else max(20, min(100, 255 - gap))


def wait(path):
    now = time.time()
    try:
        end, last = map(float, open(STATE).read().split())
    except (OSError, ValueError):
        end, last = 0, 0
    if now - last >= 1:
        end = now + seconds(now - last)
    while time.time() < end and not os.path.exists(path):
        time.sleep(0.5)
    open(STATE, "w").write(f"{end:.2f} {time.time():.2f}")


if __name__ == "__main__":
    wait(sys.argv[1])
