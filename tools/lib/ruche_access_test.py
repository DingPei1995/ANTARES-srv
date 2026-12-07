"""Server test: can srv11 / srv12 write the data DIRECTLY to Ruche (/nfs/ruche-antares), and could a user's login
open his project folder? tests/scan_tests/Test_Ruche_access.sh -> tools/lib/ruche_access_test.sh

What decides the access to a folder under /nfs: the NFS mount. With "sec=sys" the file server trusts the Unix
account of the program (here com-antares, uid/gid): a password typed by a user cannot give this program more rights
(it can only prove who the user is). With "sec=krb5*" the server asks for a Kerberos ticket of the user: then a
login + password (kinit) can open the user's own folders. This test reads which case it is, and what this account
can already do.

    0. this account: uid, groups (names)
    1. the NFS mounts of Ruche (and srv5): server, version, sec= (sys or krb5), rw / ro; the ports of the file
       server (2049 NFS, 22 ssh/sftp, 445 smb: connect only)
    2. the roots /nfs/ruche-antares, antares-users, antares-soleil: owner, group, mode, readable / writable here
    3. the project folders of antares-users (newest 40): owner, group, mode, ACL, can this account enter / write,
       is this account in the folder's group
    4. the data storage (Tango, read only): the project of the RecordingManager (projectCode, storageProjectPath,
       dataSubDirectory), the ProjectManager's attributes, and the NAMES of the commands of both (nothing is run)
    5. WRITE PROBE (the only change made): in the current Ruche project folder and in antares-soleil/com-antares
       (the folder FileTransfer copies to today): a folder and a 4 MB file are made, read back (checksum), timed,
       and removed at once
    6. the identity services on this computer: nsswitch, sssd, Kerberos (kinit / klist / realm), the owners of the
       project folders known by name (LDAP)?, sudo -n -l (what this account may run as another user; nothing run)
    7. OPTIONAL, only if a login was typed (ANTARES_TEST_LOGIN, e.g. a proposal account 20260700; the password is
       asked once in a window, never written, passed only through a pty or a private 0600 file removed at once):
       that user's groups and project folder (antares-users/<login>), then three ways a password could open it:
       a. LDAP (the server the ProjectManager uses): is the password accepted (bind with StartTLS only: never in
          clear over the network)
       b. su: a process AS THAT USER (his uid and groups) - can it write in his project folder (probe folder + 4 MB
          file, removed)
       c. SMB on the Ruche file server (port 445): the shares this login sees, and a probe folder made / removed in
          his project folder
       (Kerberos only if kinit is installed.)
       d. can that user run OUR programs (for "Ruche only, the viewer as the user"): his HOME, this Python
          environment (h5py, numpy, PyQt5, tango), the repository readable, a window on this screen (xhost
          +si:localuser:<login> for the test only, removed after), a pipe from this program to his process
       e. the ARPES viewer as that user, without changing anything of com-antares: the screen through this
          session's X cookie handed over the pipe (never printed; a private temporary HOME, removed after), a
          small window; the Python environments that user can reach (numpy, scipy, matplotlib, h5py, PIL, PyQt5,
          pyqtgraph: what the ARPES viewer needs); and, read only, what opening com-antares' home would expose
          (its files readable by others) and where else a shared copy could go
       f. the transfer helper of the planned design ("data only on Ruche, a file list and fetched copies on
          srv5"): a helper started with su as that user (the system Python 3, standard library only) that stays
          running and talks to this program over two pipes; a probe file (ANTARES_TRANSFER_MB, default 100 MB) is
          SAVED into his project folder (in a sample subfolder), LISTED, FETCHED back into a private folder on the
          srv5 spool (0700), checksums compared, speeds measured; everything removed after
    8. what this means for "connect to the project folder with the user's credentials" (conclusions)
Personal data of the ProjectManager (main proposer: name, address, mail, telephone: attributes mu*) is NOT printed:
the reports go to GitHub.
ANTARES_TEST_SIMULATE=1: nothing is read (tests of this repository).
"""
import grp
import json
import hashlib
import os
import pty
import pwd
import re
import select
import shlex
import shutil
import socket
import stat
import termios
import subprocess
import sys
import tempfile
import time

SIMULATE = os.environ.get("ANTARES_TEST_SIMULATE") == "1"
RUCHE = "/nfs/ruche-antares"
USERS = RUCHE + "/antares-users"
SOLEIL = RUCHE + "/antares-soleil"
COMMISSIONING = SOLEIL + "/com-antares"                 # where FileTransfer copied a file on 2026-12-01
RECORDING_MANAGER = "storage/management/recordingmanager.1"
PROJECT_MANAGER = "storage/management/projectmanager.1"
PROBE_MB = 4
SPOOL = "/nfs/srv5/spool1/tangorecorder"
RUCHE_SERVER = "ruche-antares"
PERSONAL = ("mu",)                                      # ProjectManager: main user's name, address, mail, phone
DETAILED_COMMANDS = ("SetProject", "UpdateProjectsList", "IncProjectCounter")


def section(title):
    print("\n=== %s" % title, flush=True)


def why(exc, width=160):
    errors = getattr(exc, "args", None) or ()
    first = errors[0] if errors else None
    if hasattr(first, "reason") and hasattr(first, "desc"):
        return ("%s: %s" % (first.reason, " ".join(str(first.desc).split())))[:width]
    lines = str(exc).strip().splitlines()
    return (lines[0] if lines else type(exc).__name__)[:width]


def run(args, stdin=None, timeout=15, env=None):
    """(exit code, output) of a command; (None, why) when it is missing or hangs."""
    try:
        out = subprocess.run(args, input=stdin, capture_output=True, text=True, timeout=timeout, env=env)
        return out.returncode, (out.stdout + out.stderr).strip()
    except FileNotFoundError:
        return None, "not installed"
    except subprocess.TimeoutExpired:
        return None, "no answer in %d s" % timeout


def user_name(uid):
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return "uid %d (unknown here)" % uid


def group_name(gid):
    try:
        return grp.getgrgid(gid).gr_name
    except KeyError:
        return "gid %d (unknown here)" % gid


def mounts(text=None):
    """[{"source", "target", "type", "options": {...}}] of the NFS mounts of Ruche and srv5 (/proc/mounts)."""
    if text is None:
        try:
            with open("/proc/mounts") as handle:
                text = handle.read()
        except OSError:
            return []
    out = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 4 or not fields[2].startswith("nfs"):
            continue
        if "ruche" not in line and "srv5" not in line:
            continue
        options = {}
        for item in fields[3].split(","):
            key, _, value = item.partition("=")
            options[key] = value or True
        out.append({"source": fields[0], "target": fields[1], "type": fields[2], "options": options})
    return out


def security(mount):
    """"sys" (the server trusts the Unix account) or "krb5", "krb5i", "krb5p" (a Kerberos ticket of the user)."""
    return str(mount["options"].get("sec") or "sys")


def describe(path):
    """owner, group, mode, ACL and what this account can do in `path`."""
    try:
        st = os.stat(path)
    except OSError as exc:
        return "%s: %s" % (path, exc.strerror or exc)
    mine = st.st_gid in os.getgroups() or st.st_gid == os.getgid()
    can = "".join(c if os.access(path, m) else "-" for c, m in (("r", os.R_OK), ("w", os.W_OK), ("x", os.X_OK)))
    acl = ""
    try:
        names = os.listxattr(path)
        if any("acl" in n for n in names):
            acl = "  ACL " + ",".join(n for n in names if "acl" in n)
    except OSError:
        pass
    return "%-14s %-22s %-22s %s  this account: %s%s%s  %s" % (
        stat.filemode(st.st_mode), user_name(st.st_uid), group_name(st.st_gid), time.strftime(
            "%Y-%m-%d", time.localtime(st.st_mtime)), can, " (in its group)" if mine else "", acl,
        os.path.basename(path.rstrip("/")) or path)


def probe(folder, megabytes=PROBE_MB):
    """Write test in `folder`: a folder and a file of `megabytes` MB are made, read back, timed and removed."""
    if not folder or not os.path.isdir(folder):
        return "not reachable (%s)" % (folder or "unknown")
    tag = "._antares_probe_%s_%d" % (socket.gethostname().split(".")[0], os.getpid())
    directory = os.path.join(folder, tag)
    path = os.path.join(directory, "probe.bin")
    data = os.urandom(megabytes * 1048576)
    try:
        os.mkdir(directory)
    except OSError as exc:
        return "NO: cannot make a folder (%s)" % (exc.strerror or exc)
    try:
        start = time.time()
        with open(path, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        wrote = time.time() - start
        start = time.time()
        with open(path, "rb") as fh:
            same = hashlib.sha256(fh.read()).hexdigest() == hashlib.sha256(data).hexdigest()
        read = time.time() - start
        return "YES: folder and %d MB file made, written %.1f MB/s, read back %s (%.1f MB/s), removed" % (
            megabytes, megabytes / max(wrote, 1e-6), "same (checksum)" if same else "DIFFERENT",
            megabytes / max(read, 1e-6))
    except OSError as exc:
        return "NO: folder made but the file not written (%s)" % (exc.strerror or exc)
    finally:
        shutil.rmtree(directory, ignore_errors=True)
        if os.path.exists(directory):
            print("  WARNING: %s could not be removed, please delete it" % directory)


def projects(root=USERS, limit=40):
    try:
        names = [n for n in os.listdir(root) if os.path.isdir(os.path.join(root, n))]
    except OSError as exc:
        return None, exc.strerror or str(exc)
    names.sort(key=lambda n: os.path.getmtime(os.path.join(root, n)), reverse=True)
    return names[:limit], len(names)


def port(host, number):
    try:
        with socket.create_connection((host, number), timeout=3):
            return "open"
    except OSError as exc:
        return "closed (%s)" % (exc.strerror or exc)


def without_members(log):
    """The ProjectManager's log without the logins listed after "Project members:" (one line each): a count."""
    out, members = [], None
    for line in log:
        text = " ".join(str(line).split())
        message = re.sub(r"^\S+\s+\[\w+\]\s*", "", text)
        if members is not None and re.match(r"^[A-Za-z0-9._-]+$", message):
            members += 1
            continue
        if members is not None:
            out.append("      (%d member login(s) not printed)" % members)
            members = None
        out.append(text)
        if message.startswith("Project members"):
            members = 0
    if members is not None:
        out.append("      (%d member login(s) not printed)" % members)
    return out


def tango_part():
    """The project of the data storage, read only. Returns the Ruche project folder (storageProjectPath) or ""."""
    try:
        import tango
    except ImportError as exc:
        print("  PyTango not here (%s)" % exc)
        return ""
    ruche, ldap = "", ""
    for device, attributes in ((RECORDING_MANAGER, ("projectCode", "spoolProjectPath", "storageProjectPath",
                                                     "dataSubDirectory", "rootFileName")), (PROJECT_MANAGER, None)):
        try:
            proxy = tango.DeviceProxy(device)
            proxy.set_timeout_millis(5000)
            print("  %s  state %s" % (device, proxy.state()))
            for name in attributes or sorted(proxy.get_attribute_list(), key=str.lower):
                if name.lower().startswith(PERSONAL):
                    print("    attr %-26s (personal data: not printed)" % name)
                    continue
                try:
                    value = proxy.read_attribute(name).value
                    value = value.tolist() if hasattr(value, "tolist") else value
                    if name == "storageProjectPath":
                        ruche = str(value).strip()
                    found = re.search(r"ldaps?://[A-Za-z0-9.\-]+(:\d+)?", str(value))
                    if found and not ldap:
                        ldap = found.group(0)
                    if name.lower() == "log" and isinstance(value, (list, tuple)):
                        lines = without_members(value)
                        print("    attr log (last 10 of %d, project members' logins not printed):" % len(lines))
                        for line in lines[-10:]:
                            print("      " + " ".join(str(line).split())[:200])
                        continue
                    print("    attr %-26s %s" % (name, " ".join(str(value).split())[:300]))
                except Exception as exc:                # noqa: BLE001
                    print("    attr %-26s NOT READ (%s)" % (name, why(exc, 100)))
            commands = proxy.command_list_query()
            print("    commands (names only, none is run): %s" % ", ".join(c.cmd_name for c in commands))
            for c in commands:
                if c.cmd_name in DETAILED_COMMANDS:
                    print("      %s: argument %s (%s) -> %s (%s)" % (c.cmd_name, c.in_type, " ".join(
                        str(c.in_type_desc).split())[:120], c.out_type, " ".join(str(c.out_type_desc).split())[:80]))
        except Exception as exc:                        # noqa: BLE001
            print("  %s NOT READ (%s)" % (device, why(exc)))
    return (ruche if ruche.startswith("/") else ""), ldap


def identity_part():
    try:
        with open("/etc/nsswitch.conf") as handle:
            for line in handle:
                if line.split(":")[0].strip() in ("passwd", "group"):
                    print("  nsswitch %s" % " ".join(line.split()))
    except OSError:
        print("  /etc/nsswitch.conf not read")
    print("  sssd: %s" % ("present (/var/lib/sss)" if os.path.isdir("/var/lib/sss") else "not seen"))
    realm = ""
    try:
        with open("/etc/krb5.conf") as handle:
            for line in handle:
                if line.strip().startswith("default_realm"):
                    realm = line.split("=", 1)[1].strip()
        print("  Kerberos: /etc/krb5.conf, default_realm %s" % (realm or "(none)"))
    except OSError:
        print("  Kerberos: no /etc/krb5.conf")
    for command in (["kinit", "--version"], ["klist"]):
        code, text = run(command)
        if code is None:
            print("  %-6s %s" % (command[0], text))
        else:
            print("  %-6s %s" % (command[0], " | ".join(text.splitlines()[:4]) or "(no output)"))
    for name in ("rpc.gssd", "gssproxy"):
        code, text = run(["pgrep", "-l", name.split(".")[-1]])
        print("  %-9s %s" % (name, "running" if code == 0 else "not running"))
    code, text = run(["sudo", "-n", "-l"], timeout=10)
    print("  sudo -n -l (what this account may run as others; nothing run): %s" % (
        " | ".join(text.splitlines()[:8]) if text else code))
    return realm


def secret_file(lines):
    """A private file (mode 0600) with `lines`; the caller removes it."""
    handle = tempfile.NamedTemporaryFile("w", prefix="antares_secret_", delete=False)
    os.chmod(handle.name, 0o600)
    handle.write("\n".join(lines) + "\n")
    handle.close()
    return handle.name


def su_run(login, password, command, timeout=60, pass_fd=None):
    """(exit code, output) of `command` run AS `login` through su (password typed into a pty, never on a command
    line). (None, why) when su cannot run."""
    try:
        pid, fd = pty.fork()
    except OSError as exc:
        return None, "no pty (%s)" % exc
    if pid == 0:                                        # the child: su in the C locale (prompt "Password:")
        try:
            if pass_fd is not None:                     # the pipe to the user's process, as fd 9 (sh: 0-9 only)
                os.dup2(pass_fd, 9, inheritable=True)
            os.execvpe("su", ["su", login, "-c", command], dict(os.environ, LC_ALL="C", LANG="C"))
        finally:
            os._exit(127)
    output, sent, deadline = b"", False, time.time() + timeout
    while time.time() < deadline:
        ready, _, _ = select.select([fd], [], [], 0.5)
        if fd not in ready:
            continue
        try:
            data = os.read(fd, 4096)
        except OSError:
            break
        if not data:
            break
        output += data
        if not sent and b"assword" in output:
            try:                                        # no echo of the password, whatever su does
                attrs = termios.tcgetattr(fd)
                attrs[3] &= ~termios.ECHO
                termios.tcsetattr(fd, termios.TCSANOW, attrs)
            except termios.error:
                pass
            os.write(fd, (password + "\n").encode())
            sent, output = True, b""                    # nothing of the prompt or of the password kept
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass
    _, status = os.waitpid(pid, 0)
    code = os.WEXITSTATUS(status) if os.WIFEXITED(status) else None
    text = output.decode("utf-8", "replace").replace("\r", "")
    return code, (text.replace(password, "(password removed)") if password else text).strip()


def probe_command(folder, megabytes=PROBE_MB):
    """Shell commands of the write probe run as the user (a folder + file made, checked, removed)."""
    q = shlex.quote(folder)
    return ("id; d=%s/._antares_probe_$$; if mkdir \"$d\" 2>/dev/null; then "
            "head -c %d /dev/urandom > \"$d/p\" && sync && echo \"PROBE_WRITE_OK $(du -k \"$d/p\" | cut -f1) kB\" "
            "|| echo PROBE_WRITE_FILE_NO; rm -rf \"$d\"; if [ -e \"$d\" ]; then echo PROBE_NOT_REMOVED; fi; "
            "else echo PROBE_WRITE_NO; fi" % (q, megabytes * 1048576))


def ldap_part(login, password, url):
    print("  a. LDAP (%s)" % (url or "server unknown"))
    if not url:
        print("     skipped: the ProjectManager's log did not name its LDAP server")
        return "unknown server"
    host = re.sub(r"^ldaps?://", "", url).split(":")[0]
    print("     ports: 389 %s, 636 (ldaps) %s" % (port(host, 389), port(host, 636)))
    for tool in ("ldapsearch", "ldapwhoami"):
        print("     %-10s %s" % (tool, shutil.which(tool) or "not installed"))
    try:
        import ldap3                                    # noqa: F401
        print("     python ldap3: yes")
    except ImportError:
        print("     python ldap3: not installed")
    code, text = run(["ldapsearch", "-x", "-LLL", "-H", url, "(uid=%s)" % login, "dn", "uidNumber", "gidNumber"])
    dn = ""
    if code is None:
        print("     anonymous lookup: %s" % text)
    else:
        match = re.search(r"^dn:\s*(.+)$", text, re.M)
        dn = match.group(1).strip() if match else ""
        print("     anonymous lookup of uid=%s: %s" % (login, " | ".join(text.splitlines()[:4]) or "nothing"))
    if not dn or not password:
        return "not tried (no ldapsearch / no entry / no password)"
    secret = secret_file([password])
    try:
        with open(secret, "w") as fh:                   # ldapwhoami -y: the password without a newline
            fh.write(password)
        code, text = run(["ldapwhoami", "-x", "-ZZ", "-H", url, "-D", dn, "-y", secret], timeout=20)
    finally:
        os.remove(secret)
    if code == 0:
        print("     bind with StartTLS: ACCEPTED (%s)" % text[:120])
        return "password ACCEPTED by LDAP"
    print("     bind with StartTLS: %s (%s)" % ("NOT DONE" if code is None else "REFUSED or no StartTLS",
                                                " ".join(text.split())[:200]))
    print("     (a plain bind is not tried: the password would cross the network in clear)")
    return "not confirmed (%s)" % " ".join(text.split())[:80]


def su_part(login, password, folder):
    print("  b. su %s (a process as that user)" % login)
    if not folder or not os.path.isdir(folder):
        print("     skipped: no project folder %s" % (folder or ""))
        return "skipped"
    code, text = su_run(login, password, probe_command(folder))
    for line in text.splitlines()[:8]:
        print("     " + line[:300])
    if "PROBE_WRITE_OK" in text:
        result = "YES: a process as %s wrote in %s (probe removed)" % (login, folder)
    elif code is None:
        result = "su did not run (%s)" % text[:120]
    elif "uid=" not in text:
        result = "NO: su refused (wrong password, or this user may not log in here) - exit %s" % code
    else:
        result = "NO: su worked but the write did not"
    print("     -> " + result)
    return result


def smb_part(login, password, folder_name):
    print("  c. SMB on %s (port 445: %s)" % (RUCHE_SERVER, port(RUCHE_SERVER, 445)))
    tool = shutil.which("smbclient")
    print("     smbclient: %s" % (tool or "not installed"))
    try:
        import smbclient                                # noqa: F401  (python smbprotocol)
        print("     python smbprotocol: yes")
    except ImportError:
        print("     python smbprotocol: not installed")
    if not tool:
        return "not tried (no smbclient)"
    auth = secret_file(["username = %s" % login, "password = %s" % password])
    try:
        code, text = run(["smbclient", "-L", "//%s" % RUCHE_SERVER, "-A", auth, "-m", "SMB3"], timeout=30)
        shares = re.findall(r"^\s*(\S+)\s+Disk", text, re.M)
        print("     shares seen by %s: %s" % (login, ", ".join(shares) or " ".join(text.split())[:200]))
        result = "login refused or no share" if not shares else "login ACCEPTED, shares: " + ", ".join(shares)
        for share in shares:
            if "user" not in share.lower() and login not in share:
                continue
            probe_dir = "._antares_probe_smb_%d" % os.getpid()
            where = folder_name if "user" in share.lower() else "."
            command = 'cd "%s"; mkdir %s; ls %s; rmdir %s' % (where, probe_dir, probe_dir, probe_dir)
            code, text = run(["smbclient", "//%s/%s" % (RUCHE_SERVER, share), "-A", auth, "-m", "SMB3", "-c",
                              command], timeout=30)
            ok = code == 0 and "NT_STATUS" not in text
            print("     //%s/%s %s: mkdir / rmdir %s (%s)" % (RUCHE_SERVER, share, where, "OK" if ok else "FAILED",
                                                            " ".join(text.split())[:200]))
            if ok:
                result = "YES: %s can make a folder in //%s/%s/%s over SMB" % (login, RUCHE_SERVER, share, where)
        return result
    finally:
        os.remove(auth)


MODULES_CHECK = """import importlib
for m in ("numpy", "h5py", "PyQt5.QtWidgets", "tango"):
    try:
        importlib.import_module(m)
        print("MODULE_OK", m)
    except Exception as e:
        print("MODULE_NO", m, type(e).__name__)
"""
WINDOW_CHECK = """import sys
from PyQt5.QtWidgets import QApplication, QLabel
a = QApplication(sys.argv)
w = QLabel("ANTARES test")
w.show()
a.processEvents()
print("WINDOW_OK")
"""


def user_env_part(login, password):
    """d. What a process as `login` can use: HOME, this Python and its modules, the repository, the X display (granted
    to that user only for the test), a pipe inherited from this program."""
    print("  d. our programs as %s" % login)
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    python = sys.executable
    display = os.environ.get("DISPLAY", "")
    read_end, write_end = os.pipe()
    q = shlex.quote
    script = "; ".join([
        'echo "HOME=$HOME shell=$SHELL"', 'ls -ld "$HOME" 2>&1', '[ -w "$HOME" ] && echo HOME_WRITABLE || echo HOME_NOT_WRITABLE',
        "namei -m %s 2>/dev/null | tail -n +2 | head -12" % q(python),
        "[ -x %s ] && echo PYTHON_RUNS || echo PYTHON_NOT_REACHABLE" % q(python),
        "%s -c %s 2>&1 | tail -4" % (q(python), q(MODULES_CHECK)),
        "[ -r %s ] && echo REPO_READABLE || echo REPO_NOT_READABLE" % q(os.path.join(repo, "run.sh")),
        "namei -m %s 2>/dev/null | tail -n +2 | head -12" % q(repo),
        "echo PIPE_FROM_USER >&9 && echo PIPE_OK || echo PIPE_NO",
        ("HOME=/tmp QT_QPA_PLATFORM=xcb DISPLAY=%s timeout 20 %s -c %s 2>&1 | tail -2" % (
            q(display), q(python), q(WINDOW_CHECK))) if display else "echo NO_DISPLAY_HERE",
    ])
    granted = False
    if display and shutil.which("xhost"):
        code, text = run(["xhost", "+si:localuser:%s" % login])
        granted = code == 0
        print("     xhost +si:localuser:%s (for this test): %s" % (login, text[:120] or code))
    elif display:
        print("     xhost not installed: the window test may fail for that reason only")
    try:
        code, text = su_run(login, password, script, timeout=90, pass_fd=write_end)
    finally:
        os.close(write_end)
        if granted:
            print("     xhost -si:localuser:%s (removed): %s" % (login, run(["xhost", "-si:localuser:%s" % login])[1][:120]))
    os.set_blocking(read_end, False)
    try:
        piped = os.read(read_end, 100).decode(errors="replace")
    except OSError:
        piped = ""
    os.close(read_end)
    for line in text.splitlines()[:40]:
        print("     " + line[:200])
    print("     pipe: this program received %r" % piped.strip())
    checks = {"HOME writable": "HOME_WRITABLE" in text, "this Python": "PYTHON_RUNS" in text,
              "h5py": "MODULE_OK h5py" in text, "PyQt5": "MODULE_OK PyQt5.QtWidgets" in text,
              "tango": "MODULE_OK tango" in text, "repository": "REPO_READABLE" in text,
              "window": "WINDOW_OK" in text, "pipe": "PIPE_FROM_USER" in piped}
    result = ", ".join("%s %s" % (k, "yes" if v else "NO") for k, v in checks.items())
    print("     -> " + result)
    return result


VIEWER_MODULES = ("numpy", "scipy", "matplotlib", "h5py", "PIL", "PyQt5.QtWidgets", "pyqtgraph")
VIEWER_PYTHONS = ("/usr/bin/python3", "/usr/Local/pyroot/bin/python", "/usr/Local/miniforge3/bin/python",
                  "/usr/Local/miniforge3/envs/*/bin/python", "/opt/*/bin/python3", "/usr/local/bin/python3")
SHARED_PLACES = ("/home/experiences/antares", "/usr/Local", "/opt", "/usr/local", "/nfs/srv5/spool1",
                 "/nfs/ruche-antares/share-temp")


def x_cookie():
    """(cookie bytes of this session's display or b"", words about the display). The cookie is never printed."""
    display = os.environ.get("DISPLAY", "")
    if not display:
        return b"", "no DISPLAY"
    words = ["DISPLAY=%s" % display]
    if display.startswith(":"):
        socket_file = "/tmp/.X11-unix/X%s" % display[1:].split(".")[0]
        try:
            words.append("socket %s %s" % (socket_file, stat.filemode(os.stat(socket_file).st_mode)))
        except OSError as exc:
            words.append("socket %s: %s" % (socket_file, exc.strerror))
    else:
        words.append("a TCP / forwarded display (not a local socket)")
    code, text = run(["xdpyinfo"])
    if code == 0:
        words += [" ".join(l.split()) for l in text.splitlines() if l.startswith(("vendor string",
                                                                                 "vendor release"))][:2]
    if not shutil.which("xauth"):
        return b"", "; ".join(words + ["xauth not installed"])
    try:
        out = subprocess.run(["xauth", "extract", "-", display], capture_output=True, timeout=10)
        cookie = out.stdout if out.returncode == 0 else b""
    except (OSError, subprocess.TimeoutExpired):
        cookie = b""
    words.append("X cookie of this session: %s" % ("%d bytes (not printed)" % len(cookie) if cookie else "NONE"))
    return cookie, "; ".join(words)


def home_exposure(home=None, skip=("miniforge3", "Desktop/ANTARES-srv-main", "ANTARES-srv")):
    """Read only: the files of com-antares' home that others could read if the home were opened (o+x), outside
    the Python env and the repository."""
    home = home or os.path.expanduser("~")
    readable, sensitive = [], []
    for root, dirs, files in os.walk(home):
        rel = os.path.relpath(root, home)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        dirs[:] = [d for d in dirs if depth < 4 and not any(
            os.path.join(rel, d).lstrip("./").startswith(x) for x in skip)]
        for name in files:
            path = os.path.join(root, name)
            try:
                mode = os.lstat(path).st_mode
            except OSError:
                continue
            if stat.S_ISREG(mode) and mode & stat.S_IROTH:
                item = os.path.relpath(path, home)
                readable.append(item)
                if item.startswith((".ssh", ".antares", ".gnupg", ".netrc", ".bash_history", ".pgpass")) or \
                        "keepass" in item.lower() or "keyring" in item.lower():
                    sensitive.append(item)
    return readable, sensitive


def viewer_as_user_part(login, password):
    """e. The ARPES viewer as `login`, changing nothing of com-antares: X through the cookie over a pipe, a private
    temporary HOME, the Python environments that user can reach; read only: what opening the home would expose."""
    print("  e. the ARPES viewer as %s (nothing of com-antares changed)" % login)
    cookie, words = x_cookie()
    print("     display: " + words)
    q = shlex.quote
    display = os.environ.get("DISPLAY", "")
    pythons = " ".join(VIEWER_PYTHONS)
    modules = "import importlib\nfor m in %r:\n    try:\n        importlib.import_module(m); print('  MOD_OK', m)\n" \
              "    except Exception as e:\n        print('  MOD_NO', m, type(e).__name__)\n" % (VIEWER_MODULES,)
    script = "; ".join([
        'umask 077', 'T=$(mktemp -d /tmp/antares_viewer_XXXXXX) || exit 3',
        'cat <&9 > "$T/Xauthority"', 'export HOME="$T" XAUTHORITY="$T/Xauthority" DISPLAY=%s' % q(display),
        'echo "TMP_HOME_OK (private: $(stat -c %A "$T"))"',
        'if [ -s "$T/Xauthority" ]; then echo COOKIE_RECEIVED; else echo COOKIE_EMPTY; fi',
        'if command -v xdpyinfo >/dev/null; then xdpyinfo >/dev/null 2>&1 && echo X_CONNECT_OK || echo X_CONNECT_NO; '
        'else echo "xdpyinfo not installed"; fi',
        'if command -v xmessage >/dev/null; then timeout 5 xmessage -timeout 2 "ANTARES test: a window of the '
        'proposal account" >/dev/null 2>&1; echo "XMESSAGE_EXIT $?"; fi',
        'for p in %s; do [ -x "$p" ] || continue; echo "PYTHON $p $("$p" -V 2>&1)"; "$p" -c %s 2>&1 | tail -8; '
        '"$p" -c "import PyQt5" 2>/dev/null && QT_QPA_PLATFORM=xcb timeout 20 "$p" -c %s 2>&1 | tail -1; done'
        % (pythons, q(modules), q(WINDOW_CHECK)),
        'rm -rf "$T"; [ -e "$T" ] && echo TMP_NOT_REMOVED || echo TMP_REMOVED',
    ])
    read_end, write_end = os.pipe()
    try:
        os.write(write_end, cookie)                    # small (< 1 kB): fits in the pipe before su starts
    finally:
        os.close(write_end)
    try:
        code, text = su_run(login, password, script, timeout=150, pass_fd=read_end)
    finally:
        os.close(read_end)
    for line in text.splitlines()[:60]:
        print("     " + line[:200])
    window = "WINDOW_OK" in text or "XMESSAGE_EXIT 0" in text
    full = [line.split()[1] for line in text.splitlines() if line.startswith("PYTHON ")]
    usable = []
    for python in full:
        block = text.split("PYTHON %s" % python, 1)[1].split("PYTHON ", 1)[0]
        if all("MOD_OK %s" % m in block for m in VIEWER_MODULES):
            usable.append(python)
    print("     read only, com-antares' side:")
    home = os.path.expanduser("~")
    print("       home %s: %s (others need x to reach the Python env and the programs)" % (
        home, stat.filemode(os.stat(home).st_mode)))
    readable, sensitive = home_exposure(home)
    tops = {item.split(os.sep, 1)[0] for item in readable}
    print("       files of the home readable by others today (outside the env and the repository): %d, in %d top-level "
          "entries (names not printed: they include people's folders)" % (len(readable), len(tops)))
    if sensitive:
        print("       SENSITIVE among them (would become reachable): %d: %s" % (len(sensitive), ", ".join(
            sensitive[:15])))
    for place in SHARED_PLACES:
        print("       shared place %-34s %s" % (place, "writable by com-antares" if os.access(place, os.W_OK)
                                               else ("exists, not writable" if os.path.isdir(place) else "absent")))
    result = "screen (X) %s, window %s, temporary HOME %s, Python with all the viewer's modules for %s: %s" % (
        "YES" if "X_CONNECT_OK" in text else "NO", "YES" if window else "not tried (no Python with PyQt5, no "
        "xmessage)" if "X_CONNECT_OK" in text else "NO", "yes" if "TMP_HOME_OK" in text else "NO", login,
        ", ".join(usable) if usable else "NONE")
    print("     -> " + result)
    return result



TRANSFER_HELPER = r"""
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
            entries = []
            for folder, dirs, files in os.walk(path):
                for name in files:
                    full = os.path.join(folder, name)
                    st = os.stat(full)
                    entries.append([os.path.relpath(full, root), st.st_size, st.st_mtime])
                if len(entries) > 20000:
                    break
            send({"ok": True, "entries": entries})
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
HELPER_PYTHONS = ("/usr/bin/python3", "/usr/Local/miniforge3/bin/python")


class Helper(object):
    """The transfer helper as the proposal account: su (password into the pty), then two pipes (fd 8: to it,
    fd 9: from it), JSON lines + exact-size payloads."""

    def __init__(self, login, password, root, timeout=30):
        to_child, self._to = os.pipe()
        self._from, from_child = os.pipe()
        command = "for p in %s; do [ -x \"$p\" ] && exec \"$p\" -c %s %s; done; echo NO_PYTHON" % (
            " ".join(HELPER_PYTHONS), shlex.quote(TRANSFER_HELPER), shlex.quote(root))
        self.pid, self.pty = pty.fork()
        if self.pid == 0:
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
        self.write = os.fdopen(self._to, "wb")
        self.read = os.fdopen(self._from, "rb")
        self.output = self._password(password, timeout)
        line = self.read.readline()
        if not line:
            raise OSError("the helper did not start: %s" % (self.finish() or self.output or "no answer"))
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

    def ask(self, request, payload=None):
        self.write.write((json.dumps(request) + "\n").encode())
        if payload is not None:
            for block in payload:
                self.write.write(block)
        self.write.flush()
        line = self.read.readline()
        if not line:
            raise OSError("the helper stopped")
        return json.loads(line.decode())

    def finish(self):
        """Stop the helper; its terminal output (no password in it)."""
        for handle in ("write", "read"):
            try:
                getattr(self, handle).close()
            except Exception:                           # noqa: BLE001
                pass
        output = b""
        deadline = time.time() + 10
        while time.time() < deadline:
            ready, _, _ = select.select([self.pty], [], [], 0.5)
            if self.pty in ready:
                try:
                    data = os.read(self.pty, 4096)
                except OSError:
                    break
                if not data:
                    break
                output += data
            elif os.waitpid(self.pid, os.WNOHANG)[0]:
                self.pid = 0
                break
        if self.pid:
            try:
                os.kill(self.pid, 9)
                os.waitpid(self.pid, 0)
            except OSError:
                pass
        os.close(self.pty)
        return output.decode("utf-8", "replace").replace("\r", "").strip()


def _blocks(megabytes, digest):
    for _ in range(megabytes):
        block = os.urandom(1 << 20)
        digest.update(block)
        yield block


def transfer_part(login, password, root, fetch_root=SPOOL):
    """f. Save / list / fetch through the helper as `login`; probe removed on both sides."""
    megabytes = min(1000, max(1, int(os.environ.get("ANTARES_TRANSFER_MB", "100"))))
    print("  f. the transfer helper as %s (project folder %s; probe %d MB)" % (login, root, megabytes))
    if not os.path.isdir(os.path.dirname(root)):
        print("     skipped: %s not reachable here" % os.path.dirname(root))
        return "skipped"
    try:
        helper = Helper(login, password, root)
    except Exception as exc:                            # noqa: BLE001
        print("     helper NOT started: %s" % exc)
        return "NO: the helper did not start (%s)" % str(exc)[:100]
    probe = "._antares_transfer_probe_%d" % os.getpid()
    name = "%s/sample_A/probe.bin" % probe
    fetched_dir = None
    result = "NO"
    try:
        r = helper.ready
        print("     helper running: uid %s, Python %s, root %s" % (r.get("uid"), r.get("python"), r.get("root")))
        answer = helper.ask({"op": "mkdir", "path": probe + "/sample_A"})
        print("     sample subfolder %s/sample_A: %s" % (probe, "made" if answer.get("ok") else answer.get("error")))
        digest = hashlib.sha256()
        start = time.time()
        # the checksum must be known before the payload: computed while sending, so sent in a second request
        blocks = list(_blocks(megabytes, digest))
        answer = helper.ask({"op": "put", "path": name, "size": megabytes << 20, "sha256": digest.hexdigest()},
                            blocks)
        save = time.time() - start
        del blocks
        print("     SAVE to Ruche through the helper: %s, %.1f s = %.1f MB/s" % (
            "OK (checksum checked by the helper)" if answer.get("ok") else "FAILED: %s" % answer.get("error"),
            save, megabytes / max(save, 1e-6)))
        listing = helper.ask({"op": "list", "path": probe})
        print("     LIST: %s" % (", ".join("%s %.1f MB" % (e[0], e[1] / 1048576.0) for e in listing.get("entries", []))
                                 if listing.get("ok") else listing.get("error")))
        fetched_dir = tempfile.mkdtemp(prefix="._antares_fetch_probe_", dir=fetch_root if os.access(
            fetch_root, os.W_OK) else None)
        os.chmod(fetched_dir, 0o700)
        start = time.time()
        answer = helper.ask({"op": "get", "path": name})
        copy, back = os.path.join(fetched_dir, "probe.bin"), hashlib.sha256()
        if answer.get("ok"):
            left = int(answer["size"])
            with open(copy, "wb") as fh:
                while left:
                    block = helper.read.read(min(left, 1 << 20))
                    if not block:
                        break
                    left -= len(block)
                    fh.write(block)
                    back.update(block)
                fh.flush()
                os.fsync(fh.fileno())
        fetch = time.time() - start
        same = answer.get("ok") and back.hexdigest() == digest.hexdigest()
        print("     FETCH into %s (%s): %s, %.1f s = %.1f MB/s" % (
            fetched_dir, stat.filemode(os.stat(fetched_dir).st_mode), "checksum SAME" if same else
            "FAILED (%s)" % (answer.get("error") or "checksum differs"), fetch, megabytes / max(fetch, 1e-6)))
        if same and listing.get("ok"):
            result = "YES: save %.0f MB/s, fetch %.0f MB/s (%d MB, checksums same)" % (
                megabytes / max(save, 1e-6), megabytes / max(fetch, 1e-6), megabytes)
    except Exception as exc:                            # noqa: BLE001
        print("     transfer FAILED: %s: %s" % (type(exc).__name__, exc))
        result = "NO (%s)" % str(exc)[:100]
    finally:
        if fetched_dir:
            shutil.rmtree(fetched_dir, ignore_errors=True)
            print("     fetched copy removed: %s" % (not os.path.exists(fetched_dir)))
        try:
            answer = helper.ask({"op": "remove", "path": probe})
            print("     probe on Ruche removed: %s" % ("yes" if answer.get("ok") else answer.get("error")))
            helper.ask({"op": "quit"})
        except Exception as exc:                        # noqa: BLE001
            print("     probe on Ruche NOT removed (%s): please delete %s/%s" % (exc, root, probe))
        tail = helper.finish()
        if tail:
            print("     helper terminal: %s" % " ".join(tail.split())[:200])
    print("     -> " + result)
    return result


def login_part(login, project_folder, realm, ldap_url=""):
    """The optional user check. Returns {"a": ldap, "b": su, "c": smb} results (the password is never kept)."""
    code, text = run(["id", login])
    print("  id %s: %s" % (login, text[:600]))
    own = os.path.join(USERS, login)
    print("  his project folder: " + describe(own))
    for folder in (project_folder, own):
        if folder and os.path.isdir(folder):
            gid = os.stat(folder).st_gid
            inside = "(%s)" % group_name(gid) in text
            print("  the group of %s is %s: %s is %sin it" % (folder, group_name(gid), login, "" if inside else "NOT "))
    password = ask_password(login)
    if not password:
        print("  password: not typed (the password checks are skipped)")
        return {}
    results = {}
    try:
        results["LDAP"] = ldap_part(login, password, ldap_url)
        results["su"] = su_part(login, password, own)
        results["SMB"] = smb_part(login, password, login)
        results["programs as the user"] = user_env_part(login, password)
        results["ARPES viewer as the user"] = viewer_as_user_part(login, password)
        results["transfer helper"] = transfer_part(login, password, os.path.join(USERS, login))
        if shutil.which("kinit"):
            cache = tempfile.NamedTemporaryFile(prefix="antares_krb5cc_", delete=False)
            cache.close()
            env = dict(os.environ, KRB5CCNAME="FILE:" + cache.name)
            principal = login if "@" in login or not realm else "%s@%s" % (login, realm)
            code, text = run(["kinit", principal], stdin=password + "\n", timeout=20, env=env)
            results["Kerberos"] = "ACCEPTED" if code == 0 else "refused (%s)" % " ".join(text.split())[:100]
            run(["kdestroy"], env=env)
            os.remove(cache.name)
        else:
            results["Kerberos"] = "kinit not installed"
    finally:
        password = None
    return results


def ask_password(login):
    if not os.environ.get("DISPLAY"):
        return ""
    code, text = run(["zenity", "--password", "--title=Password of %s (only for the checks, never written)" % login],
                     timeout=300)
    return text if code == 0 else ""


def conclusions(found):
    sec = found.get("sec") or "?"
    lines = []
    if sec == "sys":
        lines.append("Ruche is mounted with sec=sys: the file server decides by the Unix account of the program "
                     "(%s), not by a password. A user's login can PROVE who the user is (kinit, if accepted) and "
                     "be compared with the project folder's group, but it cannot give this program more rights: "
                     "the program can write only where %s itself may write." % (found["account"], found["account"]))
    elif sec.startswith("krb5"):
        lines.append("Ruche is mounted with %s: the file server asks for a Kerberos ticket of the user; a login + "
                     "password (kinit) in the program's session can open the user's own folders (to check with a "
                     "real login, part 7)." % sec)
    else:
        lines.append("Ruche mount not found here: no direct access from this computer (only through srv5 / "
                     "FileTransfer).")
    for label, result in found.get("probes", []):
        lines.append("Direct write (as %s) to %s: %s" % (found["account"], label, result))
    if found.get("users_closed"):
        lines.append("The user project folders of antares-users are closed to %s (owner = the proposal account, "
                     "group g<proposal>, mode rwxrwx---): the program as it runs now cannot write there."
                     % found["account"])
    for way, result in (found.get("login") or {}).items():
        lines.append("With the user's password, %s: %s" % (way, result))
    lines.append("Whatever the way, the Data storage page can: ask the project and the login, check them, and only "
                 "then enable the scans; the files go where the check succeeded.")
    return lines


def main():
    if SIMULATE:
        print("(simulation: nothing read)")
        return 0
    found = {"account": pwd.getpwuid(os.getuid()).pw_name, "probes": []}

    section("0. This account")
    print("  %s uid %d, groups: %s" % (found["account"], os.getuid(), ", ".join(
        sorted({group_name(g) for g in os.getgroups()}))))

    section("1. NFS mounts of Ruche and srv5 (/proc/mounts)")
    seen_hosts = set()
    for m in mounts():
        o = m["options"]
        print("  %s on %s  %s vers=%s sec=%s %s" % (m["source"], m["target"], m["type"], o.get("vers", "?"),
                                                    security(m), "rw" if "rw" in o else "ro" if "ro" in o else "?"))
        if "ruche" in m["target"] and "sec" not in found:
            found["sec"] = security(m)
        host = m["source"].split(":")[0]
        if host and host not in seen_hosts:
            seen_hosts.add(host)
            print("    file server %s: nfs 2049 %s, ssh 22 %s, smb 445 %s" % (
                host, port(host, 2049), port(host, 22), port(host, 445)))
    if not seen_hosts:
        print("  no NFS mount of Ruche or srv5 here")

    section("2. The roots")
    for path in (RUCHE, USERS, SOLEIL, COMMISSIONING):
        print("  " + describe(path))

    section("3. Project folders of %s (newest 40)" % USERS)
    names, total = projects()
    if names is None:
        print("  not listed: %s" % total)
    else:
        print("  %d project folder(s)" % total)
        closed = 0
        for name in names:
            path = os.path.join(USERS, name)
            print("  " + describe(path))
            if name.isdigit() and not os.access(path, os.W_OK):
                closed += 1
        found["users_closed"] = closed > 0 and closed >= sum(1 for n in names if n.isdigit()) - 1

    section("3b. The spool of srv5 (%s): root and project folders (newest 15)" % SPOOL)
    print("  " + describe(SPOOL))
    spool_names, spool_total = projects(SPOOL, 15)
    if spool_names is None:
        print("  not listed: %s" % spool_total)
    else:
        for name in spool_names:
            print("  " + describe(os.path.join(SPOOL, name)))

    section("4. The data storage (Tango, read only)")
    ruche_project, ldap_url = tango_part()
    print("  current Ruche project folder: %s" % (ruche_project or "(not read)"))
    print("  LDAP server of the ProjectManager: %s" % (ldap_url or "(not seen in its log)"))

    section("5. WRITE PROBE (the only change: a folder and a %d MB file, removed at once)" % PROBE_MB)
    tried = set()
    for label, folder in (("the current Ruche project folder", ruche_project), ("antares-soleil/com-antares",
                                                                                 COMMISSIONING)):
        if not folder or os.path.normpath(folder) in tried:
            continue
        tried.add(os.path.normpath(folder))
        result = probe(folder)
        found["probes"].append(("%s (%s)" % (label, folder), result))
        print("  %s: %s" % (folder, result))

    section("6. Identity services on this computer")
    realm = identity_part()
    if names:
        owners = sorted({user_name(os.stat(os.path.join(USERS, n)).st_uid) for n in names})
        print("  owners of the project folders: %s" % ", ".join(owners[:30]))

    section("7. Optional: a user's login")
    login = os.environ.get("ANTARES_TEST_LOGIN", "").strip()
    if login and not re.match(r"^[A-Za-z0-9._@-]{1,64}$", login):
        print("  login %r refused (letters, digits, . _ @ - only)" % login[:64])
    elif login:
        found["login"] = login_part(login, ruche_project, realm, ldap_url)
    else:
        print("  no login typed (skipped)")

    section("8. What this means")
    for line in conclusions(found):
        print("  - " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
