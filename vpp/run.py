"""vpp run: starts what a script made, with the database and queue it needs."""
import functools
import http.server
import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path

from . import broker, deps, pg
from .parser import VppError

PG_PORT = 55432  # away from the usual port, so a database you already run is left alone


def exe(folder, part, name):
    p = Path(folder) / part / "target" / "release" / name
    return p.with_suffix(".exe") if p.with_suffix(".exe").exists() else p


def wait(cmd, **kw):
    """Runs until it ends or the user presses Ctrl+C, and lets it shut down in peace."""
    p = subprocess.Popen(cmd, **kw)
    try:
        return p.wait()
    except KeyboardInterrupt:  # from the keyboard, the program got the same Ctrl+C
        try:
            return p.wait(timeout=5)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            p.terminate()
            return p.wait()


def docker_works():
    d = shutil.which("docker")
    return bool(d) and subprocess.run([d, "info"], capture_output=True).returncode == 0


def docker_data(folder):
    """Whether an earlier version of V++ kept this app's data in Docker."""
    name = re.sub(r"[^a-z0-9_-]", "", Path(folder).resolve().name.lower()).lstrip("_-")
    return subprocess.run([shutil.which("docker"), "volume", "inspect", f"{name}_postgres"], capture_output=True).returncode == 0


def services(app, folder, env):
    """Starts what the server needs and fills in the addresses. Returns what to do at the end."""
    stops, docker = [], []
    if app.pg and not env.get("DATABASE_URL"):
        ours = pg.exists(folder)
        if not ours and docker_works() and docker_data(folder):
            docker.append("postgres")  # keep using the data that is there
        else:
            programs = deps.postgres()
            if programs:
                if not ours and shutil.which("docker") and not docker_works():
                    print("This starts an empty database. If you have data from an older V++ in Docker, press Ctrl+C, start Docker and run this again.", flush=True)
                print("Starting PostgreSQL…", flush=True)
                env["DATABASE_URL"], stop = pg.start(programs, folder)
                if stop:
                    stops.append(stop)
            elif docker_works():
                docker.append("postgres")
            else:
                raise VppError("this app needs PostgreSQL, and there is no ready-made one for this system",
                               hint="start Docker, or set DATABASE_URL to the address of your own")
    try:
        if app.mq and not env.get("RABBITMQ_URL"):
            env["RABBITMQ_URL"], queue = broker.start(pg.place(folder) / "queues.json")
            stops.insert(0, queue.stop)
        if docker:
            print("Starting PostgreSQL in Docker…", flush=True)
            exe = shutil.which("docker")
            if subprocess.run([exe, "compose", "up", "--detach", "--wait", *docker], cwd=folder).returncode:
                raise VppError("Docker could not start PostgreSQL")
            stops.append(lambda: subprocess.run([exe, "compose", "stop", *docker], cwd=folder, capture_output=True))
            env["DATABASE_URL"] = f"postgres://app:local-only@localhost:{PG_PORT}/app"
    except BaseException:
        finish(stops)
        raise
    return stops


def finish(stops):
    for stop in stops:
        stop()


def data(app, folder, delete, ask):
    """Shows what the next start changes in the database, and what is stored but not used any more."""
    env = dict(os.environ, RUST_LOG="error")
    stops = services(app, folder, env)
    program = str(exe(folder, "backend", "server").resolve())
    try:
        r = subprocess.run([program, "data"], cwd=folder, env=env, stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        if r.returncode:
            return r.returncode
        lines = [ln.split(": ", 1) for ln in r.stdout.splitlines() if ": " in ln]
        change, unused = ([x for k, x in lines if k == kind] for kind in ("change", "unused"))
        print("The next start changes:\n" + "\n".join("  " + x for x in change) if change else "The database fits the script.")
        if unused:
            print("Kept, but not used by the script:\n" + "\n".join("  " + x for x in unused))
        if not delete:
            if unused:
                print("Delete it for good with: vpp data --delete-unused")
            return 0
        if not unused:
            print("There is nothing to delete.")
            return 0
        if not ask("This deletes the unused data above for good. Type delete to go on: "):
            print("Nothing was deleted.")
            return 1
        r = subprocess.run([program, "data", "delete"], cwd=folder, env=env, stdout=subprocess.DEVNULL)
        print("Deleted." if not r.returncode else "Nothing was deleted.")
        return r.returncode
    finally:
        finish(stops)


def server(app, folder, port):
    env = dict(os.environ)
    stops = services(app, folder, env)
    env["PORT"] = str(port or env.get("PORT") or app.port)
    env.setdefault("APP_URL", f"http://localhost:{env['PORT']}")
    env.setdefault("MAIL_PRINT", "1")
    env["WEB_DIR"] = str((Path(folder) / "web" / "dist").resolve())
    print(f"Open http://localhost:{env['PORT']} (press Ctrl+C to stop)", flush=True)
    try:
        return wait([str(exe(folder, "backend", "server").resolve())], cwd=folder, env=env)
    finally:
        if stops:
            print("Stopping the database. Your data is kept.", flush=True)
            finish(stops)


def together(app, folder, port):
    """The terminal app with its server, both on this computer. The server's log goes to a file, because the screen is taken."""
    env = dict(os.environ)
    stops = services(app, folder, env)
    env["PORT"] = str(port or env.get("PORT") or app.port)
    env.setdefault("APP_URL", f"http://localhost:{env['PORT']}")
    env.setdefault("MAIL_PRINT", "1")
    env["WEB_DIR"] = str((Path(folder) / "web" / "dist").resolve())
    log = Path(folder) / "server.log"
    try:
        with open(log, "wb") as f:
            s = subprocess.Popen([str(exe(folder, "backend", "server").resolve())], cwd=folder, env=env, stdout=f, stderr=subprocess.STDOUT)
        for _ in range(100):
            with socket.socket() as t:
                if s.poll() is not None or t.connect_ex(("127.0.0.1", int(env["PORT"]))) == 0:
                    break
            time.sleep(.1)
        if s.poll() is not None:
            raise VppError("the server stopped:\n" + log.read_text(encoding="utf-8", errors="replace")[-1500:])
        try:
            return wait([str(exe(folder, "tui", "tui").resolve())], env={**os.environ, "VPP_SERVER": env["APP_URL"]})
        finally:
            s.terminate()
            s.wait(10)
            print(f"The website of this app was at {env['APP_URL']}, and its log is in {log}")
    finally:
        finish(stops)


def website(folder, port):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(Path(folder) / "web" / "dist"))
    try:
        s = http.server.ThreadingHTTPServer(("127.0.0.1", port or 8080), handler)
    except OSError:
        raise VppError(f"port {port or 8080} is in use", hint="choose another one with --port")
    print(f"Open http://localhost:{s.server_port} (press Ctrl+C to stop)", flush=True)
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def run(app, folder, target=None, port=None):
    t = app.prog.targets
    can = [x for x, there in (("web", "backend" in t or "web-ui" in t), ("tui", "tui" in t)) if there]
    if not can:
        raise VppError("a Helm chart runs in Kubernetes, not here", hint=f"install it with {Path(folder) / 'helm' / 'install.sh'}")
    if target and target not in can:
        raise VppError(f"this script has no {target} part", hint="it has " + " and ".join(can))
    if len(can) > 1 and not target:
        raise VppError("this script makes a web app and a terminal app", hint="add --only web or --only tui")
    if (target or can[0]) == "tui" and app.one(app.block("tui"), "server"):
        return together(app, folder, port)
    if (target or can[0]) == "tui":
        return wait([str(exe(folder, "tui", "tui").resolve())])
    return server(app, folder, port) if "backend" in t else website(folder, port)
