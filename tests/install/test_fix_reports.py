"""Fix reports (installer/brain.py fix-reports and report): the repository read from the package's git remote,
scrubbing, de-duplication, the auto rate limit and the four modes. Runs in a scratch home with a fake gh first on PATH
that records its arguments. No real issue can be filed: the repository is example-owner/example-repo, gh's config
folder is an empty one, and the test stops unless the gh found is the fake.

    python tests/install/test_fix_reports.py

run_install_test.py runs it too. Exits non-zero on the first check that fails.
"""
import importlib.util
import json
import os
import random
import shutil
import socket
import string
import subprocess
import sys
import tempfile

PKG = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REPO = "example-owner/example-repo"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

FAKE_GH = r'''import json, os, sys
args = sys.argv[1:]
body = sys.stdin.read() if "--body-file" in args else ""
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"args": args, "stdin": body}) + "\n")
if args[:2] == ["auth", "status"]:
    sys.exit(0 if os.environ.get("FAKE_GH_AUTH") == "ok" else 1)
if args[:2] == ["issue", "create"]:
    n = sum(1 for _ in open(os.environ["FAKE_GH_LOG"], encoding="utf-8"))
    print("https://github.com/example-owner/example-repo/issues/%d" % n)
    sys.exit(0)
sys.exit(1)
'''


def fail(msg, out=""):
    print("FAILED: " + msg)
    if out:
        print(out[-3000:])
    sys.exit(1)


def git(args, cwd):
    subprocess.run(["git"] + args, cwd=cwd, check=True, capture_output=True, creationflags=NO_WINDOW)


def make_clone(path, remote):
    os.makedirs(path)
    git(["init", "-q"], path)
    if remote:
        git(["remote", "add", "origin", remote], path)
    git(["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "x"], path)


def main():
    home = tempfile.mkdtemp(prefix="bfa_fixrep_")
    brain = os.path.join(home, "Minds", "zebrabrain")
    pkg = os.path.join(home, "pkgclone")
    make_clone(pkg, "git@github.com:%s.git" % REPO)
    # a package file and its installed copy (framework/dreaming -> local/runtime/dreaming)
    for d in (os.path.join(pkg, "brain", "framework", "dreaming"), os.path.join(brain, "local", "runtime", "dreaming"),
              os.path.join(brain, "framework", "dreaming")):
        os.makedirs(d, exist_ok=True)
    for d in (os.path.join(pkg, "brain", "framework", "dreaming"), os.path.join(brain, "local", "runtime", "dreaming")):
        open(os.path.join(d, "sample_hook.py"), "w").close()
    shutil.copy2(os.path.join(PKG, "installer", "brain.py"), brain)
    shutil.copy2(os.path.join(PKG, "features.json"), brain)
    shutil.copy2(os.path.join(PKG, "installer", "jobs.json"), brain)
    shutil.copy2(os.path.join(PKG, "brain", "framework", "dreaming", "scan_secrets.py"),
                 os.path.join(brain, "framework", "dreaming"))
    json.dump({"home": home, "brain_parent": "Minds", "brain_name": "zebrabrain", "partner_name": "Quillon Varga",
               "gh_owner": "dkwolf42", "project_dir": os.path.join(home, "research", "acme-merger")},
              open(os.path.join(brain, "answers.json"), "w", encoding="utf-8"))
    rec = {"package": pkg, "brain_folder": brain, "home": home, "files": {}}
    json.dump(rec, open(os.path.join(brain, "install_record.json"), "w", encoding="utf-8"))
    # the fake gh, first on PATH
    fakebin = os.path.join(home, "fakebin")
    os.makedirs(fakebin)
    script = os.path.join(fakebin, "fake_gh.py")
    open(script, "w", encoding="utf-8").write(FAKE_GH)
    if os.name == "nt":
        open(os.path.join(fakebin, "gh.cmd"), "w", newline="").write('@"%s" "%s" %%*\r\n' % (sys.executable, script))
    else:
        p = os.path.join(fakebin, "gh")
        open(p, "w").write('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, script))
        os.chmod(p, 0o755)
    log = os.path.join(home, "gh_calls.jsonl")
    open(log, "w").close()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MATHBRAIN_", "BRAIN_", "GH_", "GITHUB_TOKEN"))}
    env.update(HOME=home, USERPROFILE=home, TMPDIR=home, USER="fakeuser42", USERNAME="fakeuser42", LOGNAME="fakeuser42",
               PATH=fakebin + os.pathsep + env.get("PATH", ""), GH_CONFIG_DIR=os.path.join(home, "ghcfg"),
               FAKE_GH_LOG=log, FAKE_GH_AUTH="ok", MATH_RECALL_SERVER_DISABLE="1", PYTHONUTF8="1")
    found = shutil.which("gh", path=env["PATH"])
    if not found or os.path.dirname(os.path.abspath(found)) != os.path.abspath(fakebin):
        fail("the gh found first on PATH is %s, not the fake; stopping before anything could be filed" % found)

    def bp(*args, **kw):
        r = subprocess.run([sys.executable, os.path.join(brain, "brain.py")] + list(args), env=dict(env, **kw),
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        return r.returncode, r.stdout + r.stderr

    def calls(kind=("issue", "create")):
        return [json.loads(ln) for ln in open(log, encoding="utf-8") if ln.strip()
                and tuple(json.loads(ln)["args"][:2]) == kind]

    def cfg():
        return json.load(open(os.path.join(brain, "local", "fix_reports", "config.json"), encoding="utf-8"))

    def queue():
        p = os.path.join(brain, "local", "fix_reports", "queue.jsonl")
        return [ln for ln in open(p, encoding="utf-8") if ln.strip()] if os.path.exists(p) else []

    # 1. the repository comes from the clone's remote, and the commit with it
    rc, out = bp("fix-reports", "off", "--from-install")
    head = subprocess.run(["git", "-C", pkg, "rev-parse", "HEAD"], capture_output=True, text=True,
                          creationflags=NO_WINDOW).stdout.strip()
    if rc or cfg().get("repo") != REPO or cfg().get("mode") != "off" or cfg().get("package_commit") != head:
        fail("fix-reports --from-install should record %s, mode off and commit %s: %s" % (REPO, head, cfg()), out)
    spec = importlib.util.spec_from_file_location("installed_brain", os.path.join(brain, "brain.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for url, want in (("git@github.com:a-b/c.d.git", "a-b/c.d"), ("https://github.com/a/b", "a/b"),
                      ("https://github.com/a/b.git/", "a/b"), ("ssh://git@github.com/a/b.git", "a/b"),
                      ("https://x-access-token:abc@github.com/a/b.git", "a/b"),
                      ("https://gitlab.com/a/b.git", None), ("", None)):
        if mod.parse_github(url) != want:
            fail("parse_github(%r) gave %r, not %r" % (url, mod.parse_github(url), want))
    bare = os.path.join(home, "noremote")
    make_clone(bare, None)
    other = os.path.join(home, "gitlab")
    make_clone(other, "https://gitlab.com/a/b.git")
    if mod.repo_from_remote(bare) is not None or mod.repo_from_remote(other) is not None:
        fail("a clone with no GitHub remote should give no repository")
    # a package unpacked (no .git of its own) inside some other clone must not take that clone's origin
    outer = os.path.join(home, "dotfiles")
    make_clone(outer, "https://github.com/someone-else/their-project.git")
    unpacked = os.path.join(outer, "unpacked-package")
    os.makedirs(unpacked)
    if mod.repo_from_remote(unpacked) is not None:
        fail("a folder inside another clone took its origin: %s" % mod.repo_from_remote(unpacked))
    print("ok   repository from the remote (%s), commit recorded, parser on 7 URL forms, not from an enclosing clone"
          % REPO)

    host = socket.gethostname().split(".")[0]
    token = "gh" + "p_" + "".join(random.choice(string.ascii_letters + string.digits) for _ in range(36))
    # a private key block: every line of it goes, the body lines too (built here, so no key text sits in the file)
    key_line = "".join(random.choice(string.ascii_letters + string.digits + "+/") for _ in range(64))
    key = "-----BEGIN " + "OPENSSH PRIVATE KEY-----\n" + key_line + "\n-----END " + "OPENSSH PRIVATE KEY-----\n"
    details = ("The hook crashed under %s/Minds/zebrabrain/local/runtime/dreaming and %s\\work.\n"
               "fakeuser42 saw it while working with Quillon on zebrabrain; mail quillon@example.org.\n"
               "token = %s\n%sLooked at @someone's change.\n"
               "git: could not read github.com/dkwolf42/brain-data on %s, in ~/research/acme-merger\n"
               "Authorization: Basic dXNlcjpodW50ZXIyaHVudGVyMg==\n"
               % (home, home.replace("/", "\\"), token, key, host))
    hook = os.path.join(brain, "local", "runtime", "dreaming", "sample_hook.py")
    common = ["--details", details, "--error", "KeyError: 'x' at line 12 in %s" % hook, "--fix", "guarded the key",
              "--file", hook]

    # 2. mode off: nothing drafted, nothing sent, even with --yes
    rc, out = bp("report", "Hook crash", *common, "--yes")
    if rc or calls() or "off" not in out or os.path.exists(os.path.join(brain, "local", "fix_reports", "sent.jsonl")):
        fail("mode off must send nothing", out)
    print("ok   mode off sends nothing")

    # 3. ask without --yes: the scrubbed draft is shown, nothing sent
    bp("fix-reports", "ask")
    rc, out = bp("report", "Hook crash for fakeuser42", *common)
    if rc or calls() or "Not sent" not in out:
        fail("ask mode without --yes must show the draft and send nothing", out)
    leaks = [x for x in (home, home.replace("/", "\\"), "fakeuser42", "zebrabrain", "Quillon", token, key_line,
                         "PRIVATE KEY", "quillon@example.org", "dkwolf42", "acme-merger", host,
                         "dXNlcjpodW50ZXIyaHVudGVyMg") if x.lower() in out.lower()]
    if leaks or not all(x in out for x in ("~", "<user>", "<email>", "<partner>", "<brain-folder>",
                                           "brain/framework/dreaming/sample_hook.py")):
        fail("the draft should be scrubbed and name the package file; leaked: %s" % leaks, out)
    print("ok   ask without --yes sends nothing; the draft is scrubbed (home, user, brain, partner, e-mail, token, key,"
          " GitHub account, computer name, project folder, Basic auth)")

    # 4. ask with --yes: sent once through gh, scrubbed; the same error again is not sent again
    rc, out = bp("report", "Hook crash for fakeuser42", *common, "--yes")
    sent = calls()
    if rc or len(sent) != 1:
        fail("ask with --yes should file one issue", out)
    a = sent[0]["args"]
    if a[a.index("-R") + 1] != REPO or not a[a.index("--title") + 1].startswith("[brain report] "):
        fail("gh was called as %s" % a)
    body = sent[0]["stdin"] + " " + " ".join(a)
    if [x for x in (home, "fakeuser42", "zebrabrain", "Quillon", token) if x.lower() in body.lower()]:
        fail("what went to gh is not scrubbed", body)
    fenced = sent[0]["stdin"].split("```text\n", 1)[-1].split("\n```", 1)[0]
    if "@someone" not in fenced:
        fail("the details should sit in a code fence, so an @name in them notifies nobody", sent[0]["stdin"])
    for k in ("Package: commit " + head, "System: ", "Python ", "File: brain/framework/dreaming/sample_hook.py",
              "guarded the key", "KeyError"):
        if k not in sent[0]["stdin"]:
            fail("the body lacks %r" % k, sent[0]["stdin"])
    rc, out = bp("report", "Another title", "--details", "again", "--error",
                 "KeyError: 'x' at line 99 in %s" % hook, "--file", hook, "--yes")
    if rc or len(calls()) != 1 or "already reported" not in out:
        fail("the same file and error (another line number) should not be sent again", out)
    print("ok   ask with --yes files one issue through gh; a repeat is not sent again")

    # 5. auto with no logged-in gh: nobody may be there to open a link, so the report waits in the queue
    bp("fix-reports", "auto")
    rc, out = bp("report", "No gh", "--error", "IndexError: no gh", "--file", hook, FAKE_GH_AUTH="no")
    with open(os.path.join(brain, "local", "fix_reports", "sent.jsonl"), encoding="utf-8") as fh:
        n_sent = sum(1 for ln in fh if ln.strip())
    if rc or len(calls()) != 1 or len(queue()) != 1 or n_sent != 1 or "issues/new?" in out:
        fail("auto mode without a logged-in gh should queue the report, not count a link as sent", out)
    print("ok   auto without a logged-in gh queues the report")

    # 6. auto: three a day, the fourth waits in the queue
    for i in range(4):
        rc, out = bp("report", "Auto %d" % i, "--error", "ValueError: case %s" % "abcdefgh"[i], "--file", hook)
    if len(calls()) != 4 or len(queue()) != 2 or "queued" not in out:
        fail("auto should send 3 a day and queue the 4th: %d sent in all, %d queued" % (len(calls()), len(queue())),
             out)
    print("ok   auto sends 3 a day and queues the rest")

    # 7. collect: queued, nothing sent; report send sends the queue
    bp("fix-reports", "collect")
    rc, out = bp("report", "Collected", "--error", "OSError: collected one", "--file", hook)
    if rc or len(calls()) != 4 or len(queue()) != 3:
        fail("collect should queue the report and send nothing", out)
    rc, out = bp("report", "list")
    if "Collected" not in out or "Auto 3" not in out:
        fail("report list should show the queue", out)
    bp("fix-reports", "ask")
    rc, out = bp("report", "send")
    if rc or len(calls()) != 4 or len(queue()) != 3 or "--yes" not in out:
        fail("in ask mode report send without --yes should show the queue and send nothing", out)
    bp("fix-reports", "collect")
    rc, out = bp("report", "send")
    if rc or len(calls()) != 7 or queue():
        fail("report send should send the three queued reports", out)
    print("ok   collect queues; report send sends the queue (in ask mode only with --yes)")

    # 8. gh not logged in: a prefilled link, and gh is never asked to file
    bp("fix-reports", "ask")
    rc, out = bp("report", "Link case", "--error", "RuntimeError: link", "--file", hook, "--yes", FAKE_GH_AUTH="no")
    if rc or len(calls()) != 7 or "https://github.com/%s/issues/new?title=" % REPO not in out:
        fail("without a logged-in gh the report should come as a link", out)
    print("ok   without a logged-in gh, a prefilled link")

    # 9. a file that is not the package's is refused, nothing sent
    stray = os.path.join(brain, "memory", "private_note.md")
    os.makedirs(os.path.dirname(stray))
    open(stray, "w").close()
    rc, out = bp("report", "Stray", "--error", "x", "--file", stray, "--yes")
    if rc != 2 or len(calls()) != 7:
        fail("a file the package did not install should be refused", out)
    print("ok   a file the package did not install is refused")

    # 10. no GitHub remote: it says it cannot send and stays off
    rec["package"] = bare
    json.dump(rec, open(os.path.join(brain, "install_record.json"), "w", encoding="utf-8"))
    rc, out = bp("fix-reports", "auto", "--from-install")
    if cfg().get("mode") != "off" or "cannot be sent" not in out:
        fail("with no GitHub remote the mode should stay off", out)
    rc, out = bp("doctor")
    if "fix reports" not in out:
        fail("the doctor should show the fix reports mode", out)
    print("ok   no GitHub remote: cannot send, stays off; the doctor shows the mode")
    shutil.rmtree(home, ignore_errors=True)
    print("fix reports: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
