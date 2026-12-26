import time

_offset = time.time() - time.monotonic()


def now() -> float:
    """Wall-clock seconds that never jump when the laptop corrects its time."""
    return time.monotonic() + _offset
