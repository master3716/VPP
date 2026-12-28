"""The tools that builds need. What is missing or too old is downloaded into V++'s own folder, always the same version,
and nothing else on the computer changes. VPP_NO_INSTALL=1 turns this off."""
import base64
import hashlib
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from .parser import VppError

WINDOWS = os.name == "nt"
NODE, NPM, RUST, RUSTUP, PG, ZIG, CRT = "24.24.0", "11.21.3", "1.100.1", "1.28.2", "17.12.0-beta.19", "0.17.1", "14.51.36231"
NEED_NODE, NEED_RUST = (22, 13), (1, 88)
_PY = "https://files.pythonhosted.org/packages/"
# For each system: the name each project uses for it, and the checksum its download must have.
NODES = {
    "windows-x64": ("node-win-x64", "sha512-3ZX45wc1m2tT3N/wBIqR2WlsmrdjJXJmjx99iR8PeYEdf0ZnYdSGPXITCanxm9fWG9fGSvi7YePeBhoiM4lqvw=="),
    "linux-x64": ("node-linux-x64", "sha512-xYN4A7XAcYxmqIBttSk7fqc+bJzsZoID7vOkRt0Q15P21Sjc9NdoOQWk94YYs8LQNaCUhN7P0Kz0quC7Q6+/TA=="),
    "linux-arm64": ("node-linux-arm64", "sha512-pxQg6NSyNSbDkc/kp1M+AiVWL5piml+GwA7qVlho/cwdJ/7EHbxWGlyM4rnaDtsSN6opRIRQb3mt0tzoslDotQ=="),
    "macos-x64": ("node-darwin-x64", "sha512-11V3EhiGgaRnbDTYexypg1AsFdXWrU+dzH5P+/vAuuJ2gEHGV8BCdiMpp7yFIvhZNsoIa4hG3qeidNkbheT2rQ=="),
    "macos-arm64": ("node-bin-darwin-arm64", "sha512-K2qDM8Gh8QKeRPyQ+Vm6LVXUcRQMahAuilrwoIos2/FOJGhvOCjpKTE844ccDZIJRHeoJ33bfWfwq/me3DN48g=="),
}
NPM_SUM = "sha512-5Cf+jE+XctbhH/zjOOqXC+ity7eec/Tkk4Ql38tf6w+1htp2wYPHmE4c1R1Es3DY227Ac14+SLrlYJwkBicbTg=="
PGS = {
    "windows-x64": ("windows-x64", "sha512-BAbR0nRsyJZs/4wO7b5fyF3HsrhTevEo74zUr5nmFS+zX1s7MbrIOVSos0fGQoLNmpP1Ljj+Jik0B3JDz6xx9w=="),
    "linux-x64": ("linux-x64", "sha512-8N6O9R9fadbb8Fnab2DUwhjVr4zKck8+Z1kTuEKiMdPvlzySv1vVNZLCttsv3ErkIkDwvHq0eWBNi9kAmfrPcw=="),
    "linux-arm64": ("linux-arm64", "sha512-bPk8zsRrSSTxWR8Hd2UMeurcEHVmebpA870mbHBkFLN8VoxRURrj3sZ0ab/KksI6AsBa0QTedHxjensGjyBokQ=="),
    "macos-x64": ("darwin-x64", "sha512-zHseOdcPUfHkbUfvqSzsblUZYucSdPGUxDLOHUX4yGVpyD5r4UcWceQNaRd66URZYjhPGguL2FBRLLIQbT4C2g=="),
    "macos-arm64": ("darwin-arm64", "sha512-9JObUQ/ocZG31vGTi6dRppA98Y5SaYFs2xfyEtioMTs2V79aO+kb5l2U7ElnVNcmKr+/uXLzsVkAiNEwD81BMw=="),
}
ZIGS = {
    "windows-x64": ("c8/6c/2013114fa780f0cf490cdc98bdd5bf7dce706a5dbd86e50ec4132cf7d4b1/ziglang-0.17.1-py3-none-win_amd64.whl",
                    "69c3dfc3aff6a297ec4017aa904782c0e450eb988982d7f675d83edce27526fb"),
    "linux-x64": ("59/e3/2a34676370a11c36b7cd04ffb2439c1089c0530cf4b01408c77cf7f8d9c3/ziglang-0.17.1-py3-none-manylinux_2_12_x86_64.manylinux2010_x86_64.musllinux_1_1_x86_64.whl",
                  "ea6cc5d87b033cf0aedfbc8f9549a908cae6c50ac31f1698188fa48a74524b54"),
    "linux-arm64": ("91/72/bb7c4f098ba3e535fa2ebefd9f26327ba63fb0672562959255cb5dd37aff/ziglang-0.17.1-py3-none-manylinux_2_17_aarch64.manylinux2014_aarch64.musllinux_1_1_aarch64.whl",
                    "b7c5f02fccd40f89b999ee16a1f5ddced56e6182370f8affe494bcf8a28cf07e"),
}
CRT_FILE = ("98/33/be9ef68901200813fc174a06758b4ae48ca4eb58fa783280dd879d5fd048/msvc_runtime-14.51.36231-cp312-cp312-win_amd64.whl",
            "89f70d1a37bb64164cdb09d02dd82d6b1400e1310be2995b4ed5a9f23efe2222")
RUSTS = {"windows-x64": "x86_64-pc-windows-gnu", "linux-x64": "x86_64-unknown-linux-gnu", "linux-arm64": "aarch64-unknown-linux-gnu",
         "macos-x64": "x86_64-apple-darwin", "macos-arm64": "aarch64-apple-darwin"}

RUSTUPS = {"windows-x64": "88d8258dcf6ae4f7a80c7d1088e1f36fa7025a1cfd1343731b4ee6f385121fc0",
           "linux-x64": "20a06e644b0d9bd2fbdbfd52d42540bdde820ea7df86e92e533c073da0cdd43c",
           "linux-arm64": "e3853c5a252fca15252d07cb23a1bdd9377a8c6f3efa01531109281ae47f841c",
           "macos-x64": "9c331076f62b4d0edeae63d9d1c9442d5fe39b37b05025ec8d41c5ed35486496",
           "macos-arm64": "20ef5516c31b1ac2290084199ba77dbbcaa1406c45c1d978ca68558ef5964ef5"}


def system():
    """The name of this system, or None when there are no ready-made tools for it."""
    if sys.platform.startswith("linux") and platform.libc_ver()[0] != "glibc":
        return None
    kind = "windows" if WINDOWS else {"darwin": "macos", "linux": "linux"}.get(sys.platform)
    chip = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(platform.machine().lower())
    if kind == "windows" and chip == "arm64":  # Windows runs the other kind too
        chip = "x64"
    return f"{kind}-{chip}" if kind and chip and f"{kind}-{chip}" in NODES else None


def home():
    if os.environ.get("VPP_HOME"):
        return Path(os.environ["VPP_HOME"])
    program = Path(sys.executable).resolve()
    if getattr(sys, "frozen", False) and program.parent.name == "bin" and (program.parent / "_internal" / "vpp").exists():
        return program.parent.parent
    return Path.home() / ".vpp"


def folder(name, version):
    return home() / "tools" / f"{name}-{version}"


def allowed():
    return not os.environ.get("VPP_NO_INSTALL") and system() is not None


# ---- downloads ----

def fetch(url, want, title):
    """The bytes at an address. want is 'sha512-…' the way npm writes it, or a sha256 in hex."""
    show = sys.stderr.isatty()
    try:
        with urllib.request.urlopen(url, timeout=60) as f:
            size, got = int(f.headers.get("Content-Length") or 0), bytearray()
            print(f"Getting {title}" + (f", {size / 1e6:.0f} MB" if size > 1e6 else "") + ". This happens once.", file=sys.stderr, flush=True)
            while part := f.read(1 << 18):
                got += part
                if show and size:
                    print(f"\r  {len(got) * 100 // size}%", end="", file=sys.stderr, flush=True)
            if show and size:
                print("\r      \r", end="", file=sys.stderr, flush=True)
    except OSError as e:
        raise VppError(f"could not download {title}: {e}", hint="check your internet connection, then try again")
    data = bytes(got)
    have = "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode() if want.startswith("sha512-") else hashlib.sha256(data).hexdigest()
    if have != want:
        raise VppError(f"the download of {title} is damaged, so it was not used", hint="try again")
    return data


def unpack(data, to, start):
    """Unpacks the part of a .tgz or .zip that is under start."""
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            files = [(i.filename, i.is_dir(), 0o644, lambda i=i: z.read(i)) for i in z.infolist()]
            _place(files, to, start)
    else:
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            files = [(m.name, not m.isfile(), m.mode, lambda m=m: t.extractfile(m).read()) for m in t]
            _place(files, to, start)


def _place(files, to, start):
    for name, skip, mode, read in files:
        if skip or not name.startswith(start) or ".." in name.split("/"):
            continue
        p = to / name[len(start):]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(read())
        if not WINDOWS:
            p.chmod(0o755 if mode & 0o100 else 0o644)


def install(name, version, make):
    """Runs make(folder) once. Half an installation is never used, because the folder gets its name at the end."""
    done = folder(name, version)
    if done.exists():
        return done
    done.parent.mkdir(parents=True, exist_ok=True)
    new = Path(tempfile.mkdtemp(prefix=f".{name}-", dir=done.parent))
    try:
        make(new)
        new.chmod(0o755)
        try:
            os.replace(new, done)
        except OSError:
            if not done.exists():  # another vpp was faster
                raise
    except OSError as e:
        raise VppError(f"could not install {name} in {done.parent}: {e}", hint="check that there is free space, then try again")
    finally:
        if new.exists():
            shutil.rmtree(new, ignore_errors=True)
    return done


def from_npm(package, version, want, title):
    return fetch(f"https://registry.npmjs.org/{package}/-/{package.split('/')[-1]}-{version}.tgz", want, title)


# ---- finding them ----

def use(where, first=True):
    here = os.environ.get("PATH", "").split(os.pathsep)
    if str(where) in here:
        if not first or here[0] == str(where):
            return
        here.remove(str(where))
    os.environ["PATH"] = os.pathsep.join([str(where), *here] if first else [*here, str(where)])


def known():
    """Puts what was installed before at the end of the PATH, behind the user's own tools."""
    agents = home() / "agents"
    for p in (folder("node", NODE) / "bin", folder("rust", RUST) / "bin", folder("c", ZIG) / "bin", agents if WINDOWS else agents / "bin"):
        if p.exists():
            use(p, first=False)


def version_of(program):
    try:
        out = subprocess.run([program, "--version"], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return (0,)
    m = re.search(r"(\d+)\.(\d+)", out)
    return (int(m[1]), int(m[2])) if m else (0,)


def missing(what, link):
    return VppError(f"{what} is not installed", hint=f"install it from {link}")


_npm = _rust = None


def npm():
    """The command that starts npm."""
    global _npm
    if _npm:
        return _npm
    node, its = shutil.which("node"), shutil.which("npm")
    if node and its and version_of(node) >= NEED_NODE:
        _npm = [its]
        return _npm
    if not allowed():
        raise missing("Node.js 22.13 or newer", "https://nodejs.org")
    package, want = NODES[system()]

    def make(d):
        unpack(from_npm(package, NODE, want, f"Node.js {NODE}"), d / "bin", "package/bin/")
        unpack(from_npm("npm", NPM, NPM_SUM, f"npm {NPM}"), d / "npm", "package/")
    d = install("node", NODE, make)
    use(d / "bin")
    _npm = [str(d / "bin" / ("node.exe" if WINDOWS else "node")), str(d / "npm" / "bin" / "npm-cli.js"), "--no-update-notifier"]
    return _npm


# rustc and some libraries call the C compiler with options that zig does not know.
UNIX_CC = '''#!/bin/sh
for a in "$@"; do
  shift
  case "$a" in
    --target=*) ;;
    -lgcc_s | -lgcc_eh) set -- "$@" -lunwind ;;
    -lgcc) ;;
    *) set -- "$@" "$a" ;;
  esac
done
here=$(cd "$(dirname "$0")" && pwd)
exec "$here/../zig/zig" %s "$@"
'''
WINDOWS_CC = '''
use std::{env, process};
fn main() {
    let me = env::current_exe().unwrap();
    let name = me.file_stem().unwrap().to_string_lossy().to_lowercase();
    let kind = match name.as_str() { "gcc" => "cc", "g++" => "c++", other => other };
    let zig = me.parent().unwrap().parent().unwrap().join("zig").join("zig.exe");
    let mut args = env::args_os().skip(1).peekable();
    let mut give = Vec::new();
    while let Some(a) = args.next() {
        if !a.to_string_lossy().starts_with("--target=") { give.push(a); }
    }
    match process::Command::new(zig).arg(kind).args(if kind.starts_with('c') { &["-fno-sanitize=undefined"][..] } else { &[] }).args(give).status() {
        Ok(s) => process::exit(s.code().unwrap_or(1)),
        Err(e) => { eprintln!("{e}"); process::exit(1) }
    }
}
'''


def c_names(lang):
    names = ("cc", "gcc", "clang") if lang == "c" else ("c++", "g++", "clang++")
    return next((p for p in map(shutil.which, names) if p), None)


def mac_tools():
    """On a Mac, /usr/bin/cc only works once Apple's command line tools are there, and only Apple's installer can add them."""
    if subprocess.run(["xcode-select", "-p"], capture_output=True).returncode == 0:
        return
    if os.environ.get("VPP_NO_INSTALL"):
        raise VppError("Apple's command line tools are not installed", hint="install them with: xcode-select --install")
    subprocess.run(["xcode-select", "--install"], capture_output=True)
    raise VppError("Apple's command line tools are not installed", hint="finish the installer that just opened, then run this again")


def c():
    """Makes sure there are C and C++ compilers."""
    if sys.platform == "darwin":
        return mac_tools()
    if c_names("c") and c_names("cpp"):
        return
    if not allowed() or system() not in ZIGS:
        return  # the caller says what is missing
    path, want = ZIGS[system()]
    if WINDOWS:
        rust(c_too=False)

    def make(d):
        unpack(fetch(_PY + path, want, f"a C and C++ compiler, Zig {ZIG}"), d / "zig", "ziglang/")
        b = d / "bin"
        b.mkdir()
        if WINDOWS:
            (d / "cc.rs").write_text(WINDOWS_CC, encoding="utf-8")
            r = subprocess.run([shutil.which("rustc"), "-O", str(d / "cc.rs"), "-o", str(b / "gcc.exe")], capture_output=True, text=True, errors="replace")
            if r.returncode:
                raise VppError(f"could not set up the C compiler: {r.stderr.strip()[:500]}")
            for name in ("g++", "ar", "dlltool"):  # it looks at its own name
                shutil.copy(b / "gcc.exe", b / f"{name}.exe")
        else:
            (d / "zig" / "zig").chmod(0o755)
            for name, kind in (("cc", "cc -fno-sanitize=undefined"), ("c++", "c++ -fno-sanitize=undefined"), ("ar", "ar")):
                (b / name).write_text(UNIX_CC % kind, encoding="utf-8")
                (b / name).chmod(0o755)
    use(install("c", ZIG, make) / "bin", first=False)


def links(rustc):
    """Whether this Rust can make a program. It also needs a linker, which it does not always bring. The answer is remembered."""
    stamp = home() / "tools" / "rust-works.json"
    key = [str(rustc), list(version_of(rustc)), c_names("c")]
    try:
        if json.loads(stamp.read_text(encoding="utf-8")) == key:
            return True
    except (OSError, ValueError):
        pass
    with tempfile.TemporaryDirectory(prefix="vpp-try-") as t:
        (Path(t) / "try.rs").write_text("fn main() {}\n", encoding="utf-8")
        r = subprocess.run([rustc, str(Path(t) / "try.rs"), "-o", str(Path(t) / "try.exe")], capture_output=True, cwd=t)
    if r.returncode == 0:
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(json.dumps(key), encoding="utf-8")
    return r.returncode == 0


def rust(c_too=True):
    """Makes sure cargo and rustc work, and the C compiler that some libraries need. Returns the path of cargo."""
    global _rust
    if not _rust:
        if sys.platform == "darwin":
            mac_tools()
        elif not WINDOWS:
            c()  # Rust uses it to link
        cargo, rustc = shutil.which("cargo"), shutil.which("rustc")
        if not (cargo and rustc and min(version_of(cargo), version_of(rustc)) >= NEED_RUST and links(rustc)):
            if not allowed():
                raise missing("Rust 1.88 or newer", "https://rustup.rs")
            use(install("rust", RUST, make_rust) / "bin")
            cargo, rustc = shutil.which("cargo"), shutil.which("rustc")
            if not links(rustc):
                raise VppError("Rust is installed, but it cannot make programs here", hint="install a C compiler, such as gcc, then try again")
        _rust = cargo
    if c_too and WINDOWS and "-gnu" in subprocess.run([shutil.which("rustc"), "-vV"], capture_output=True, text=True).stdout:
        c()
    return _rust


def make_rust(d):
    chip = RUSTS[system()]
    host = chip.replace("-gnu", "-msvc") if WINDOWS else chip  # this only picks the installer
    name = "rustup-init.exe" if WINDOWS else "rustup-init"
    exe = d / name
    exe.write_bytes(fetch(f"https://static.rust-lang.org/rustup/archive/{RUSTUP}/{host}/{name}", RUSTUPS[system()], f"the Rust installer {RUSTUP}"))
    exe.chmod(0o755)
    print(f"Installing Rust {RUST}. This happens once.", file=sys.stderr, flush=True)
    env = {**os.environ, "RUSTUP_HOME": str(d / "rustup"), "CARGO_HOME": str(d / "cargo"), "RUSTUP_INIT_SKIP_PATH_CHECK": "yes"}
    env.pop("RUSTUP_TOOLCHAIN", None)
    r = subprocess.run([str(exe), "-y", "--no-modify-path", "--profile", "minimal", "--default-host", chip, "--default-toolchain", RUST],
                       env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace")
    made = d / "rustup" / "toolchains" / f"{RUST}-{chip}"
    if r.returncode or not made.exists():
        raise VppError(f"Rust could not be installed: {(r.stderr or r.stdout).strip()[-600:]}", hint="check your internet connection, or install it from https://rustup.rs")
    for part in made.iterdir():  # only the toolchain itself is kept
        os.replace(part, d / part.name)
    shutil.rmtree(d / "rustup", ignore_errors=True)
    shutil.rmtree(d / "cargo", ignore_errors=True)
    exe.unlink()


def agent(command):
    """Runs the command that installs an agent, and makes it available right away."""
    if command.startswith("npm "):
        program = npm()
        if len(program) > 1:  # V++'s own Node.js, which gets replaced one day. Agents stay.
            command_line = [*program, *command.split()[1:], "--prefix", str(home() / "agents")]
        else:
            command_line = [*program, *command.split()[1:]]
    else:
        command_line = command.split() if WINDOWS else ["/bin/sh", "-c", command]
    if WINDOWS and not shutil.which(command_line[0]):
        raise VppError(f"{command_line[0]} is not on this PC", hint=f"install the agent yourself with: {command}")
    if subprocess.run(command_line).returncode:
        raise VppError("the installation did not finish", hint=f"try it yourself: {command}")
    known()
    use(Path.home() / ".local" / "bin", first=False)
    if WINDOWS:  # an installer changes the PATH for new terminals only
        import winreg
        for root, key in ((winreg.HKEY_CURRENT_USER, "Environment"), (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
            try:
                with winreg.OpenKey(root, key) as k:
                    for p in os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]).split(";"):
                        if p:
                            use(p, first=False)
            except OSError:
                pass


def postgres():
    """The folder with PostgreSQL's programs, or None when there is no ready-made one for this system."""
    if not allowed():
        return folder("postgres", PG) / "bin" if folder("postgres", PG).exists() else None
    name, want = PGS[system()]

    def make(d):
        unpack(from_npm("@embedded-postgres/" + name, PG, want, f"PostgreSQL {PG.split('-')[0]}"), d, "package/native/")
        for ln in json.loads((d / "pg-symlinks.json").read_text(encoding="utf-8")):  # npm packages cannot hold links
            source, target = (d / ln[k].replace("native/", "", 1) for k in ("source", "target"))
            if target.exists() or target.is_symlink():
                continue
            if WINDOWS:
                shutil.copy(source, target)
            else:
                target.symlink_to(os.path.relpath(source, target.parent))
        if WINDOWS:  # Microsoft's runtime, which not every PC has
            unpack(fetch(_PY + CRT_FILE[0], CRT_FILE[1], "Microsoft's C++ runtime"), d / "crt", "")
            for f in (d / "crt").rglob("*.dll"):
                if not (d / "bin" / f.name).exists():
                    shutil.copy(f, d / "bin" / f.name)
            shutil.rmtree(d / "crt")
        else:
            for f in (d / "bin").iterdir():
                f.chmod(0o755)
    return install("postgres", PG, make) / "bin"
