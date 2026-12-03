"""What a hosted runner offers the install test. Prints one line per check and exits 0; it only reports."""
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile


def line(name, value):
    print("%-28s %s" % (name, value))


def run(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        return "exit %d: %s" % (r.returncode, (r.stdout or r.stderr).strip().splitlines()[0][:100] if (r.stdout or r.stderr).strip() else "")
    except Exception as e:
        return "%s: %s" % (type(e).__name__, e)


def replace_while_open(kind):
    """Write a file, hold it open as a reader would, then os.replace a new one over it."""
    d = tempfile.mkdtemp()
    target = os.path.join(d, "index.db")
    if kind == "sqlite":
        con = sqlite3.connect(target)
        con.execute("create table t (x)")
        con.commit()
        con.close()
        held = sqlite3.connect("file:%s?mode=ro" % target.replace("\\", "/"), uri=True)
        held.execute("select count(*) from t").fetchone()
    else:
        with open(target, "w") as f:
            f.write("old")
        held = open(target, "rb")
    new = os.path.join(d, "index.db.new")
    with open(new, "w") as f:
        f.write("new")
    try:
        os.replace(new, target)
        out = "replaced"
    except OSError as e:
        out = "failed: %s" % e.__class__.__name__ + (" winerror %s" % getattr(e, "winerror", "")).rstrip()
    held.close()
    shutil.rmtree(d, ignore_errors=True)
    return out


line("system", "%s %s" % (platform.system(), platform.release()))
line("python", sys.version.split()[0] + " at " + sys.executable)
line("home", os.path.expanduser("~"))
line("case-sensitive temp", str(not os.path.exists(tempfile.gettempdir().upper())))
line("git", run(["git", "--version"]))
line("gh", run(["gh", "--version"]))
line("replace over open file", replace_while_open("plain"))
line("replace over open sqlite", replace_while_open("sqlite"))
if os.name == "nt":
    line("schtasks", run(["schtasks", "/query", "/fo", "csv", "/nh"]))
    line("powershell", run(["powershell", "-NoProfile", "-Command", "$PSVersionTable.PSVersion.ToString()"]))
else:
    line("launchctl", run(["launchctl", "print", "gui/%d" % os.getuid()]))
