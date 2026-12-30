"""Looks up every library that V++ puts into apps in the database of known security holes (osv.dev). Runs on GitHub every week."""
import json
import re
import sys
import urllib.request
from pathlib import Path

RUNTIME = Path(__file__).resolve().parent.parent / "vpp" / "runtime"
# Read, and does not reach an app made with V++: "ID": "why"
FINE = {}


def ask(url, body=None):
    r = urllib.request.Request(url, body and json.dumps(body).encode(), {"content-type": "application/json"})
    with urllib.request.urlopen(r, timeout=60) as f:
        return json.load(f)


found = []
for part, system in (("backend/Cargo.lock", "crates.io"), ("tui/Cargo.lock", "crates.io"), ("web/package-lock.json", "npm")):
    text = (RUNTIME / part).read_text(encoding="utf-8")
    libs = re.findall(r'name = "([^"]+)"\nversion = "([^"]+)"', text) if system == "crates.io" else [
        (k.split("node_modules/")[-1], v["version"]) for k, v in json.loads(text)["packages"].items() if k]
    got = ask("https://api.osv.dev/v1/querybatch", {"queries": [{"package": {"name": n, "ecosystem": system}, "version": v} for n, v in libs]})["results"]
    print(f"{part}: {len(libs)} libraries")
    for (n, v), x in zip(libs, got):
        for hole in x.get("vulns", []):
            about = ask("https://api.osv.dev/v1/vulns/" + hole["id"])
            line = f"{n} {v}: {hole['id']} {about.get('summary', '')}"
            print("  " + line + (f" (fine: {FINE[hole['id']]})" if hole["id"] in FINE else ""))
            if hole["id"] not in FINE:
                found.append(line)
sys.exit(1 if found else 0)
