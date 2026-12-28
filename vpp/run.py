"""vpp run: starts what a script made, with the database and queue it needs."""
import functools
import http.server
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import deps, pg, pick
from .parser import VppError

NAMES = {"postgres": "PostgreSQL", "rabbitmq": "RabbitMQ"}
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


def docker_works():
    d = shutil.which("docker")
    return bool(d) and subprocess.run([d, "info"], capture_output=True).returncode == 0


def docker_data(folder):
    """Whether an earlier version of V++ kept this app's data in Docker."""
    name = re.sub(r"[^a-z0-9_-]", "", Path(folder).resolve().name.lower()).lstrip("_-")
    return subprocess.run([shutil.which("docker"), "volume", "inspect", f"{name}_postgres"], capture_output=True).returncode == 0


def start_docker():
    """Docker is only needed for RabbitMQ. Starts it when it is installed, or offers to install it."""
    if docker_works():
        return
    if deps.WINDOWS:
        how = ["winget", "install", "--exact", "--id", "Docker.DockerDesktop", "--accept-package-agreements", "--accept-source-agreements"]
    else:
        how = ["brew", "install", "--cask", "docker"] if sys.platform == "darwin" else None
    if not shutil.which("docker"):
        said = VppError("this app needs RabbitMQ, which runs in Docker, and Docker is not installed",
                        hint="install Docker from https://docs.docker.com/get-docker, or set RABBITMQ_URL to the address of your own")
        if not how or not shutil.which(how[0]) or not pick.interactive() or os.environ.get("VPP_NO_INSTALL"):
            raise said
        print("This app needs RabbitMQ, which runs in Docker. Installing Docker asks for admin rights.")
        if not pick.choose("Install Docker now?", ["Yes", "No"]).startswith("Yes"):
            raise said
        if subprocess.run(how).returncode:
            raise VppError("Docker could not be installed", hint="get it from https://docs.docker.com/get-docker")
        raise VppError("Docker is installed, and has to be opened once", hint="open Docker Desktop, finish its setup, then run this again in a new terminal")
    print("Starting Docker, for RabbitMQ…", flush=True)
    if deps.WINDOWS or sys.platform == "darwin":
        subprocess.run([shutil.which("docker"), "desktop", "start"], capture_output=True)
        for _ in range(60):
            if docker_works():
                return
            time.sleep(2)
    raise VppError("this app needs RabbitMQ, which runs in Docker, and Docker did not start", hint="start Docker, or set RABBITMQ_URL to the address of your own")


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
            start_docker()
            docker.append("rabbitmq")
        if docker:
            print("Starting " + " and ".join(NAMES[n] for n in docker) + " in Docker…", flush=True)
            exe = shutil.which("docker")
            if subprocess.run([exe, "compose", "up", "--detach", "--wait", *docker], cwd=folder).returncode:
                raise VppError("Docker could not start " + " and ".join(NAMES[n] for n in docker))
            stops.append(lambda: subprocess.run([exe, "compose", "stop", *docker], cwd=folder, capture_output=True))
            for n in docker:
                env.update([{"postgres": ("DATABASE_URL", f"postgres://app:local-only@localhost:{PG_PORT}/app"),
                             "rabbitmq": ("RABBITMQ_URL", f"amqp://app:local-only@localhost:{MQ_PORT}/%2f")}[n]])
    except BaseException:
        finish(stops)
        raise
    return stops


def finish(stops):
    for stop in stops:
        stop()


def server(app, folder, port):
    env = dict(os.environ)
    stops = services(app, folder, env)
    env["PORT"] = str(port or env.get("PORT") or app.port)
    env["WEB_DIR"] = str((Path(folder) / "web" / "dist").resolve())
    print(f"Open http://localhost:{env['PORT']} (press Ctrl+C to stop)", flush=True)
    try:
        return wait([str(exe(folder, "backend", "server").resolve())], cwd=folder, env=env)
    finally:
        if stops:
            print("Stopping the database. Your data is kept.", flush=True)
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
    if (target or can[0]) == "tui":
        return wait([str(exe(folder, "tui", "tui").resolve())])
    return server(app, folder, port) if "backend" in t else website(folder, port)
