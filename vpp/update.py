"""vpp update: replaces the installed program with the newest one."""
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from . import __version__, editor
from .parser import VppError

REPO = "https://github.com/master3716/VPP"
SITE = "https://master3716.github.io/VPP"


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=30) as f:
            return f.url, f.read()
    except OSError as e:
        raise VppError(f"could not reach {url}: {e}", hint="check your internet connection, then try again")


def newest():
    where, _ = get(REPO + "/releases/latest")  # GitHub sends this address on to the newest release
    m = re.search(r"/tag/v([\d.]+)$", where)
    if not m:
        raise VppError("could not find the newest version", hint=f"look at {REPO}/releases")
    return m[1]


def order(version):
    return [int(x) for x in version.split(".")]


def has_nvim():
    return (editor.nvim_folder("data") / "site/pack/vpp/start/vpp/lua/vpp/init.lua").exists()


def main(to=None):
    if to and not re.fullmatch(r"v?\d+\.\d+\.\d+", to):
        raise VppError(f"{to!r} is not a version", hint="write it like 0.2.0")
    want = to.lstrip("v") if to else newest()
    if want == __version__ or (not to and order(want) < order(__version__)):
        print(f"You have the newest version, {__version__}." if not to else f"You have version {want} already.")
        return
    if not getattr(sys, "frozen", False):
        print(f"Version {want} is out, and you have {__version__}. You installed V++ with Python, so update it there:\n")
        print("  pipx upgrade vpp-lang" if "pipx" in Path(sys.prefix).parts else f"  pip install --upgrade git+{REPO}")
        print("\nThen run 'vpp editor nvim' again if you use Neovim." if has_nvim() else "", end="\n" if has_nvim() else "")
        return
    program = Path(sys.executable).resolve()
    if program.parent.name != "bin":
        raise VppError(f"{program} was not put there by the installer", hint=f"install the newest version from {REPO}/releases")
    print(f"Updating V++ from {__version__} to {want}.", flush=True)
    env = {**os.environ, "VPP_VERSION": want, "VPP_HOME": str(program.parent.parent), "VPP_NO_PATH": "1"}
    windows = os.name == "nt"
    script = Path(tempfile.mkdtemp(prefix="vpp-update-")) / ("install.ps1" if windows else "install.sh")
    script.write_bytes(get(f"{SITE}/{script.name}")[1])
    env.update(VPP_SCRIPT=str(script), VPP_PROGRAM=str(program), VPP_NVIM="1" if has_nvim() else "")
    if windows:  # Windows cannot replace a program that runs, so PowerShell takes over once this one has ended
        steps = (f"Wait-Process -Id {os.getpid()} -ErrorAction SilentlyContinue; Get-Content -Raw $env:VPP_SCRIPT | Invoke-Expression; "
                 "if ($env:VPP_NVIM) { & $env:VPP_PROGRAM editor nvim }")
        subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", steps], env=env)
        return
    os.execve("/bin/sh", ["sh", "-c", 'sh "$VPP_SCRIPT" && { [ -z "$VPP_NVIM" ] || "$VPP_PROGRAM" editor nvim; }'], env)
