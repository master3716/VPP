"""vpp run: starts what a script made, with the database and queue it needs."""
import functools
import http.server
import os
import shutil
import subprocess
from pathlib import Path

from .parser import VppError

PG_PORT, MQ_PORT = 55432, 55672  # away from the usual ports, so a database you already run is left alone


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


def services(app, folder, env):
    """Fills in the addresses the server needs. Returns the names of services that Docker started."""
    need = {"postgres": ("DATABASE_URL", f"postgres://app:local-only@localhost:{PG_PORT}/app")} if app.pg else {}
    if app.mq:
        need["rabbitmq"] = ("RABBITMQ_URL", f"amqp://app:local-only@localhost:{MQ_PORT}/%2f")
    missing = [n for n, (var, _) in need.items() if not env.get(var)]
    if not missing:
        return []
    names = " and ".join({"postgres": "PostgreSQL", "rabbitmq": "RabbitMQ"}[n] for n in missing)
    variables = " and ".join(need[n][0] for n in missing)
    docker = shutil.which("docker")
    if not docker or subprocess.run([docker, "info"], capture_output=True).returncode:
        raise VppError(f"this app needs {names}, and Docker is not running",
                       hint=f"start Docker, or set {variables} to the address of your own")
    print(f"Starting {names}…", flush=True)
    if subprocess.run([docker, "compose", "up", "--detach", "--wait", *missing], cwd=folder).returncode:
        raise VppError(f"Docker could not start {names}")
    for n in missing:
        env[need[n][0]] = need[n][1]
    return missing


def server(app, folder, port):
    env = dict(os.environ)
    started = services(app, folder, env)
    env["PORT"] = str(port or env.get("PORT") or app.port)
    env["WEB_DIR"] = str((Path(folder) / "web" / "dist").resolve())
    print(f"Open http://localhost:{env['PORT']} (press Ctrl+C to stop)", flush=True)
    try:
        return wait([str(exe(folder, "backend", "server").resolve())], cwd=folder, env=env)
    finally:
        if started:
            print("Stopping " + " and ".join(started) + ". Your data is kept.", flush=True)
            subprocess.run([shutil.which("docker"), "compose", "stop", *started], cwd=folder, capture_output=True)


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
    if (target or can[0]) == "tui":
        return wait([str(exe(folder, "tui", "tui").resolve())])
    return server(app, folder, port) if "backend" in t else website(folder, port)
