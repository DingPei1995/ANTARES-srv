"""Server test: can srv11 / srv12 write the data DIRECTLY to Ruche (/nfs/ruche-antares), and could a user's login
open his project folder? tests/scan_tests/Test_Ruche_access.sh -> tools/ruche_access_test.sh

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
    7. OPTIONAL, only if a login was typed (ANTARES_TEST_LOGIN; the password is asked in a window, never written):
       that user's groups (id), is he in the group of the current project folder, does kinit accept his password
       (a private ticket cache, destroyed at once)
    8. what this means for "connect to the project folder with the user's credentials" (conclusions)
ANTARES_TEST_SIMULATE=1: nothing is read (tests of this repository).
"""
import grp
import hashlib
import os
import pwd
import re
import shutil
import socket
import stat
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


def tango_part():
    """The project of the data storage, read only. Returns the Ruche project folder (storageProjectPath) or ""."""
    try:
        import tango
    except ImportError as exc:
        print("  PyTango not here (%s)" % exc)
        return ""
    ruche = ""
    for device, attributes in ((RECORDING_MANAGER, ("projectCode", "spoolProjectPath", "storageProjectPath",
                                                     "dataSubDirectory", "rootFileName")), (PROJECT_MANAGER, None)):
        try:
            proxy = tango.DeviceProxy(device)
            proxy.set_timeout_millis(5000)
            print("  %s  state %s" % (device, proxy.state()))
            for name in attributes or sorted(proxy.get_attribute_list(), key=str.lower):
                try:
                    value = proxy.read_attribute(name).value
                    value = value.tolist() if hasattr(value, "tolist") else value
                    if name == "storageProjectPath":
                        ruche = str(value).strip()
                    print("    attr %-26s %s" % (name, " ".join(str(value).split())[:300]))
                except Exception as exc:                # noqa: BLE001
                    print("    attr %-26s NOT READ (%s)" % (name, why(exc, 100)))
            commands = proxy.command_list_query()
            print("    commands (names only, none is run): %s" % ", ".join(c.cmd_name for c in commands))
        except Exception as exc:                        # noqa: BLE001
            print("  %s NOT READ (%s)" % (device, why(exc)))
    return ruche if ruche.startswith("/") else ""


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


def login_part(login, project_folder, realm):
    """The optional user check: groups, project group, password accepted by Kerberos (never written)."""
    code, text = run(["id", login])
    print("  id %s: %s" % (login, text[:600]))
    if project_folder and os.path.isdir(project_folder):
        gid = os.stat(project_folder).st_gid
        try:
            members = grp.getgrgid(gid).gr_mem
        except KeyError:
            members = []
        groups = text.split("groups=")[-1] if "groups=" in text else ""
        inside = "(%s)" % group_name(gid) in groups or login in members
        print("  the group of %s is %s: %s is %sin it" % (project_folder, group_name(gid), login,
                                                        "" if inside else "NOT "))
    password = ask_password(login)
    if not password:
        print("  password: not typed (kinit not tried)")
        return
    cache = tempfile.NamedTemporaryFile(prefix="antares_krb5cc_", delete=False)
    cache.close()
    env = dict(os.environ, KRB5CCNAME="FILE:" + cache.name)
    principal = login if "@" in login or not realm else "%s@%s" % (login, realm)
    try:
        code, text = run(["kinit", principal], stdin=password + "\n", timeout=20, env=env)
        if code is None:
            print("  kinit %s: %s" % (principal, text))
        elif code == 0:
            print("  kinit %s: ACCEPTED (the login and password are valid for Kerberos here)" % principal)
            print("  " + " | ".join(run(["klist"], env=env)[1].splitlines()[:6]))
        else:
            print("  kinit %s: REFUSED (%s)" % (principal, " ".join(text.split())[:200]))
    finally:
        run(["kdestroy"], env=env)
        try:
            os.remove(cache.name)
        except OSError:
            pass
        password = None


def ask_password(login):
    if not os.environ.get("DISPLAY"):
        return ""
    code, text = run(["zenity", "--password", "--title=Password of %s (only for kinit, never written)" % login],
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
        lines.append("Direct write to %s: %s" % (label, result))
    lines.append("The Data storage page can therefore: ask the project (number), check the folder (exists, "
                 "writable: this test's probe), optionally check the user's login (kinit + group of the folder), "
                 "and only then enable the scans; where the files go follows from the probes above.")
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
        for name in names:
            print("  " + describe(os.path.join(USERS, name)))

    section("4. The data storage (Tango, read only)")
    ruche_project = tango_part()
    print("  current Ruche project folder: %s" % (ruche_project or "(not read)"))

    section("5. WRITE PROBE (the only change: a folder and a %d MB file, removed at once)" % PROBE_MB)
    for label, folder in (("the current Ruche project folder", ruche_project), ("antares-soleil/com-antares",
                                                                                 COMMISSIONING)):
        if label.startswith("the current") and not folder:
            continue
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
        login_part(login, ruche_project, realm)
    else:
        print("  no login typed (skipped)")

    section("8. What this means")
    for line in conclusions(found):
        print("  - " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
