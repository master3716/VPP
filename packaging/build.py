"""Builds the standalone vpp program for this computer: dist/vpp-<system>-<chip>.tar.gz (or .zip on Windows).

    pip install pyinstaller==6.*
    python packaging/build.py"""
import platform
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
system = {"Linux": "linux", "Darwin": "macos", "Windows": "windows"}[platform.system()]
chip = sys.argv[1] if len(sys.argv) > 1 else {"x86_64": "x64", "amd64": "x64", "arm64": "arm64", "aarch64": "arm64"}[platform.machine().lower()]
work, dist = ROOT / "build" / "packaging", ROOT / "dist"
sep = ";" if system == "windows" else ":"
args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--console", "--name", "vpp",
        "--paths", str(ROOT), "--distpath", str(work / "out"), "--workpath", str(work / "tmp"), "--specpath", str(work),
        "--add-data", f"{ROOT / 'vpp' / 'runtime'}{sep}vpp/runtime", "--add-data", f"{ROOT / 'vpp' / 'editors'}{sep}vpp/editors"]
for unused in ("tkinter", "unittest", "pydoc", "sqlite3", "test"):
    args += ["--exclude-module", unused]
if len(sys.argv) > 1:  # an Intel Mac can build for Apple chips, when its Python has both
    args += ["--target-architecture", sys.argv[1]]
if system == "windows":
    args += ["--icon", str(ROOT / "packaging" / "vpp.ico")]
subprocess.run([*args, str(ROOT / "packaging" / "vpp_main.py")], check=True, cwd=ROOT)

made = work / "out" / "vpp"
shutil.copy(ROOT / "vpp" / "icons.py", made / "_internal" / "ICON-LICENSES.txt")
shutil.copy(ROOT / "LICENSE", made / "_internal" / "LICENSE.txt")
dist.mkdir(exist_ok=True)
name = f"vpp-{system}-{chip}"
if system == "windows":
    target = dist / f"{name}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(made.rglob("*")):
            if p.is_file():
                z.write(p, Path("bin") / p.relative_to(made))
else:
    target = dist / f"{name}.tar.gz"
    with tarfile.open(target, "w:gz") as t:
        t.add(made, "bin")
print(f"{target} ({target.stat().st_size // 1024} KB)")
