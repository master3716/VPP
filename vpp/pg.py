"""A PostgreSQL of V++'s own for 'vpp run'. It needs no Docker and no admin rights, and each project has its own data."""
import hashlib
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path

from . import deps
from .parser import VppError

PORT = 55432  # away from the usual port, so a database you already run is left alone
WINDOWS = os.name == "nt"
# In its own session, so that Ctrl+C reaches the app first and the database can end in order afterwards.
ALONE = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if WINDOWS else {"start_new_session": True}


def place(folder):
    """Where a project's data is. It is outside of the project, because build folders get deleted and synced."""
    p = Path(folder).resolve()
    name = re.sub(r"[^\w-]", "-", p.name)
    return deps.home() / "data" / f"{name}-{hashlib.sha256(os.path.normcase(str(p)).encode()).hexdigest()[:8]}"


def exists(folder):
    return (place(folder) / "postgres17" / "PG_VERSION").exists()


def _run(cmd, **kw):
    """Its output goes to a file: the database would keep a pipe open for as long as it runs."""
    with tempfile.TemporaryFile() as f:
        code = subprocess.run([str(x) for x in cmd], stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, **ALONE, **kw).returncode
        f.seek(0)
        return code, f.read().decode("utf-8", "replace").strip()


def free_port():
    for port in (PORT, 0):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise VppError("no port is free for PostgreSQL")


def start(programs, folder):
    """Returns (address, stop). stop is None when the database ran already."""
    if not WINDOWS and os.geteuid() == 0:
        raise VppError("PostgreSQL does not run as root", hint="run vpp as a normal user, or set DATABASE_URL to the address of your own")
    ctl, home = Path(programs) / ("pg_ctl.exe" if WINDOWS else "pg_ctl"), place(folder)
    data, secret, log = home / "postgres17", home / "password", home / "postgres.log"
    home.mkdir(parents=True, exist_ok=True)
    if not (data / "PG_VERSION").exists():
        shutil.rmtree(data, ignore_errors=True)
        fd = os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(24))
        new = home / "new"  # it only gets its name when it is complete
        shutil.rmtree(new, ignore_errors=True)
        code, said = _run([Path(programs) / ("initdb.exe" if WINDOWS else "initdb"), "-D", new, "-U", "app", "-A", "scram-sha-256", f"--pwfile={secret}",
                           "-E", "UTF8", "--locale=C", "--locale-provider=icu", "--icu-locale=en-US"])
        if code:
            raise VppError(f"could not make a database in {home}:\n{said[-800:]}")
        os.replace(new, data)
    password = secret.read_text().strip()

    def address(port):
        return f"postgres://app:{password}@127.0.0.1:{port}/postgres"
    if _run([ctl, "status", "-D", data])[0] == 0:  # from another terminal, or one that was closed
        return address(int((data / "postmaster.pid").read_text(errors="replace").split("\n")[3])), None
    port = free_port()
    options = f"-p {port} -c listen_addresses=127.0.0.1" + ("" if WINDOWS else " -c unix_socket_directories=''")
    code, said = _run([ctl, "start", "-w", "-t", "60", "-D", data, "-l", log, "-o", options])
    if code:
        tail = log.read_text(encoding="utf-8", errors="replace")[-800:] if log.exists() else said
        raise VppError(f"PostgreSQL did not start:\n{tail}", hint=f"the whole log is in {log}")
    return address(port), lambda: _run([ctl, "stop", "-D", data, "-m", "fast", "-w", "-t", "30"])
