"""parse -> resolve -> lock -> generate -> check."""
import hashlib
import json
import re
import subprocess
from pathlib import Path

from . import backend, deploy, deps, helm, host, resolve, tui, web
from .app import App
from .parser import PLAN, VppError, parse_file
from .plan import is_plan

MAP = ".vpp-map.json"


def lock_path(src):
    return Path(str(src) + ".lock")


def load(src, ask=None, pending_ok=False):
    src = Path(src)
    prog = parse_file(src)
    if is_plan(prog):
        raise VppError(f"{src.name} is a plan, and this command is for ready-made apps", prog.targets[next(t for t in PLAN if t in prog.targets)][0], "for a plan there are vpp plan, vpp build, vpp check and vpp run")
    app = App(prog)
    lock = resolve.Lock(lock_path(src))
    app.values, app.pending = resolve.resolve(app.requests, lock, ask, pending_ok)
    app.lock = lock
    return app


def generate(app):
    """Fills app.out. Same script and same lockfile in, same bytes out."""
    t = app.prog.targets
    if "backend" in t:
        backend.generate(app)
    if "web-ui" in t:
        web.Web(app).generate()
    if "backend" in t or "web-ui" in t:
        deploy.generate(app)
    if "helm" in t:
        helm.generate(app)
    if "host" in t:
        host.generate(app)
    if "tui" in t:
        tui.generate(app)
    loose = app.out.unjustified()
    if loose:
        raise VppError(f"compiler bug: generated code that no script line asked for: {loose[:3]}")
    return app.out


def digest(out):
    h = hashlib.sha256()
    for p in sorted(out.files):
        h.update(p.encode() + b"\0" + out.files[p].text().encode() + b"\0")
    return h.hexdigest()


def write(out, folder):
    folder = Path(folder)
    (folder / "vpp-passed.json").unlink(missing_ok=True)  # new code has to pass again
    m = folder / MAP
    if m.exists():
        for old in json.loads(m.read_text(encoding="utf-8")):
            if old not in out.files:
                (folder / old).unlink(missing_ok=True)
    elif folder.exists() and any(folder.iterdir()):
        raise VppError(f"{folder} already holds other files", hint="choose an empty folder with --out")
    for p, f in out.files.items():
        t = folder / p
        text = f.text()
        t.parent.mkdir(parents=True, exist_ok=True)
        if not t.exists() or t.read_text(encoding="utf-8") != text:  # unchanged files keep builds fast
            t.write_text(text, encoding="utf-8", newline="\n")
        if p.endswith(".sh"):
            t.chmod(0o755)
    m.write_text(json.dumps(out.source_map(), indent=1) + "\n", encoding="utf-8", newline="\n")


class NotCompiled(VppError):
    """by_ai holds (script line, message) for each mistake that is in code the AI wrote."""

    def __init__(self, msg, by_ai):
        self.by_ai = by_ai
        super().__init__(msg)


def by_ai(out, path, line, message):
    f = out.files.get(path)
    return [(f.lines[line - 1][1][0], message)] if f and 1 <= line <= len(f.lines) and f.lines[line - 1][2] == "written by the AI" else []


def source_of(out, path, line):
    f = out.files.get(path)
    if f and 1 <= line <= len(f.lines):
        return f.lines[line - 1][1]
    return []


def cargo(app, folder, part):
    exe = deps.rust()
    r = subprocess.run([exe, "build", "--release", "--locked", "--message-format=json"], cwd=Path(folder) / part,
                       stdout=subprocess.PIPE, text=True, encoding="utf-8")
    if r.returncode == 0:
        return
    msgs, ai = [], []
    for ln in r.stdout.splitlines():
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        m = d.get("message") or {}
        if d.get("reason") != "compiler-message" or m.get("level") != "error":
            continue
        if not m.get("spans") and not m["message"].startswith("aborting due to"):  # about a tool, not about the code
            more = "\n".join(c["message"] for c in m.get("children", []) if "undefined" in c["message"] or "error" in c["message"].lower())
            msgs.append(m["message"][:600] + (f"\n    …{more[-1500:]}" if more else ""))
        if m.get("spans"):
            sp = next((s for s in m["spans"] if s["is_primary"]), m["spans"][0])
            path = f"{part}/{sp['file_name']}".replace("\\", "/")
            where = source_of(app.out, path, sp["line_start"])
            ai += by_ai(app.out, path, sp["line_start"], m["message"] + "".join(f" ({s['label']})" for s in m["spans"] if s.get("label"))[:300])
            msgs.append(f"{where[0] if where else '?'}: {m['message']}\n    in {path}:{sp['line_start']}")
    raise NotCompiled("the generated Rust did not compile\n  " + "\n  ".join(msgs[:8] or ["see the messages above"]), ai)


def npm(app, folder):
    exe = deps.npm()
    cwd = Path(folder) / "web"
    stamp, want = cwd / "node_modules" / ".vpp-installed", app.out.files["web/package-lock.json"].text()
    if not stamp.exists() or stamp.read_text(encoding="utf-8") != want:
        if subprocess.run([*exe, "ci", "--no-audit", "--no-fund", "--ignore-scripts"], cwd=cwd).returncode:
            raise VppError("npm could not install the frontend libraries")
        stamp.write_text(want, encoding="utf-8", newline="\n")
    r = subprocess.run([*exe, "run", "build"], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                       encoding="utf-8")
    if r.returncode:
        msgs, ai = [], []
        for m in re.finditer(r"(src/\S+?)[(:](\d+)[,:]\d+\)?[^:]*: (.+)", r.stdout):
            where = source_of(app.out, "web/" + m[1], int(m[2]))
            ai += by_ai(app.out, "web/" + m[1], int(m[2]), m[3])
            msgs.append(f"{where[0] if where else '?'}: {m[3]}\n    in web/{m[1]}:{m[2]}")
        raise NotCompiled("the generated TypeScript did not compile\n  " + "\n  ".join(msgs[:8] or [r.stdout[-1500:]]), ai)


def single_file(folder):
    """Folds a built static site into one HTML file."""
    dist = Path(folder) / "web" / "dist"
    html = (dist / "index.html").read_text(encoding="utf-8")

    def css(m):
        return "<style>" + (dist / m[1]).read_text(encoding="utf-8").replace("</style", "<\\/style") + "</style>"

    def script(m):
        return '<script type="module">' + (dist / m[1]).read_text(encoding="utf-8").replace("</script", "<\\/script") + "</script>"
    html = re.sub(r'<link rel="stylesheet"[^>]*href="\./([^"]+)"[^>]*>', css, html)
    scripts = re.findall(r'<script type="module"[^>]*src="\./[^"]+"></script>', html)
    for s in scripts:  # the page's own markup has to exist before the script runs
        html = html.replace(s, "")
        body = re.sub(r'<script type="module"[^>]*src="\./([^"]+)"></script>', script, s)
        html = html.replace("</body>", body + "\n</body>")
    out = dist / "site.html"
    out.write_text(html, encoding="utf-8", newline="\n")
    return out


def build(app, folder):
    done = []
    if "web-ui" in app.prog.targets:
        npm(app, folder)
        if "backend" not in app.prog.targets:
            done.append(("website", single_file(folder)))
        else:
            done.append(("web pages", Path(folder) / "web" / "dist"))
    for t, part, exe, what in (("backend", "backend", "server", "server"), ("tui", "tui", "tui", "terminal app")):
        if t in app.prog.targets:
            cargo(app, folder, part)
            b = Path(folder) / part / "target" / "release" / exe
            done.append((what, b.with_suffix(".exe") if b.with_suffix(".exe").exists() else b))
    if "helm" in app.prog.targets:
        done.append(("Helm chart", Path(folder) / "helm"))
    if "host" in app.prog.targets:
        done.append(("put it online", Path(folder) / "host" / "start.sh"))
    return done
