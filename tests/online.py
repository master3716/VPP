"""Puts tests/everything/online.vpp online for real, with Docker and with Kubernetes, then loses its data and gets it back.

    python tests/online.py docker
    python tests/online.py kubernetes     needs kind, kubectl and helm

.github/workflows/online.yml runs it. It takes over the ports 80 and 443."""
import atexit
import http.client
import json
import os
import shutil
import ssl
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from vpp import compiler  # noqa: E402

OUT = ROOT / "build" / "online"
PNG = b"\x89PNG\r\n\x1a\n" + bytes(2_000_000)  # over the 1 MB that some proxies allow


def sh(*cmd, cwd=OUT, ok=True, **kw):
    print("$", *cmd, flush=True)
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kw)
    print(r.stdout[-3000:], flush=True)
    if ok and r.returncode:
        sys.exit(f"FAILED: {cmd}")
    return r.stdout


class Person:
    def __init__(self, port, tls, host="localhost"):
        self.port, self.tls, self.host, self.cookie = port, tls, host, ""

    def __call__(self, method, path, body=None, **headers):
        c = http.client.HTTPSConnection("localhost", self.port, timeout=30, context=ssl._create_unverified_context()) if self.tls else http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request(method, path, body if body is None or isinstance(body, bytes) else json.dumps(body), {"host": self.host, "content-type": "application/json", "cookie": self.cookie, **headers})
        r = c.getresponse()
        data = r.read()
        if r.headers.get("set-cookie"):
            self.cookie = r.headers["set-cookie"].split(";")[0]
        try:
            return r.status, json.loads(data)
        except ValueError:
            return r.status, data


def check(what, good, more=""):
    print(("  ok    " if good else "  FAIL  ") + what, more if not good else "", flush=True)
    if not good:
        sys.exit(1)


def use(p):
    """What a person does. Returns the file of the note."""
    check("the page opens", b'<div id="root">' in p("GET", "/")[1])
    check("an account", p("POST", "/api/auth/register", {"name": "Dana", "email": "d@x.com", "password": "password1"})[0] == 201)
    code, got = p("POST", "/api/files?name=vee.png", PNG)
    check("a picture of 2 MB", code == 201, got)
    check("a note", p("POST", "/api/notes", {"title": "keep me", "picture": got["file"]})[0] == 201)
    stranger = Person(p.port, p.tls, p.host)
    codes = [stranger("POST", "/api/auth/login", {"email": "x@x.com", "password": "guess"}, **{"x-forwarded-for": f"9.9.9.{i}"})[0] for i in range(8)]
    check("a made-up address does not get more tries", codes[-1] == 429, codes)
    return got["file"]


def there(p, file, what):
    for _ in range(60):
        code, got = p("GET", "/api/notes")
        if code == 200:
            break
        time.sleep(2)
    check(what, code == 200 and [n["title"] for n in got["items"]] == ["keep me"] and p("GET", "/api/files/" + file)[1] == PNG, got)


def make():
    shutil.rmtree(OUT, ignore_errors=True)
    app = compiler.load(ROOT / "tests" / "everything" / "online.vpp")
    compiler.write(compiler.generate(app), OUT)
    said = sh("sh", "host/start.sh", ok=False)
    check("nothing starts without the gate", "has not passed" in said and not (OUT / "host" / ".env").exists())
    (OUT / "vpp-passed.json").write_text("{}")  # only a test may do this


def docker():
    make()
    said = sh("sh", "host/start.sh", ok=False)
    check("it says which setting is missing", "fill in SMTP_URL" in said)
    env = OUT / "host" / ".env"
    check("only the owner can read the secrets", oct(env.stat().st_mode)[-3:] == "600")
    env.write_text(env.read_text().replace("SMTP_URL=", "SMTP_URL=smtp://127.0.0.1:1").replace("SITE=notes.example.com", "SITE=localhost"))
    sh("sh", "host/start.sh")
    p = Person(443, True)
    file = use(p)
    sh("sh", "host/start.sh")  # an update makes a backup first
    there(p, file, "an update keeps the data")
    saved = sorted((OUT / "host/backups").glob("before-*.dump")) if os.access(OUT / "host/backups", os.R_OK) else []
    names = [x.name for x in saved] or sh("sudo", "ls", OUT / "host/backups").split()
    first = next(n for n in names if n.startswith("before-"))
    for _ in range(30):  # the first try can meet the tables while they are made. The next one is a minute later
        names = sh("sudo", "ls", OUT / "host/backups").split()
        if any(n.startswith("2") for n in names):
            break
        time.sleep(5)
    else:
        sh("docker", "compose", "logs", "backup", cwd=OUT / "host")
    check("the timer made one too", any(n.startswith("2") for n in names), names)
    check("the note is gone", p("DELETE", "/api/notes/1")[0] == 204 and p("GET", "/api/notes")[1]["items"] == [])
    sh("sudo", "sh", "host/restore.sh", OUT / "host/backups" / first, "--yes")
    there(p, file, "the backup brings it back")
    said = sh("sudo", "sh", "host/restore.sh", "host/compose.yaml", "--yes", ok=False)
    check("a file that is no backup changes nothing", "Done" not in said)
    there(p, file, "and the data is still there")


def kubernetes():
    make()
    sh("docker", "build", "-q", "-t", "notes:1", ".")
    sh("kind", "create", "cluster", "--wait", "120s")
    sh("kind", "load", "docker-image", "notes:1")
    install = ("sh", "helm/install.sh", "notes", "default", "--set-string", "app.secrets.SMTP_URL=smtp://127.0.0.1:1", "--wait", "--timeout", "8m")
    try:
        sh(*install)
    except SystemExit:
        sh("kubectl", "get", "pods", "-A")
        sh("kubectl", "logs", "-l", "app.kubernetes.io/component=app", "--tail", "30", ok=False)
        raise
    forward = None

    def reach():
        nonlocal forward
        if forward:
            forward.kill()
        forward = subprocess.Popen(["kubectl", "port-forward", "svc/notes-app", "8099:80"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        atexit.register(forward.kill)  # or its output would keep the log open
        for _ in range(30):
            time.sleep(1)
            try:
                return Person(8099, False)("GET", "/ready")
            except OSError:
                pass
    reach()
    p = Person(8099, False)
    file = use_in_cluster(p)
    sh(*install, "--set", "app.replicas=2")
    reach()
    there(p, file, "an update keeps the data, and two copies start together")
    for _ in range(30):
        names = [ln.split()[-1] for ln in sh("sh", "helm/restore.sh").splitlines() if ln.endswith(".dump")]
        if names:
            break
        time.sleep(5)
    else:
        sh("kubectl", "logs", "statefulset/notes-postgres", "-c", "backup")
    check("the timer made a backup", names, names)
    sh("kubectl", "exec", "statefulset/notes-postgres", "-c", "backup", "--", "sh", "/scripts/backup.sh", "now")
    name = [ln.split()[-1] for ln in sh("sh", "helm/restore.sh").splitlines() if "before-" in ln][0]
    check("the note is gone", p("DELETE", "/api/notes/1")[0] == 204)
    sh("sh", "helm/restore.sh", name)
    sh("kubectl", "rollout", "status", "deployment/notes-app", "--timeout", "120s")
    reach()
    there(p, file, "the backup brings it back")
    forward.kill()


def use_in_cluster(p):
    check("the page opens", b'<div id="root">' in p("GET", "/")[1])
    check("an account", p("POST", "/api/auth/register", {"name": "Dana", "email": "d@x.com", "password": "password1"})[0] == 201)
    file = p("POST", "/api/files?name=vee.png", PNG)[1]["file"]
    check("a note", p("POST", "/api/notes", {"title": "keep me", "picture": file})[0] == 201)
    return file


if __name__ == "__main__":
    {"docker": docker, "kubernetes": kubernetes}[sys.argv[1]]()
    print("ALL GOOD")
