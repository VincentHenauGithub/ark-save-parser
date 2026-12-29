import gc
import threading
from contextlib import contextmanager

_lock = threading.Lock()
_depth = 0
_was_enabled = False


@contextmanager
def gc_paused():
    """Pause the cyclic garbage collector during a bulk parse.

    Parsing allocates millions of long-lived objects, which keeps triggering
    collections that traverse the whole (growing) heap, yet it creates no cyclic
    garbage, so those passes find nothing. Nested and concurrent pauses share one
    pause; the collector's previous state is restored when the last one ends.
    """
    global _depth, _was_enabled
    with _lock:
        if _depth == 0:
            _was_enabled = gc.isenabled()
            gc.disable()
        _depth += 1
    try:
        yield
    finally:
        with _lock:
            _depth -= 1
            if _depth == 0 and _was_enabled:
                gc.enable()
