"""vpp editor: puts the plugin that ships with V++ into Neovim or VS Code."""
import os
import shutil
import subprocess
from pathlib import Path

from .parser import VppError

HERE = Path(__file__).parent / "editors"
CODES = ("code", "code-insiders", "codium", "cursor", "windsurf")


LAZY = '''-- Loads the V++ plugin. Written by "vpp editor nvim". Change it as you like, it is not written again.
return {
  {
    dir = vim.fn.stdpath("data") .. "/site/pack/vpp/start/vpp",
    name = "vpp",
    lazy = false, -- it tells Neovim what a .vpp file is, so it has to be there from the start
    opts = {},
  },
  -- Icons for .vpp files, when you have one of these. "optional" means they are not installed for this.
  {
    "nvim-mini/mini.icons",
    optional = true,
    opts = function(_, opts)
      return vim.tbl_deep_extend("force", opts, require("vpp.icons").mini)
    end,
  },
  {
    "nvim-tree/nvim-web-devicons",
    optional = true,
    opts = function(_, opts)
      return vim.tbl_deep_extend("force", opts, { override_by_extension = require("vpp.icons").devicons })
    end,
  },
}
'''


def nvim_folder(kind):
    """Neovim's own "data" or "config" folder, the same way Neovim finds it."""
    app, home = os.environ.get("NVIM_APPNAME") or "nvim", Path.home()
    if os.name == "nt":
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData/Local")
        base = Path(os.environ.get(f"XDG_{kind.upper()}_HOME") or local)
        return base / (app + "-data" if kind == "data" else app)
    return Path(os.environ.get(f"XDG_{kind.upper()}_HOME") or home / {"data": ".local/share", "config": ".config"}[kind]) / app


def lazy():
    """LazyVim and other setups with lazy.nvim skip Neovim's own package folder, so they need a line that names the plugin."""
    config, data = nvim_folder("config"), nvim_folder("data")
    if not (data / "lazy" / "lazy.nvim").exists() and not (config / "lazy-lock.json").exists():
        return
    spec = config / "lua" / "plugins" / "vpp.lua"
    if spec.exists():
        print(f"lazy.nvim loads it through {spec}, which was there already.")
    elif spec.parent.is_dir():
        spec.write_text(LAZY, encoding="utf-8", newline="\n")
        print(f"You use lazy.nvim, so {spec} now loads it.")
    else:
        print("You use lazy.nvim. Add this to your list of plugins:\n\n"
              '  { dir = vim.fn.stdpath("data") .. "/site/pack/vpp/start/vpp", name = "vpp", lazy = false, opts = {} },\n')


def install(name):
    if name == "nvim":
        to = nvim_folder("data") / "site/pack/vpp/start/vpp"
        if to.exists() and not (to / "lua/vpp/init.lua").exists():
            raise VppError(f"{to} holds something else", hint="move it away, then try again")
        shutil.copytree(HERE / "nvim", to, dirs_exist_ok=True)
        print(f"Installed in {to}.")
        lazy()
        print("Restart Neovim and open a .vpp file.")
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
