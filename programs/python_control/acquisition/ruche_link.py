# -*- coding: utf-8 -*-
"""
The data connection of the Data acquisition program (owner's design, 2026-12-01; tools/ruche_access_test.py proved
each step on srv12): the data are kept ONLY on Ruche, in the project folder of the proposal.

    Ruche   /nfs/ruche-antares/antares-users/<proposal>/<sample subfolder>/<file>.nxs     (rwxrwx---, the proposal
            account and its group only: this program, as com-antares, can neither read nor write there)
            /nfs/ruche-antares/antares-soleil/com-antares/...  (commissioning: com-antares writes there itself)
    srv5    /nfs/srv5/spool1/tangorecorder/<project>/.antares/   (0700, com-antares only)
                writing/        the .nxs of the running scan (h5py needs a real file); moved to Ruche at its end
                file_list.json  the files and folders of the Ruche project folder (the ARPES viewer reads it)
                requests/       "fetch this file" from the ARPES viewer (any server: the spool is shared)
                viewer_cache/   the fetched copies; the ARPES viewer deletes its own when it closes

Project com-antares (commissioning): this program writes antares-soleil/com-antares itself, so the scan's .nxs is
written STRAIGHT into <Ruche project>/<sample> (no staging on srv5) and the ARPES viewer opens the files there (no
fetched copy); only the file list goes to the spool.

Connect (Beamtime Assistant > Data storage): the proposal number and its password. The password goes once into the
terminal of `su <proposal>` (never stored, never on a command line); su starts the HELPER as the proposal account:
the system Python 3 (3.6 on the servers, standard library only), talking to this program over two pipes (fd 8 to
it, fd 9 from it: JSON lines + payloads of exact size). Every access to the Ruche project folder goes through it:
make a sample subfolder, list, save (checksum checked by the helper before the file gets its name), fetch. It can
only reach the project folder. Project com-antares: no password, the same operations done directly.

Until connected, the scans are refused on the real beamline (the launcher greys their cards).

The last project (owner, 2026-12-07): the project, the folder of the new files and their prefix are kept in
~/.antares_last_project.json (beside the state file) until the person disconnects with the Disconnect button (or
chooses "Close and disconnect" when closing the Beamtime Assistant). A program that ends otherwise (closed while kept
connected, a crash) goes back to them at its next start (resume): com-antares at once; a proposal when its password
is typed (it is never stored, and the helper ends with the program that started it), then straight into the same
folder, without the folder window.
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import threading
import time

try:
    import pty
    import select
    import termios
except ImportError:                                     # Windows: no su (the ARPES viewer side still works)
    pty = select = termios = None

USERS_ROOT = "/nfs/ruche-antares/antares-users"
SOLEIL_ROOT = "/nfs/ruche-antares/antares-soleil"
SPOOL_ROOT = "/nfs/srv5/spool1/tangorecorder"
COMMISSIONING = "com-antares"
STATE_FILE = os.environ.get("ANTARES_RUCHE_LINK_FILE") or os.path.join(os.path.expanduser("~"),
                                                                         ".antares_ruche_link.json")
PROJECT = re.compile(r"^(\d{5,10}|com-antares)$")
SAMPLE = re.compile(r"^[A-Za-z0-9_.\-]+(/[A-Za-z0-9_.\-]+){0,3}$")
HELPER_PYTHONS = ("/usr/bin/python3", "/usr/Local/miniforge3/bin/python")
CACHE_HOURS = 24.0
FOLDER_DEPTH = 6                                        # the folders of a project listed for the ARPES viewer

HELPER = r"""
import hashlib, json, os, shutil, sys, time
root = os.path.realpath(sys.argv[1])
inp = os.fdopen(8, "rb")
out = os.fdopen(9, "wb")


def send(obj):
    out.write((json.dumps(obj) + "\n").encode())
    out.flush()


def inside(path):
    full = os.path.realpath(path if os.path.isabs(path) else os.path.join(root, path))
    if full != root and not full.startswith(root + os.sep):
        raise ValueError("outside the project folder: %s" % path)
    return full


os.umask(0o007)
send({"ready": True, "uid": os.getuid(), "python": sys.version.split()[0], "root": root})
while True:
    line = inp.readline()
    if not line:
        break
    req = json.loads(line.decode())
    op = req.get("op")
    left = int(req.get("size", 0)) if op == "put" else 0
    try:
        if op == "quit":
            send({"ok": True})
            break
        path = inside(req.get("path", "."))
        if op == "mkdir":
            os.makedirs(path, exist_ok=True)
            send({"ok": True})
        elif op == "put":
            if os.path.exists(path):
                raise ValueError("already there: %s" % req.get("path"))
            parent = os.path.dirname(path)
            if not os.path.isdir(parent):
                os.makedirs(parent)
            digest, part, start = hashlib.sha256(), path + ".part", time.time()
            with open(part, "wb") as fh:
                while left:
                    block = inp.read(min(left, 1 << 20))
                    if not block:
                        raise IOError("the pipe closed")
                    left -= len(block)
                    fh.write(block)
                    digest.update(block)
                fh.flush()
                os.fsync(fh.fileno())
            if digest.hexdigest() != req.get("sha256"):
                os.remove(part)
                send({"ok": False, "error": "checksum differs"})
                continue
            os.rename(part, path)
            send({"ok": True, "seconds": time.time() - start})
        elif op == "get":
            size = os.path.getsize(path)
            send({"ok": True, "size": size})
            with open(path, "rb") as fh:
                shutil.copyfileobj(fh, out, 1 << 20)
            out.flush()
        elif op == "list":
            files = []
            for folder, subdirs, names in os.walk(path):
                subdirs[:] = sorted(d for d in subdirs if not d.startswith("."))
                for name in names:
                    if name.startswith(".") or name.endswith(".part"):
                        continue
                    full = os.path.join(folder, name)
                    try:
                        st = os.stat(full)
                    except OSError:                     # gone meanwhile, a broken link, no right
                        continue
                    files.append([os.path.relpath(full, root), st.st_size, st.st_mtime])
                if len(files) > 20000:
                    break
            send({"ok": True, "files": files})
        elif op == "dirs":
            dirs, depth = [], int(req.get("depth", 1))

            def walk(folder, level):
                if level > depth or len(dirs) > 5000:
                    return
                try:
                    entries = sorted(e.name for e in os.scandir(folder) if e.is_dir() and not e.name.startswith("."))
                except OSError:
                    return
                for name in entries:
                    dirs.append(os.path.relpath(os.path.join(folder, name), root))
                    walk(os.path.join(folder, name), level + 1)
            walk(path, 1)
            send({"ok": True, "dirs": dirs})
        elif op == "here":
            dirs, files = [], []
            for entry in sorted(os.scandir(path), key=lambda e: e.name.lower()):
                if entry.name.startswith(".") or entry.name.endswith(".part"):
                    continue
                try:
                    if entry.is_dir():
                        dirs.append(os.path.relpath(entry.path, root))
                        continue
                    st = entry.stat()
                except OSError:
                    continue
                files.append([os.path.relpath(entry.path, root), st.st_size, st.st_mtime])
            send({"ok": True, "dirs": dirs, "files": files})
        elif op == "find":
            ends = tuple(str(e).lower() for e in req.get("ends", []))
            found, most = [], int(req.get("max", 5000))
            for folder, subdirs, names in os.walk(path):
                subdirs[:] = sorted(d for d in subdirs if not d.startswith("."))
                for name in names:
                    if name.startswith(".") or not name.lower().endswith(ends):
                        continue
                    full = os.path.join(folder, name)
                    try:
                        st = os.stat(full)
                    except OSError:
                        continue
                    found.append([os.path.relpath(full, root), st.st_size, st.st_mtime])
                if len(found) >= most:
                    break
            send({"ok": True, "files": found})
        elif op == "remove":
            if path == root:
                raise ValueError("not the project folder itself")
            if os.path.isdir(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
            send({"ok": True})
        else:
            send({"ok": False, "error": "unknown op %s" % op})
    except Exception as exc:
        while left:                                     # keep the pipe in step: drop the rest of the payload
            block = inp.read(min(left, 1 << 20))
            if not block:
                break
            left -= len(block)
        send({"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)})
"""


class LinkError(Exception):
    pass


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def folder_rel(folder):
    """A folder inside the project ("" = the project folder itself); ".." and absolute paths are refused."""
    rel = str(folder or "").strip().strip("/")
    if rel and (any(p in ("", ".", "..") for p in rel.split("/")) or "\\" in rel):
        raise LinkError("not a folder of the project: %r" % folder)
    return rel


def check_rel(rel):
    """A path inside the project folder, as the file list gives it ("" or ".." are refused)."""
    rel = str(rel or "").strip().strip("/")
    parts = rel.split("/")
    if not rel or any(p in ("", ".", "..") for p in parts) or "\\" in rel:
        raise LinkError("not a file of the project folder: %r" % rel)
    return rel


# ---- the two ways to reach the project folder --------------------------------------------------------------
class Helper(object):
    """The helper as the proposal account (see the module text)."""

    def __init__(self, login, password, root, timeout=30.0):
        if termios is None:
            raise LinkError("no su on this computer")
        to_child, self._to = os.pipe()
        self._from, from_child = os.pipe()
        command = "for p in %s; do [ -x \"$p\" ] && exec \"$p\" -c %s %s; done; echo NO_PYTHON" % (
            " ".join(HELPER_PYTHONS), shlex.quote(HELPER), shlex.quote(root))
        self.pid, self.pty = pty.fork()
        if self.pid == 0:                               # the child: su, in the C locale (prompt "Password:")
            try:
                import fcntl                            # both ends above 9 first: one may BE 8 or 9
                high_to = fcntl.fcntl(to_child, fcntl.F_DUPFD, 20)
                high_from = fcntl.fcntl(from_child, fcntl.F_DUPFD, 20)
                os.dup2(high_to, 8, inheritable=True)
                os.dup2(high_from, 9, inheritable=True)
                os.execvpe("su", ["su", login, "-c", command], dict(os.environ, LC_ALL="C", LANG="C"))
            finally:
                os._exit(127)
        os.close(to_child)
        os.close(from_child)
        self.lock = threading.Lock()
        self.write = os.fdopen(self._to, "wb")
        self.read = os.fdopen(self._from, "rb")
        said = self._password(password, timeout)
        line = self.read.readline()
        if not line:
            tail = self.close()
            text = " ".join((said + " " + tail).split())
            if "Authentication failure" in text or "incorrect" in text.lower():
                raise LinkError("the password of %s was refused" % login)
            raise LinkError("the helper did not start as %s (%s)" % (login, text[:200] or "no answer"))
        self.ready = json.loads(line.decode())

    def _password(self, password, timeout):
        output, deadline = b"", time.time() + timeout
        while time.time() < deadline:
            ready, _, _ = select.select([self.pty], [], [], 0.5)
            if self.pty not in ready:
                continue
            try:
                data = os.read(self.pty, 4096)
            except OSError:
                break
            if not data:
                break
            output += data
            if b"assword" in output:
                try:
                    attrs = termios.tcgetattr(self.pty)
                    attrs[3] &= ~termios.ECHO
                    termios.tcsetattr(self.pty, termios.TCSANOW, attrs)
                except termios.error:
                    pass
                os.write(self.pty, (password + "\n").encode())
                return ""
        return output.decode("utf-8", "replace").strip()

    def _ask(self, request):
        self.write.write((json.dumps(request) + "\n").encode())
        self.write.flush()

    def _answer(self):
        line = self.read.readline()
        if not line:
            raise LinkError("the connection to the project folder was lost (helper stopped)")
        return json.loads(line.decode())

    def call(self, request):
        with self.lock:
            self._ask(request)
            answer = self._answer()
        if not answer.get("ok"):
            raise LinkError(answer.get("error") or "refused")
        return answer

    def put(self, local, rel):
        size, digest = os.path.getsize(local), sha256_of(local)
        with self.lock:
            self._ask({"op": "put", "path": rel, "size": size, "sha256": digest})
            with open(local, "rb") as fh:
                shutil.copyfileobj(fh, self.write, 1 << 20)
            self.write.flush()
            answer = self._answer()
        if not answer.get("ok"):
            raise LinkError(answer.get("error") or "refused")
        return digest

    def get(self, rel, local):
        with self.lock:
            self._ask({"op": "get", "path": rel})
            answer = self._answer()
            if not answer.get("ok"):
                raise LinkError(answer.get("error") or "refused")
            left = int(answer["size"])
            with open(local, "wb") as fh:
                while left:
                    block = self.read.read(min(left, 1 << 20))
                    if not block:
                        raise LinkError("the connection was lost during the fetch")
                    left -= len(block)
                    fh.write(block)

    def mkdir(self, rel):
        self.call({"op": "mkdir", "path": rel})

    def listing(self, scope="."):
        return self.call({"op": "list", "path": scope or "."})["files"]

    def folders(self, scope=".", depth=1):
        return self.call({"op": "dirs", "path": scope or ".", "depth": depth})["dirs"]

    def here(self, scope="."):
        """The subfolders and the files of ONE folder (not its subfolders): (dirs, [[rel, size, mtime]])."""
        answer = self.call({"op": "here", "path": scope or "."})
        return answer["dirs"], answer["files"]

    def find(self, ends, scope=".", most=5000):
        return self.call({"op": "find", "path": scope or ".", "ends": list(ends), "max": most})["files"]

    def remove(self, rel):
        self.call({"op": "remove", "path": rel})

    def alive(self):
        try:
            return os.waitpid(self.pid, os.WNOHANG)[0] == 0
        except OSError:
            return False

    def close(self):
        """Stop the helper; its terminal output (never the password)."""
        try:
            with self.lock:
                self._ask({"op": "quit"})
        except Exception:                               # noqa: BLE001 (already gone)
            pass
        for handle in ("write", "read"):
            try:
                getattr(self, handle).close()
            except Exception:                           # noqa: BLE001
                pass
        output, deadline = b"", time.time() + 5
        while time.time() < deadline and self.pid:
            ready, _, _ = select.select([self.pty], [], [], 0.2)
            if self.pty in ready:
                try:
                    data = os.read(self.pty, 4096)
                except OSError:
                    data = b""
                output += data
                if data:
                    continue
            try:
                if os.waitpid(self.pid, os.WNOHANG)[0]:
                    self.pid = 0
            except OSError:
                self.pid = 0
        if self.pid:
            try:
                os.kill(self.pid, 9)
                os.waitpid(self.pid, 0)
            except OSError:
                pass
            self.pid = 0
        try:
            os.close(self.pty)
        except OSError:
            pass
        return output.decode("utf-8", "replace").replace("\r", "").strip()


class Direct(object):
    """The same operations, done by this program itself (project com-antares, and the tests)."""

    def __init__(self, root):
        self.root = os.path.realpath(root)
        self.ready = {"uid": os.getuid(), "root": self.root}

    def _path(self, rel):
        full = os.path.realpath(os.path.join(self.root, rel))
        if full != self.root and not full.startswith(self.root + os.sep):
            raise LinkError("outside the project folder: %s" % rel)
        return full

    def mkdir(self, rel):
        os.makedirs(self._path(rel), exist_ok=True)

    def put(self, local, rel):
        dest = self._path(rel)
        if os.path.exists(dest):
            raise LinkError("already there: %s" % rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        digest = sha256_of(local)
        part = dest + ".part"
        shutil.copyfile(local, part)
        if sha256_of(part) != digest:
            os.remove(part)
            raise LinkError("checksum differs")
        os.replace(part, dest)
        return digest

    def get(self, rel, local):
        shutil.copyfile(self._path(rel), local)

    def listing(self, scope="."):
        files = []
        for folder, subdirs, names in os.walk(self._path(scope or ".")):
            subdirs[:] = sorted(d for d in subdirs if not d.startswith("."))
            for name in names:
                if name.startswith(".") or name.endswith(".part"):
                    continue
                full = os.path.join(folder, name)
                try:
                    st = os.stat(full)
                except OSError:                         # gone meanwhile, a broken link, no right
                    continue
                files.append([os.path.relpath(full, self.root), st.st_size, st.st_mtime])
            if len(files) > 20000:
                break
        return files

    def folders(self, scope=".", depth=1):
        dirs = []

        def walk(folder, level):
            if level > depth or len(dirs) > 5000:
                return
            try:
                entries = sorted(e.name for e in os.scandir(folder) if e.is_dir() and not e.name.startswith("."))
            except OSError:
                return
            for name in entries:
                dirs.append(os.path.relpath(os.path.join(folder, name), self.root))
                walk(os.path.join(folder, name), level + 1)
        walk(self._path(scope or "."), 1)
        return dirs

    def here(self, scope="."):
        dirs, files = [], []
        for entry in sorted(os.scandir(self._path(scope or ".")), key=lambda e: e.name.lower()):
            if entry.name.startswith(".") or entry.name.endswith(".part"):
                continue
            try:
                if entry.is_dir():
                    dirs.append(os.path.relpath(entry.path, self.root))
                    continue
                st = entry.stat()
            except OSError:
                continue
            files.append([os.path.relpath(entry.path, self.root), st.st_size, st.st_mtime])
        return dirs, files

    def find(self, ends, scope=".", most=5000):
        ends, found = tuple(e.lower() for e in ends), []
        for folder, subdirs, names in os.walk(self._path(scope or ".")):
            subdirs[:] = sorted(d for d in subdirs if not d.startswith("."))
            for name in names:
                if name.startswith(".") or not name.lower().endswith(ends):
                    continue
                full = os.path.join(folder, name)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                found.append([os.path.relpath(full, self.root), st.st_size, st.st_mtime])
            if len(found) >= most:
                break
        return found

    def remove(self, rel):
        path = self._path(rel)
        if path == self.root:
            raise LinkError("not the project folder itself")
        shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)

    def alive(self):
        return os.path.isdir(self.root)

    def close(self):
        return ""


# ---- the connection -------------------------------------------------------------------------------------------
class RucheLink(object):
    """The data connection of this process (one at a time). Thread safe."""

    def __init__(self, users_root=USERS_ROOT, soleil_root=SOLEIL_ROOT, spool_root=SPOOL_ROOT,
                 state_file=None, poll_s=1.0, last_file=None):
        self.users_root, self.soleil_root, self.spool_root = users_root, soleil_root, spool_root
        self.state_file = state_file or STATE_FILE
        self.last_file = last_file or os.environ.get("ANTARES_LAST_PROJECT_FILE") or os.path.join(
            os.path.dirname(os.path.abspath(self.state_file)), ".antares_last_project.json")
        self.poll_s = poll_s
        self.project, self.root, self.sample, self.access, self.prefix = "", "", "", None, ""
        self.files, self.dirs, self.listed = [], [], ""
        self.folder_chosen = False      # the folder of the new files chosen (set_sample): only then is it listed
        self.lock = threading.RLock()
        self.listeners = []
        self._stop = threading.Event()
        self._thread = None
        self.say = lambda text: None
        self.activity = None            # (kind, text, since): writing / saving / fetching / listing (status light)
        self.error = None               # (what failed, time): kept until the same work succeeds or is cleared

    # -- state --
    @property
    def connected(self):
        return self.access is not None

    @property
    def direct(self):
        """com-antares: this program reaches the Ruche project folder itself (no staging, no fetched copies)."""
        return isinstance(self.access, Direct)

    def work_dir(self, *parts):
        return os.path.join(self.spool_root, self.project, ".antares", *parts)

    def describe(self):
        if not self.connected:
            return "NOT connected: connect the data first (Beamtime Assistant > Data storage)"
        return "connected to %s%s" % (self.root, (" / sample folder " + self.sample) if self.sample else "")

    def _changed(self):
        for listener in list(self.listeners):
            try:
                listener(self)
            except Exception:                           # noqa: BLE001 (a closed window)
                pass

    def _private_dir(self, path):
        os.makedirs(path, exist_ok=True)
        os.chmod(path, 0o700)
        return path

    # -- connect / disconnect --
    def connect(self, project, password=None, sample=""):
        project = str(project or "").strip()
        if not PROJECT.match(project):
            raise LinkError("project: a proposal number (digits) or %s" % COMMISSIONING)
        commissioning = project == COMMISSIONING
        root = os.path.join(self.soleil_root if commissioning else self.users_root, project)
        if not os.path.isdir(root):
            raise LinkError("the project folder %s is not on Ruche. Set the project once in the Data Storage window "
                            "of COOX (it makes the folder), or ask IT; this program does not make it." % root)
        if not os.path.isdir(self.spool_root) or not os.access(self.spool_root, os.W_OK):
            raise LinkError("the srv5 spool %s cannot be written by this account" % self.spool_root)
        self.disconnect()
        self.clear_left_copies(project)                 # a former connection left by a crash (another project)
        if commissioning:
            if not os.access(root, os.W_OK):
                raise LinkError("%s is not writable by this account" % root)
            access = Direct(root)
        else:
            if not password:
                raise LinkError("the password of the proposal account %s is needed" % project)
            access = Helper(project, password, root)
        password = None
        with self.lock:
            self.project, self.root, self.access, self.sample, self.prefix = project, root, access, "", ""
            self.folder_chosen = False
        try:
            for sub in ("", "writing", "requests", "viewer_cache"):
                self._private_dir(self.work_dir(sub))
            self.clean_cache()
            if sample:
                self.set_sample(sample)
            self.refresh()
        except Exception:                               # half connected is not connected
            self.disconnect()
            raise
        self._write_state()
        self._stop.clear()
        self._thread = threading.Thread(target=self._serve, name="ruche-link", daemon=True)
        self._thread.start()
        self.say("data connection: %s (as uid %s)" % (self.describe(), access.ready.get("uid")))
        self._changed()
        return self.describe()

    def disconnect(self, forget=False):
        """End the connection. forget=True (the person's Disconnect): the last project is forgotten too, so the next
        start does not go back to it; otherwise (the program closes, a failure) it is kept (resume)."""
        if forget:
            self.forget()
        with self.lock:
            access, self.access = self.access, None
            self._stop.set()
        if access is None:
            return
        access.close()
        if not isinstance(access, Direct):             # the copies fetched from the proposal (never com-antares)
            self.clear_copies(self.work_dir("viewer_cache"), self.project)
        try:
            os.remove(self.state_file)
        except OSError:
            pass
        self.say("data connection closed (%s)" % self.project)
        self._changed()

    # -- the last project (resume at the next start) --
    def last(self):
        """{"project", "sample", "prefix", "root", "time"} of the last connection not ended by the person, or {}."""
        try:
            with open(self.last_file, "r", encoding="utf-8") as fh:
                content = json.load(fh)
        except (OSError, ValueError):
            return {}
        if not isinstance(content, dict) or not PROJECT.match(str(content.get("project") or "")):
            return {}
        return content

    def _remember(self):
        content = {"project": self.project, "root": self.root, "sample": self.sample, "prefix": self.prefix,
                   "time": time.strftime("%Y-%m-%d %H:%M:%S")}
        try:
            with open(self.last_file + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(content, fh, indent=1)
            os.chmod(self.last_file + ".tmp", 0o600)
            os.replace(self.last_file + ".tmp", self.last_file)
        except OSError:
            pass

    def forget(self):
        try:
            os.remove(self.last_file)
        except OSError:
            pass

    def resume(self, password=None):
        """Connect again to the last project and its folder of the new files (no folder window). The password of a
        proposal is needed (never stored); com-antares needs none. Returns describe(); LinkError when there is no
        last project or the connection fails (the last project is kept)."""
        last = self.last()
        if not last:
            raise LinkError("no last project to go back to")
        self.connect(last["project"], password)
        if last.get("sample") or last.get("prefix"):
            try:
                self.set_sample(last.get("sample") or "", last.get("prefix") or None)
            except Exception:                           # noqa: BLE001 (the folder is gone: the person chooses)
                self.disconnect()
                raise
        return self.describe()

    def check_alive(self):
        """False (and disconnected) when the helper has stopped (e.g. killed)."""
        with self.lock:
            access = self.access
        if access is not None and not access.alive():
            self.disconnect()
            self.failed("connection", "the connection to %s was lost (the helper stopped): connect again"
                        % self.project)
            return False
        return access is not None

    # -- what is going on, for the status light of Data storage --
    def busy(self, kind, text):
        self.activity = (kind, text, time.time())

    def idle(self, kind=None):
        if kind is None or (self.activity and self.activity[0] == kind):
            self.activity = None

    def failed(self, kind, text):
        self.error = (kind, text, time.strftime("%H:%M:%S"))
        self.say("DATA CONNECTION ERROR (%s): %s" % (kind, text))

    def succeeded(self, kind):
        if self.error and self.error[0] == kind:
            self.error = None

    def clear_error(self):
        self.error = None

    def pending(self):
        """The files of the srv5 staging folder not yet on Ruche (not the one being written now)."""
        folder = self.work_dir("writing") if self.project else ""
        writing = self.activity[1] if self.activity and self.activity[0] == "writing" else ""
        try:
            return sorted(n for n in os.listdir(folder) if n.endswith(".nxs") and not writing.endswith(n))
        except OSError:
            return []

    def _write_state(self):
        state = {"project": self.project, "root": self.root, "sample": self.sample, "prefix": self.prefix,
                 "pid": os.getpid(),
                 "direct": self.direct,
                 "host": os.uname()[1] if hasattr(os, "uname") else "", "file_list": self.work_dir("file_list.json"),
                 "requests": self.work_dir("requests"), "cache": self.work_dir("viewer_cache"),
                 "time": time.strftime("%Y-%m-%d %H:%M:%S")}
        try:
            with open(self.state_file + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(state, fh, indent=1)
            os.chmod(self.state_file + ".tmp", 0o600)
            os.replace(self.state_file + ".tmp", self.state_file)
        except OSError:
            pass

    def _access(self):
        with self.lock:
            if self.access is None:
                raise LinkError("NOT connected: connect the data first (Beamtime Assistant > Data storage)")
            return self.access

    # -- the project folder --
    def set_sample(self, name, prefix=None):
        """The folder of the new files, INSIDE the project folder (a relative path such as 2026/Run5/Sample_A; made
        if new), and the start of their names (default: the last part of that folder, else the project)."""
        name = str(name or "").strip()
        if name.startswith(self.root.rstrip("/") + "/"):        # a full path inside the project: made relative
            name = name[len(self.root.rstrip("/")) + 1:]
        name = name.strip("/")
        if name and (not SAMPLE.match(name) or ".." in name.split("/")):
            raise LinkError("folder: a path INSIDE the project folder (letters, digits, _ . -, / between levels; "
                            "e.g. 2026/Run5/Sample_A)")
        if name:
            self._access().mkdir(name)
        prefix = self.default_prefix(name) if not prefix else str(prefix).strip()
        if not re.match(r"^[A-Za-z0-9_.\-]{1,64}$", prefix):
            raise LinkError("file name prefix: letters, digits, _ . - (e.g. SampleA)")
        with self.lock:
            self.sample, self.prefix, self.folder_chosen = name, prefix, True
        self._write_state()
        self._remember()                                # the folder chosen: the place to go back to (resume)
        self.refresh()
        self._changed()
        return name

    def find_files(self, ends=(".json",), folder="", most=5000):
        """The files of the project (or of `folder`) whose names end with `ends`, read now on Ruche: [rel, size,
        mtime], newest first. Only those files are looked at (the others are not even stat'ed): the sample
        configurations of a whole project in one call (the Beamtime Assistant's Samples & devices)."""
        self.busy("listing", "looking for %s in %s" % (", ".join(ends), os.path.join(self.root, folder).rstrip("/")))
        try:
            found = self._access().find(tuple(ends), folder_rel(folder) or ".", most)
        except Exception as exc:                        # noqa: BLE001
            self.failed("listing", "%s not looked for: %s" % (", ".join(ends), exc))
            raise
        finally:
            self.idle("listing")
        self.succeeded("listing")
        return sorted(found, key=lambda f: f[2], reverse=True)

    def default_prefix(self, sample=None):
        last = (self.sample if sample is None else sample).rstrip("/").split("/")[-1]
        clean = re.sub(r"[^A-Za-z0-9_.\-]", "_", last or self.project or "scan")
        return clean[:64] or "scan"

    def folders(self, rel=""):
        """The folders directly inside `rel` (one level: one directory read, fast on NFS), as paths relative to the
        project folder; the folder window opens a level only when it is expanded."""
        return self._access().folders(rel or ".", 1)

    def browse(self, folder=""):
        """ONE folder of the project (the ARPES viewer's folder window, 2026-12-14): its subfolders and its files, not
        those of the subfolders, so that a large project is fast. {"folder", "dirs", "files": [[rel, size, mtime]]}."""
        rel = folder_rel(folder) if folder else ""
        self.busy("listing", "reading %s" % os.path.join(self.root, rel).rstrip("/"))
        try:
            dirs, files = self._access().here(rel or ".")
        except Exception as exc:                        # noqa: BLE001
            self.failed("listing", "the folder was not read: %s" % exc)
            raise
        finally:
            self.idle("listing")
        self.succeeded("listing")
        return {"folder": rel, "dirs": sorted(dirs), "files": sorted(files, key=lambda f: f[2], reverse=True)}

    def all_folders(self, depth=FOLDER_DEPTH):
        """Every folder of the project down to `depth` levels (at most 5000; folders only: fast), for the path line
        of the ARPES viewer's folder window."""
        return sorted(self._access().folders(".", depth))

    def refresh(self, folder=None):
        """The file list of the folder of the new files (and its subfolders), also written for the ARPES viewer;
        nothing before that folder is chosen (connecting stays fast: a proposal's project can hold years of data).
        `folder` (a path inside the project, "" = the project folder): the files of that folder and its subfolders
        only (the ARPES viewer's Quick add)."""
        where = self.sample if folder is None else folder_rel(folder)
        self.busy("listing", "reading the file list of %s" % os.path.join(self.root, where).rstrip("/"))
        try:
            files = self._refresh(folder)
        except Exception as exc:                        # noqa: BLE001
            self.failed("listing", "the file list was not read: %s" % exc)
            raise
        finally:
            self.idle("listing")
        self.succeeded("listing")
        return files

    def _refresh(self, folder=None):
        access = self._access()
        if folder is not None:                          # one folder (and its subfolders), asked for
            folder = folder_rel(folder)
            files = access.listing(folder or ".")
        elif not self.folder_chosen or (self.direct and not self.sample):
            # nothing listed before the folder of the new files is chosen (connecting stays fast: a proposal's
            # project can hold years of data), nor the whole of com-antares
            files = []
        else:                                           # the chosen folder and its subfolders
            files = access.listing(self.sample or ".")
        dirs = access.folders(".", 1)                   # the first level only
        files.sort(key=lambda f: f[2], reverse=True)
        with self.lock:
            self.files, self.dirs, self.listed = files, sorted(dirs), time.strftime("%Y-%m-%d %H:%M:%S")
        data = {"project": self.project, "root": self.root, "time": self.listed, "folder": folder,
                "dirs": self.dirs, "files": [{"path": p, "size": s, "mtime": m} for p, s, m in files]}
        path = self.work_dir("file_list.json")
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(path + ".tmp", path)
        self._changed()
        return files

    def staging_dir(self):
        """Where the scan writes its .nxs: the srv5 staging folder (moved to Ruche after the scan), or, for
        com-antares, the Ruche sample folder itself."""
        self._access()
        if self.direct:
            folder = os.path.join(self.root, self.sample) if self.sample else self.root
            os.makedirs(folder, exist_ok=True)
            return folder
        return self.work_dir("writing")

    def after_scan(self, path, say):
        """After a scan, in a background thread: its file moved to Ruche (staging), or, written there already
        (com-antares), the file list refreshed. The scan never waits for it."""
        def run():
            if self.direct:
                try:
                    self.refresh()
                    say("on Ruche: %s" % path)
                except Exception as exc:                # noqa: BLE001
                    say("file list not refreshed (%s)" % exc)
                return
            try:                                        # checked here: this account cannot read it once on Ruche
                from .nexus_file import summary
                for line in summary(path):
                    say("checked before the move to Ruche: %s" % line.strip())
            except Exception:                           # noqa: BLE001 (no h5py: the move still happens)
                pass
            try:
                say("saving to Ruche: %s ..." % os.path.basename(path))
                say("SAVED on Ruche: %s (checksum OK; staging copy removed)" % self.save(path))
            except Exception as exc:                    # noqa: BLE001 (kept in the staging folder: next time)
                say("NOT saved on Ruche yet: %s (%s); it stays in %s and is saved at the next scan or connection"
                    % (os.path.basename(path), exc, os.path.dirname(path)))
                return
            for name, result in self.save_pending():
                say("left before: %s %s" % (name, result))
        thread = threading.Thread(target=run, name="after-scan-ruche", daemon=True)
        thread.start()
        return thread

    def save(self, local, delete=True):
        """A closed file of the staging folder to <Ruche project>/<sample>/<name>; checksum checked by the
        receiving side; the staging copy deleted after. Returns the path on Ruche."""
        name = os.path.basename(local)
        rel = "/".join(x for x in (self.sample, name) if x)
        self.busy("saving", "moving %s to Ruche (%.1f MB)" % (name, os.path.getsize(local) / 1e6))
        try:
            self._access().put(local, rel)
        except Exception as exc:                        # noqa: BLE001 (kept in the staging folder)
            self.failed("saving", "%s NOT moved to Ruche: %s (kept on srv5, moved at the next scan or connection)"
                        % (name, exc))
            raise
        finally:
            self.idle("saving")
        self.succeeded("saving")
        if delete:
            os.remove(local)
        try:
            self.refresh()
        except LinkError:
            pass
        return os.path.join(self.root, rel)

    def save_pending(self):
        """The files left in the staging folder (a scan whose copy failed, a crash): saved now. [(name, result)]"""
        out = []
        folder = self.work_dir("writing")
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            path = os.path.join(folder, name)
            if not name.endswith(".nxs") or time.time() - os.path.getmtime(path) < 5:
                continue
            try:
                out.append((name, "saved to %s" % self.save(path)))
            except Exception as exc:                    # noqa: BLE001
                out.append((name, "NOT saved (%s)" % exc))
        return out

    def fetch(self, rel):
        """A file of the project folder copied into the private cache of the srv5 spool; its local path."""
        rel = check_rel(rel)
        self.busy("fetching", "fetching %s for an ARPES viewer" % rel)
        try:
            path = self._fetch(rel)
        except Exception as exc:                        # noqa: BLE001
            self.failed("fetching", "%s not fetched for the ARPES viewer: %s" % (rel, exc))
            raise
        finally:
            self.idle("fetching")
        self.succeeded("fetching")
        return path

    def _fetch(self, rel):
        if self.direct:                                 # com-antares: the file itself, no copy
            path = self.access._path(rel)
            if not os.path.isfile(path):
                raise LinkError("not in the project folder: %s" % rel)
            return path
        dest = os.path.join(self.work_dir("viewer_cache"), rel)
        known = {p: s for p, s, _ in self.files}
        if os.path.isfile(dest) and known.get(rel) == os.path.getsize(dest):
            return dest
        self._private_dir(os.path.dirname(dest))
        part = dest + ".part"
        self._access().get(rel, part)
        os.replace(part, dest)
        return dest

    # -- the copies fetched for the ARPES viewer: deleted when the connection ends (the Beamtime Assistant closes,
    #    another project is connected), and, after a crash, when another project is connected next (owner,
    #    2026-12-02). Only the private copy folder of a PROPOSAL on the srv5 spool is ever emptied: never anything of
    #    com-antares (its files are opened where they are), never anything outside the spool. --
    def _copies_folder(self, cache, project):
        """`cache` when it is the copy folder of a proposal on the spool (<spool>/<proposal>/.antares/viewer_cache),
        else None."""
        project = str(project or "")
        if not cache or project == COMMISSIONING or not re.match(r"^\d{5,10}$", project):
            return None
        want = os.path.realpath(os.path.join(self.spool_root, project, ".antares", "viewer_cache"))
        real = os.path.realpath(cache)
        if real != want or not os.path.isdir(real):
            return None
        soleil = os.path.realpath(self.soleil_root)
        if real == soleil or real.startswith(soleil + os.sep):
            return None
        return real

    def clear_copies(self, cache, project):
        """Every fetched copy of the proposal `project` deleted (the folder itself kept). Returns how many."""
        folder = self._copies_folder(cache, project)
        if folder is None:
            return 0
        removed = 0
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            try:
                if os.path.isdir(path) and not os.path.islink(path):
                    shutil.rmtree(path)
                else:
                    os.remove(path)
                removed += 1
            except OSError:
                pass
        if removed:
            self.say("fetched copies of %s deleted (%d item(s) in %s)" % (project, removed, folder))
        return removed

    def clear_left_copies(self, project):
        """Before connecting `project`: a connection that was not closed (the program stopped without closing: a
        crash, the server switched off) left its state file; if it was another proposal, and its program is surely
        not running any more (the same server, its process gone), its fetched copies are deleted."""
        old = viewer_state(self.state_file)
        if not old or str(old.get("project")) == str(project) or old.get("direct"):
            return 0
        here = os.uname()[1] if hasattr(os, "uname") else ""
        if old.get("host") != here:
            self.say("an earlier connection of %s from %s was not closed: its copies are kept (it may still run "
                     "there)" % (old.get("project"), old.get("host")))
            return 0
        pid = int(old.get("pid") or 0)
        if pid and pid != os.getpid() and _alive(pid):
            return 0
        return self.clear_copies(old.get("cache"), old.get("project"))

    def clean_cache(self, hours=CACHE_HOURS):
        """Fetched copies older than `hours` (an ARPES viewer that crashed) are removed."""
        cache = self.work_dir("viewer_cache")
        for folder, _dirs, names in os.walk(cache):
            for name in names:
                path = os.path.join(folder, name)
                try:
                    if time.time() - os.path.getmtime(path) > hours * 3600:
                        os.remove(path)
                except OSError:
                    pass

    # -- the requests of the ARPES viewers (any server: the spool is shared) --
    def serve_requests(self):
        folder = self.work_dir("requests")
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if not name.endswith(".request.json"):
                continue
            path = os.path.join(folder, name)
            answer_path = path[:-len(".request.json")] + ".answer.json"
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    request = json.load(fh)
                os.remove(path)
                op = request.get("op")
                if op == "refresh":
                    self.refresh(request.get("folder"))
                    answer = {"ok": True}
                elif op == "browse":                    # one folder: its subfolders and files
                    answer = dict(self.browse(request.get("folder") or ""), ok=True)
                elif op == "folders":                   # every folder of the project (the path line)
                    answer = {"ok": True, "dirs": self.all_folders()}
                else:
                    answer = {"ok": True, "path": self.fetch(request.get("file"))}
                    self.say("ARPES viewer: %s fetched from Ruche" % request.get("file"))
            except Exception as exc:                    # noqa: BLE001
                answer = {"ok": False, "error": str(exc)}
            with open(answer_path + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(answer, fh)
            os.replace(answer_path + ".tmp", answer_path)

    def _serve(self):
        try:                                            # files left by a crash or a failed copy: saved now
            for name, result in self.save_pending():
                self.say("left before: %s %s" % (name, result))
        except Exception:                               # noqa: BLE001
            pass
        while not self._stop.wait(self.poll_s):
            if not self.check_alive():
                return
            try:
                self.serve_requests()
            except Exception:                           # noqa: BLE001 (the next turn)
                pass


def _alive(pid):
    """Whether process `pid` of this server runs (another user's process counts as running)."""
    try:
        os.kill(int(pid), 0)
    except PermissionError:
        return True
    except (OSError, ValueError):
        return False
    return True


# ---- the link of this process ------------------------------------------------------------------------------------
_LINK = None


def current():
    """The data connection of this process (made at its first use)."""
    global _LINK
    if _LINK is None:
        _LINK = RucheLink()
    return _LINK


def required(config, backend_name, users_root=None):
    """True when the scans need the connection: on the beamline servers (Ruche mounted here; not the analyser PC,
    not a development computer), not in simulation, config ruche_link."""
    spec = config.get("ruche_link") or {}
    return bool(spec.get("enabled", True) and spec.get("required", True)) \
        and backend_name not in ("simulation", "twin") \
        and not os.environ.get("ANTARES_NEXUS_DIR") and os.path.isdir(users_root or USERS_ROOT)


# ---- the ARPES viewer's side (another process, maybe another server) ----------------------------------------------
def viewer_state(state_file=None):
    """The connection as the Data acquisition program wrote it, or {}."""
    try:
        with open(state_file or STATE_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def ask_fetch(state, rel, timeout=600.0, tick=None, op="fetch", folder=None):
    """Ask the Data acquisition program for a file (its request folder on the srv5 spool); its local path.
    op "refresh": a new file list (`folder`: of that folder of the project only)."""
    return ask(state, op, rel, timeout, tick, folder).get("path", "")


def ask(state, op, rel="", timeout=600.0, tick=None, folder=None):
    """A request to the Data acquisition program (its request folder on the srv5 spool); its whole answer.
    op "fetch" (`rel`: a file, answer "path"), "refresh" (`folder`), "browse" (`folder`: answer "dirs", "files"),
    "folders" (answer "dirs": every folder of the project)."""
    rel = check_rel(rel) if op == "fetch" else ""
    stem = os.path.join(state["requests"], "%s_%d_%d" % (os.uname()[1].split(".")[0], os.getpid(),
                                                          int(time.time() * 1000)))
    with open(stem + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(dict({"op": op, "file": rel}, **({"folder": folder_rel(folder)} if folder is not None else {})),
                  fh)
    os.replace(stem + ".tmp", stem + ".request.json")
    answer_path = stem + ".answer.json"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if os.path.exists(answer_path):
            with open(answer_path, "r", encoding="utf-8") as fh:
                answer = json.load(fh)
            os.remove(answer_path)
            if not answer.get("ok"):
                raise LinkError(answer.get("error") or "refused")
            return answer
        if tick is not None and tick() is False:
            break
        time.sleep(0.2)
    try:
        os.remove(stem + ".request.json")
    except OSError:
        pass
    raise LinkError("no answer from the Data acquisition program (is it open and connected?)")
