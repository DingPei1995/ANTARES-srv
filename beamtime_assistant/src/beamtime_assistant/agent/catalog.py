"""The agent's reference, API.md beside this module, generated from the program (as ARPES viewer and
QuickAlignment do): the workflow, the tools, the steps of the loop, the settings.

    python -m beamtime_assistant.agent.catalog --write

tests/test_catalog.py fails while API.md is out of date.
"""
pass  # (from __future__ import annotations: Python 3.7+)

import inspect
import json
import os
import sys

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "API.md")

HEADER = """# ANTARES Beamtime Assistant -- the agent's reference

*Generated from the program by `python -m beamtime_assistant.agent.catalog --write`; do not edit by hand. A test
fails when it is out of date.*

## How to use it

- **Local model (llama.cpp)**: `python -m beamtime_assistant` opens the window with the built-in runner; the
  model gets the workflow below as its system prompt and the tools of section 2 (OpenAI tool calls).
- **MCP** (stdio): `python -m beamtime_assistant.agent` (opens the window for approvals and questions too).
- `readOnlyHint` is true for every tool that only reads; an error inside a tool comes back as a tool error with
  its text -- read it.
- Numbers always in the standard format (`1234.5`), never the system locale.
"""


def _cell(text) -> 'str':
    return " ".join(str(text).split()).replace("|", "\\|")


def generate() -> 'str':
    from ..loop.experiment import STATE_TEXT, STATES, Experiment
    from ..settings import DEFAULTS
    from .tools import ACTING
    from .workflow import INSTRUCTIONS
    lines = [HEADER, "## 1. Workflow (the system prompt / MCP instructions)", "", "```", INSTRUCTIONS.strip(), "```",
             "", "## 2. Tools", "", "`*` = required. **acts**: changes the session, the beamline or a file.", "",
             "| Tool | | Arguments | What it does |", "|---|---|---|---|"]
    for t in _tools():
        args = ", ".join(f"`{n}{'*' if n in t.required else ''}`" for n in t.properties) or "-"
        lines.append(f"| `{t.name}` | {'**acts**' if t.name in ACTING else 'reads'} | {args} | {_cell(t.description)} |")
    lines += ["", "## 3. The loop: states and steps (`run_step(action, args)`)", "", "| State | Meaning |", "|---|---|"]
    lines += [f"| `{s}` | {_cell(STATE_TEXT[s])} |" for s in STATES]
    lines += ["", "| Step | Arguments | What it does |", "|---|---|---|"]
    for name, fn in sorted(inspect.getmembers(Experiment, inspect.isfunction)):
        if not name.startswith("do_"):
            continue
        sig = inspect.signature(fn)
        args = ", ".join(f"`{p}`" for p in list(sig.parameters)[1:]) or "-"
        doc = (inspect.getdoc(fn) or "").split("\n\n")[0]
        lines.append(f"| `{name[3:]}` | {args} | {_cell(doc) or '-'} |")
    lines += ["", "## 4. Settings (configs/assistant.json, defaults)", "", "```json",
              json.dumps(DEFAULTS, indent=1), "```", ""]
    return "\n".join(lines)


def _tools():
    """The tool list without an Assistant (names, descriptions, arguments only)."""
    from types import SimpleNamespace
    from .tools import build
    fake = SimpleNamespace(exp=None)
    return build(fake)


def main(argv=None) -> 'int':
    argv = sys.argv[1:] if argv is None else argv
    text = generate()
    if "--write" in argv:
        with open(PATH, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        print(f"written: {PATH}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
