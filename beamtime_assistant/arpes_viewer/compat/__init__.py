"""
compat -- what the beamline servers' Python 3.6 does not have, filled in before ARPES viewer's modules
(``arpes_viewer``, converted from the Beamtime Assistant's copy) are imported: ``boot()``.

``dataclasses``   the standard module from Python 3.7 onward; on 3.6 the official backport
                  (``dataclasses36.py``, Apache 2.0, by Eric V. Smith), registered under its own name.
``numpy``         names newer than the servers' numpy 1.15 (``numpy.trapezoid``).
``numpy_compat``  numpy features newer than numpy 1.15, for this port's own code.
"""
import sys

_done = False


def boot():
    global _done
    if _done:
        return
    _done = True
    try:
        import dataclasses                         # noqa: F401  (3.7+)
    except ImportError:                            # Python 3.6
        from compat import dataclasses36
        sys.modules["dataclasses"] = dataclasses36
    import numpy as np
    if not hasattr(np, "trapezoid"):
        np.trapezoid = np.trapz
