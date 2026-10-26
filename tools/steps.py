"""
tools/steps.py
==============
Provenance: each operation a dataset went through, recorded in its info
(``proc.step.N``) so that a result saved to a file can still say how it
was made.
"""
from compat.dataclasses import dataclass, field


@dataclass
class Step:
    """One operation, recorded so the dataset can say how it was made."""
    name: 'str'
    parameters: 'dict' = field(default_factory=dict)
    source: 'str' = ""

    def describe(self):
        if not self.parameters:
            return self.name
        bits = ", ".join(f"{k}={_short(v)}" for k, v in sorted(self.parameters.items()))
        return f"{self.name}({bits})"


def _short(value):
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_short(v) for v in value) + "]"
    return str(value)


def history_of(data):
    """Every processing step recorded on a dataset, oldest first.

    Read back off the ``proc.step.N`` keys in its info, so a dataset saved
    to a file and read back still carries its history -- the thing the
    MATLAB tools never kept, and the reason a figure could not be reproduced
    six months later.
    """
    info = getattr(getattr(data, "scan", None), "info", None) or {}
    steps = []
    for key in sorted(k for k in info if k.startswith("proc.step.")):
        try:
            index = int(key.rsplit(".", 1)[1])
        except ValueError:
            continue
        steps.append((index, str(info[key])))
    return [text for _, text in sorted(steps)]


def record_step(source_info, step):
    """Return ``source_info`` plus one more step, ready for MemoryData.

    Numbered rather than appended to one string so the chain survives a
    round trip through the file's flat key/value metadata.
    """
    info = dict(source_info or {})
    existing = [k for k in info if k.startswith("proc.step.")]
    index = len(existing) + 1
    info[f"proc.step.{index}"] = step.describe()
    if step.source:
        info[f"proc.step.{index}.from"] = step.source
    return info
