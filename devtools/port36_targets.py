"""What ``devtools/port36.py`` converts, from which upstream checkout, and the fixes
the converter cannot make on its own.

Each target: ``upstream`` (repository folder name, next to this one unless
``--src NAME=PATH``), ``src_sub`` (sub-folder of it), ``dest`` (folder of this
repository), ``items`` (folders / files copied and converted), ``skip`` (regular
expressions on the relative path: files replaced here by hand, e.g. the Qt ones),
``fixes`` ({relative path: [(old, new), ...]}, each ``old`` must occur exactly once),
``rewrite`` ([(old, new), ...] replaced in every converted file, e.g. the package of imports),
``extract`` (modules made of parts of an upstream file that also holds a window: see port36.extract).

The windows are not converted: Qt is not on srv12, so ``ui/`` and ``widgets/`` of
each program are written here in tkinter (see the README of each folder).
"""

TARGETS = {
    # ANTARES Python Control: everything without a window.
    "python_version": {
        "upstream": "ANTARES-Python-Control",
        "dest": "python_version",
        "items": ["acquisition", "api", "assets", "config", "data", "extract", "mcp_server", "runtime",
                  "stage_model", "tango_access", "tools",
                  "tests/test_presets_interlock.py", "tests/test_tango_backend.py", "tests/test_catalog.py",
                  # the double-click entry points (Python files; on srv12 / srv11 the .sh beside each runs it)
                  "ANTARES.pyw", "ANTARES_Tango_ReadOnly.pyw", "Data_Acquisition.pyw",
                  "Data_Acquisition_Tango_ReadOnly.pyw", "Data_Viewer.pyw", "main.py", "apps"],
        "skip": [
            r"runtime/single_instance\.py",       # Qt local socket -> python_version/runtime_tk
            r"tango_access/poller\.py",            # Qt timer -> written here for Tk
            r".*/README\.md",                      # each folder's README is rewritten here
            r"apps/Trend\.pyw",                    # no Trend: srv12 / srv11 have their own trend tool
            r".*\.sh",                             # the Linux launchers, written here
        ],
        "fixes": {
            # Upstream bug (ANTARES-Python-Control ecd3d04): WARNING_CATEGORIES is used but never
            # defined, so the first problem found by the read-only test raises NameError.
            "tools/readonly_test.py": [(
                "def test_device(gateway, item, all_attributes=False):\n",
                "# srv12 fix: missing upstream. Problems that do not stop the interface from working.\n"
                "WARNING_CATEGORIES = (\"INVALID_QUALITY\", \"CONFIG_ENCODING\", \"EXTRA_ATTRIBUTE_FAILED\")\n"
                "\n\n"
                "def test_device(gateway, item, all_attributes=False):\n")],
            # srv12 (Linux): TangoRoot is /usr/Local/TangoRoot ($TANGO_ROOT) and its bin/linux scripts
            # (atkpanel, jive, astor) start the Java tools; the Windows command lines stay for Windows.
            "runtime/atk.py": [
                ('DEFAULT_ROOTS = [r"\\\\deviceservers\\tango-root", os.path.join(os.path.dirname(ROOT), "TangoSetting")]',
                 'DEFAULT_ROOTS = [r"\\\\deviceservers\\tango-root", os.path.join(os.path.dirname(ROOT), "TangoSetting")]\n'
                 'if sys.platform != "win32":                   # srv12: $TANGO_ROOT, /usr/Local/TangoRoot\n'
                 '    DEFAULT_ROOTS = [r for r in (os.environ.get("TANGO_ROOT"), "/usr/Local/TangoRoot") if r]\n\n\n'
                 'def linux_script(tango_root, name):\n'
                 '    """srv12: the start script of a Java tool (TangoRoot/bin/linux/<name>), or None."""\n'
                 '    if sys.platform == "win32":\n'
                 '        return None\n'
                 '    script = os.path.join(tango_root, "bin", "linux", name)\n'
                 '    return script if os.access(script, os.X_OK) else shutil.which(name)'),
                ('        if root and glob.glob(os.path.join(root, "share", "java", "*ATKPanel*.jar")):',
                 '        if root and (glob.glob(os.path.join(root, "share", "java", "*ATKPanel*.jar")) or\n'
                 '                     linux_script(root, "atkpanel")):'),
                ('def command_line(device, tango_root, read_only):\n    java = find_java()\n',
                 'def command_line(device, tango_root, read_only):\n'
                 '    script = linux_script(tango_root, "atkpanel")\n'
                 '    if script:                                  # srv12: TangoRoot/bin/linux/atkpanel\n'
                 '        return [script] + (["-ro"] if read_only else []) + [device]\n'
                 '    java = find_java()\n'),
            ],
            "runtime/tango_tools.py": [
                ('def command_line(tool, tango_root, read_only):\n    spec = TOOLS[tool]\n',
                 'def command_line(tool, tango_root, read_only):\n    spec = TOOLS[tool]\n'
                 '    script = atk.linux_script(tango_root, tool)\n'
                 '    if script:                                  # srv12: TangoRoot/bin/linux/jive, astor\n'
                 '        return [script] + ([spec["read_only_option"]] if read_only else [])\n'),
            ],
        },
    },
    # The Beamtime Assistant (ANTARES-beamtime-advisor): its core, the parts of QuickAlignment, ARPES viewer
    # and Python Control it copies that have no window, its configuration and its tests without Qt. Its
    # windows are written here in Tk (beamtime_assistant/src/beamtime_assistant/ui, ...); the ARPES viewer it
    # runs is beamtime_assistant/arpes_viewer, the Python Control panels are python_version.
    "beamtime_assistant": {
        "upstream": "ANTARES-beamtime-advisor",
        "dest": "beamtime_assistant",
        "items": ["src/beamtime_assistant/__init__.py", "src/beamtime_assistant/__main__.py",
                  "src/beamtime_assistant/assistant.py", "src/beamtime_assistant/settings.py",
                  "src/beamtime_assistant/version.py",
                  "src/beamtime_assistant/agent", "src/beamtime_assistant/analysis",
                  "src/beamtime_assistant/control", "src/beamtime_assistant/data", "src/beamtime_assistant/loop",
                  "src/beamtime_assistant/sim", "src/beamtime_assistant/stage",
                  "src/beamtime_assistant/ui/__init__.py", "src/beamtime_assistant/ui/agent_service.py",
                  "src/beamtime_assistant/ui/assistant_prompt.py", "src/beamtime_assistant/ui/results.py",
                  "src/beamtime_assistant/ui/viewer_link.py",
                  "src/beamtime_assistant/_vendor", "configs",
                  "tests/conftest.py", "tests/fake_llm.py", "tests/test_imaging.py", "tests/test_judgments.py",
                  "tests/test_loop.py", "tests/test_navigate.py", "tests/test_panels_energy.py",
                  "tests/test_routine.py", "tests/test_safety.py"],
        "skip": [
            r"src/beamtime_assistant/_vendor/quickalignment/ui/(?!photo_cache\.py|__init__\.py).*",   # Qt windows
            r".*/README\.md",
        ],
        "fixes": {
            # srv12 / srv11: the 3.6 fill-ins (_compat36, written here) before any module of the package.
            "src/beamtime_assistant/__init__.py": [(
                "from .version import VERSION\n",
                "from ._compat36 import boot as _boot\n_boot()\nfrom .version import VERSION  # noqa: E402\n")],
        },
    },
    # ARPES viewer: the copy the Beamtime Assistant runs (its _apps/arpes_viewer, the experimental version), all
    # of it that has no window -- the loaders, every tool, the list's rules -- and its data model (NxsData,
    # MemoryData), taken out of its Qt widgets module. The windows are written here in Tk, after its own
    # (beamtime_assistant/arpes_viewer/tkviewer); srv12 / srv11 have neither PyQt5 nor pyqtgraph.
    "arpes_viewer": {
        "upstream": "ANTARES-beamtime-advisor",
        "src_sub": "src/beamtime_assistant/_apps",
        "dest": "beamtime_assistant/arpes_viewer",
        "items": ["arpes_viewer/__init__.py", "arpes_viewer/version.py", "arpes_viewer/loader",
                  "arpes_viewer/tools", "arpes_viewer/ui/__init__.py", "arpes_viewer/ui/launcher/__init__.py",
                  "arpes_viewer/ui/launcher/list_actions.py"],
        "skip": [r".*/README\.md"],
        "extract": {
            "arpes_viewer/data_model.py": {
                "from": "arpes_viewer/ui/viewers/widgets.py",
                "header": ('"""The data model of ARPES viewer\'s windows (NxsData, MemoryData, KMapData and the array\n'
                           'helpers they use), taken out of arpes_viewer/ui/viewers/widgets.py, which also holds its\n'
                           'Qt widgets, by devtools/port36.py (target arpes_viewer): do not edit."""\n'
                           "from __future__ import annotations\n\n"
                           "import os\nimport weakref\nimport warnings\n\nimport numpy as np\n\n"
                           "from arpes_viewer.loader.cubecache import widen\n"
                           "from arpes_viewer.loader.scan import to_kspace_cube, NxsScan, CUBE_KINDS\n"
                           "from arpes_viewer.loader.native import save_dataset\n"
                           "from arpes_viewer.loader.beamlines.antares import load_soleil_nxs\n"),
                "segments": [("def _convolve1d(", "class _InteractiveImageBase(")],
            },
            "arpes_viewer/combine_model.py": {
                "from": "arpes_viewer/ui/panels/stackcuts.py",
                "header": ('"""Combining datasets (stacking cuts into a map, joining pieces end to end): the parts of\n'
                           'arpes_viewer/ui/panels/stackcuts.py without a window, taken out by devtools/port36.py\n'
                           '(target arpes_viewer): do not edit. The dialog is tkviewer/combine.py."""\n'
                           "from __future__ import annotations\n\n"
                           "import numpy as np\n\n"
                           "from arpes_viewer.tools.processing import process as P\n"
                           "from arpes_viewer.tools.processing import combine as C\n"
                           "from arpes_viewer.tools.processing import stackcuts\n"
                           "from arpes_viewer.data_model import MemoryData\n"),
                "segments": [("ROLES = (", "class CombineCutsDialog("), ("def combined_dataset(", None)],
            },
        },
    },
}
