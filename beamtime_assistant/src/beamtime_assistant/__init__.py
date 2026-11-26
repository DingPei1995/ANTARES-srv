"""ANTARES Beamtime Assistant: a local model runs the alignment / measurement loop of a nano-ARPES beamtime with
simplified copies of ANTARES Python Control, QuickAlignment (ANTARES-stage-alignment) and ARPES viewer."""
from ._compat36 import boot as _boot
_boot()
from .version import VERSION  # noqa: E402

__all__ = ["VERSION"]
