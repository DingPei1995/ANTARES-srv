"""Turn upstream source (written for Python 3.10+) into Python 3.6 source for srv12.

srv12 runs ``/usr/Local/pyroot/PyTango3Root/bin/python3.6`` (Python 3.6.13, 32 bit,
numpy 1.15, scipy 1.5, matplotlib 3.3, PyTango 9.2, Tk 8.5) and nothing can be
installed there.  The parts of ANTARES Python Control and of the Beamtime Assistant
that have no window are converted by this script, never by hand, so that an
upstream update is brought over by running it again:

    python devtools/port36.py python_version          # convert, then check with Python 3.6
    python devtools/port36.py --all --check py36      # every target, compiled by a real 3.6

What it does to every ``.py`` file (with the positions ``ast`` gives, so comments and
layout stay as they are):

* ``from __future__ import annotations`` is removed (3.7+);
* every annotation becomes a string (``x: list[int] | None`` -> ``x: "list[int] | None"``),
  since 3.6 evaluates annotations and has neither ``list[int]`` nor ``X | None``;
* a type alias built from those (``Point = tuple[float, float]``) becomes a string;
* the positional-only marker ``/`` (3.8+) is dropped from signatures;
* then the target's fixes (``FIXES`` in ``devtools/port36_targets.py``) are applied:
  exact (old, new) replacements that must each match once, so a changed upstream
  line stops the conversion instead of being silently skipped.

What it refuses (the file and line are named): ``:=``, ``match``, a builtin generic or
``|`` between types outside an annotation or alias.  Those go in ``FIXES``.

Runtime differences (``dataclasses``, ``ThreadingHTTPServer``, numpy / scipy /
matplotlib names newer than srv12's) are not rewritten: each program's ``compat36``
package fills them in at start-up (``compat36.boot()``).

Every converted file is compiled with ``--check PYTHON`` (a real Python 3.6) when given.
"""
import argparse
import ast
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BUILTIN_GENERICS = {"list", "dict", "tuple", "set", "frozenset", "type"}


class PortError(Exception):
    pass


# ---------------------------------------------------------------------------
# One file
# ---------------------------------------------------------------------------

def _offsets(source_bytes):
    """Byte offset of the start of every line (1-based line numbers)."""
    starts = [0, 0]
    for i, b in enumerate(source_bytes):
        if b == 10:                     # "\n"
            starts.append(i + 1)
    return starts


def _is_type_expr(node):
    """A builtin generic subscript or an ``A | B`` union of type-looking things."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Subscript) and isinstance(sub.value, ast.Name) \
                and sub.value.id in BUILTIN_GENERICS:
            return True
        if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.BitOr) and _typeish(sub.left) \
                and _typeish(sub.right):
            return True
    return False


def _typeish(node):
    if isinstance(node, ast.Constant):
        return node.value is None
    if isinstance(node, ast.Name):
        return node.id[:1].isupper() or node.id in BUILTIN_GENERICS | {"int", "float", "str", "bool", "bytes",
                                                                         "complex", "object"}
    if isinstance(node, ast.Attribute):
        return node.attr[:1].isupper() or node.attr in ("ndarray",)
    if isinstance(node, ast.Subscript):
        return _typeish(node.value)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _typeish(node.left) and _typeish(node.right)
    return False


def convert_source(source, path="<source>"):
    """-> Python 3.6 source.  Raises PortError naming what it cannot do."""
    tree = ast.parse(source, path)
    data = source.encode("utf-8")
    starts = _offsets(data)

    def span(node):
        return (starts[node.lineno] + node.col_offset, starts[node.end_lineno] + node.end_col_offset)

    edits = []          # (start, end, replacement bytes)
    problems = []
    annotation_nodes = set()

    def quote(node):
        annotation_nodes.update(id(n) for n in ast.walk(node))
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return
        a, b = span(node)
        text = data[a:b].decode("utf-8")
        text = " ".join(line.strip() for line in text.splitlines())   # a multi-line annotation
        edits.append((a, b, repr(text).encode("utf-8")))

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            for arg in args.posonlyargs + args.args + args.kwonlyargs + [args.vararg, args.kwarg]:
                if arg is not None and arg.annotation is not None:
                    quote(arg.annotation)
            if node.returns is not None:
                quote(node.returns)
            if args.posonlyargs:
                _drop_posonly(node, data, starts, edits)
        elif isinstance(node, ast.AnnAssign):
            quote(node.annotation)
        elif isinstance(node, ast.ImportFrom) and node.module == "__future__":
            names = [a.name for a in node.names if a.name != "annotations"]
            if len(names) != len(node.names):
                a, b = span(node)
                edits.append((a, b, ("from __future__ import " + ", ".join(names)).encode()
                              if names else b"pass  # (from __future__ import annotations: Python 3.7+)"))
        elif isinstance(node, ast.NamedExpr):
            problems.append("line %d: ':=' (Python 3.8+)" % node.lineno)
        elif type(node).__name__ == "Match":
            problems.append("line %d: 'match' (Python 3.10+)" % node.lineno)

    # Aliases (module or class level): Name = <type expression>
    for parent in [tree] + [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
        for stmt in parent.body:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and \
                    isinstance(stmt.targets[0], ast.Name) and _is_type_expr(stmt.value) and \
                    _typeish(stmt.value):
                quote(stmt.value)

    for node in ast.walk(tree):
        if id(node) in annotation_nodes:
            continue
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and \
                node.value.id in BUILTIN_GENERICS and isinstance(node.ctx, ast.Load) and \
                _subscript_is_type(node):
            problems.append("line %d: %s[...] used as a type outside an annotation" % (node.lineno, node.value.id))

    if problems:
        raise PortError("%s:\n  %s" % (path, "\n  ".join(problems)))
    for a, b, new in sorted(edits, reverse=True):
        data = data[:a] + new + data[b:]
    return data.decode("utf-8")


def _subscript_is_type(node):
    """``tuple[float, float]`` rather than ``tuple_of_values[0]`` (``tuple`` is a builtin,
    so a Subscript on its bare name is always the generic)."""
    return True


def _drop_posonly(node, data, starts, edits):
    """Remove the ``/`` of a signature (between the last positional-only argument
    and what follows)."""
    last = node.args.posonlyargs[-1]
    end = last.annotation or last
    a = starts[end.end_lineno] + end.end_col_offset
    # a default of the last positional-only argument comes after its annotation
    defaults = node.args.defaults
    n_pos = len(node.args.posonlyargs) + len(node.args.args)
    if defaults and len(defaults) > len(node.args.args):
        d = defaults[len(node.args.posonlyargs) - 1 - (n_pos - len(defaults))]
        a = max(a, starts[d.end_lineno] + d.end_col_offset)
    m = re.compile(rb"\s*,\s*/\s*").match(data, a)
    if not m:
        raise PortError("line %d: cannot find the '/' of the signature" % node.lineno)
    edits.append((m.start(), m.end(), b""))          # what follows the "/" is "," or ")": both stay


# ---------------------------------------------------------------------------
# A target: copy a set of upstream folders and files, convert, fix, check
# ---------------------------------------------------------------------------

def apply_fixes(text, rel, fixes):
    for old, new in fixes.get(rel, ()):
        count = text.count(old)
        if count != 1:
            raise PortError("%s: fix expected once, found %d times:\n%s" % (rel, count, old))
        text = text.replace(old, new)
    return text


def port_tree(src_root, dst_root, items, fixes, skip=(), rewrite=()):
    """Copy ``items`` (paths relative to ``src_root``) to ``dst_root``, converting
    ``.py`` / ``.pyw`` (and replacing each ``old`` of ``rewrite`` everywhere, e.g. a package
    name in imports).  -> list of converted files."""
    converted = []
    problems = []
    used_fixes = set()
    for item in items:
        src = os.path.join(src_root, item)
        if os.path.isdir(src):
            walk = [(dp, fn) for dp, dn, fns in os.walk(src) for fn in fns
                    if "__pycache__" not in dp]
        else:
            walk = [(os.path.dirname(src), os.path.basename(src))]
        for dp, fn in walk:
            path = os.path.join(dp, fn)
            rel = os.path.relpath(path, src_root).replace(os.sep, "/")
            if any(re.fullmatch(s, rel) for s in skip):
                continue
            out = os.path.join(dst_root, rel)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            if fn.endswith((".py", ".pyw")):
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
                try:
                    text = convert_source(text, rel)
                    for old, new in rewrite:
                        text = text.replace(old, new)
                    text = apply_fixes(text, rel, fixes)
                    used_fixes.add(rel)
                except PortError as exc:
                    problems.append(str(exc))
                    continue
                with open(out, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(text)
                converted.append(out)
            else:
                shutil.copy2(path, out)
    unused = sorted(set(fixes) - used_fixes)
    if unused:
        problems.append("fixes for files not converted: %s" % ", ".join(unused))
    if problems:
        raise PortError("\n".join(problems))
    return converted


def extract(src_root, dst_root, extracts, rewrite=()):
    """Modules made of parts of an upstream file that also holds a window (e.g. the data model of a
    Qt module): ``{dest rel: {"from": src rel, "header": text, "segments": [(start, end), ...]}}``.
    Each segment runs from the line starting with ``start`` to the line before the one starting with
    ``end`` (``None``: the end of the file); each marker must be found once.  -> written files."""
    written = []
    for rel, spec in extracts.items():
        with open(os.path.join(src_root, spec["from"]), encoding="utf-8") as fh:
            lines = fh.read().splitlines(True)
        parts = [spec.get("header", "")]

        def find(marker, rel=rel):
            hits = [i for i, line in enumerate(lines) if line.startswith(marker)]
            if len(hits) != 1:
                raise PortError("%s: marker %r found %d times in %s" % (rel, marker, len(hits), spec["from"]))
            return hits[0]
        for start, end in spec["segments"]:
            parts.append("".join(lines[find(start):(find(end) if end else len(lines))]))
        text = convert_source("\n".join(parts), rel)
        for old, new in rewrite:
            text = text.replace(old, new)
        out = os.path.join(dst_root, rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        written.append(out)
    return written


def check_with(python, files):
    """Compile every file with ``python`` (a real 3.6); -> list of failures."""
    script = ("import sys, py_compile\nbad = 0\nfor p in sys.argv[1:]:\n"
              "    try:\n        py_compile.compile(p, doraise=True, cfile=None)\n"
              "    except py_compile.PyCompileError as e:\n        bad += 1; print(e.msg.strip())\n"
              "sys.exit(1 if bad else 0)\n")
    failures = []
    for i in range(0, len(files), 200):
        r = subprocess.run([python, "-c", script] + files[i:i + 200], stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, universal_newlines=True)
        if r.returncode:
            failures.append(r.stdout)
    # the compiled files are not wanted in the repository
    for f in files:
        cache = os.path.join(os.path.dirname(f), "__pycache__")
        if os.path.isdir(cache):
            shutil.rmtree(cache, ignore_errors=True)
    return failures


def git_head(root):
    try:
        return subprocess.check_output(["git", "-C", root, "log", "-1", "--format=%h %ad %s",
                                        "--date=short"], universal_newlines=True).strip()
    except Exception:
        return "?"


def main(argv=None):
    sys.path.insert(0, HERE)
    import port36_targets as targets

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("target", nargs="*", help="one of: %s" % ", ".join(targets.TARGETS))
    ap.add_argument("--all", action="store_true", help="every target")
    ap.add_argument("--check", metavar="PYTHON", help="a Python 3.6 to compile the result with")
    ap.add_argument("--src", action="append", default=[], metavar="NAME=PATH",
                    help="where an upstream checkout is (default: ../<repository name>)")
    args = ap.parse_args(argv)
    names = list(targets.TARGETS) if args.all else args.target
    if not names:
        ap.error("name a target or --all")
    sources = dict(s.split("=", 1) for s in args.src)
    failed = False
    for name in names:
        t = targets.TARGETS[name]
        src = os.path.abspath(sources.get(t["upstream"], os.path.join(REPO, "..", t["upstream"])))
        if t.get("src_sub"):
            src = os.path.join(src, t["src_sub"])
        dst = os.path.join(REPO, t["dest"])
        for item in t["items"]:     # start clean (removed upstream files go too), keeping the files
            old = os.path.join(dst, item)   # written here by hand (those matched by "skip")
            if os.path.isdir(old):
                for dp, dn, fns in os.walk(old):
                    for fn in fns:
                        rel = os.path.relpath(os.path.join(dp, fn), dst).replace(os.sep, "/")
                        if not any(re.fullmatch(s, rel) for s in t.get("skip", ())):
                            os.remove(os.path.join(dp, fn))
            elif os.path.exists(old):
                os.remove(old)
        try:
            files = port_tree(src, dst, t["items"], t.get("fixes", {}), t.get("skip", ()),
                              t.get("rewrite", ()))
            files += extract(src, dst, t.get("extract", {}), t.get("rewrite", ()))
        except PortError as exc:
            print("%s: NOT converted\n%s" % (name, exc))
            failed = True
            continue
        print("%s: %d files from %s (%s)" % (name, len(files), t["upstream"], git_head(src)))
        record(t, name, src)
        if args.check:
            bad = check_with(args.check, files)
            if bad:
                failed = True
                print("  Python 3.6 refuses:\n" + "\n".join(bad))
            else:
                print("  compiled by %s: OK" % args.check)
    return 1 if failed else 0


def record(t, name, src):
    """Keep UPSTREAM.md of the destination up to date."""
    path = os.path.join(REPO, t["dest"], "UPSTREAM.md")
    lines = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            lines = [l for l in fh.read().splitlines() if not l.startswith("| %s |" % name)]
    if not lines:
        lines = ["# Converted from upstream", "",
                 "Generated by `devtools/port36.py` -- do not edit these copies; change upstream (or the "
                 "fixes in `devtools/port36_targets.py`) and convert again.", "",
                 "| target | upstream | commit | folders |", "|---|---|---|---|"]
    lines.append("| %s | %s | %s | %s |" % (name, t["upstream"], git_head(src), ", ".join(t["items"])))
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    sys.exit(main())
