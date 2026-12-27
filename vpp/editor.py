"""vpp editor: puts the plugin that ships with V++ into Neovim or VS Code."""
import os
import shutil
import subprocess
from pathlib import Path

from .parser import VppError

HERE = Path(__file__).parent / "editors"
CODES = ("code", "code-insiders", "codium", "cursor", "windsurf")


def nvim_folder():
    data = os.environ.get("XDG_DATA_HOME") or (os.environ.get("LOCALAPPDATA") if os.name == "nt" else None) or Path.home() / ".local/share"
    return Path(data) / ("nvim-data" if os.name == "nt" else "nvim") / "site/pack/vpp/start/vpp"


def install(name):
    if name == "nvim":
        to = nvim_folder()
        if to.exists() and not (to / "lua/vpp/init.lua").exists():
            raise VppError(f"{to} holds something else", hint="move it away, then try again")
        shutil.copytree(HERE / "nvim", to, dirs_exist_ok=True)
        print(f"Installed in {to}. Restart Neovim and open a .vpp file.")
        return
    names = CODES if name == "vscode" else (name,)
    exe = next((p for p in map(shutil.which, names) if p), None)
    vsix = HERE / "vpp.vsix"
    if not exe:
        raise VppError("the 'code' command is not on your PATH",
                       hint=f"in VS Code, open the Extensions view, choose 'Install from VSIX' in its menu, and pick {vsix}")
    if subprocess.run([exe, "--install-extension", str(vsix), "--force"]).returncode:
        raise VppError("the editor could not install the extension")
    print("Installed. Reload the window and open a .vpp file.")
