"""Collects generated files and remembers which script line justifies every generated line."""
from pathlib import Path

RUNTIME = Path(__file__).parent / "runtime"


class File:
    def __init__(self, path):
        self.path, self.lines = path, []  # (text, [Loc], why)

    def w(self, text, loc, why=""):
        locs = loc if isinstance(loc, list) else [loc]
        for ln in text.split("\n"):
            self.lines.append((ln, locs, why))
        return self

    def text(self):
        return "\n".join(l[0] for l in self.lines).rstrip("\n") + "\n"


class Output:
    def __init__(self):
        self.files = {}
        self.decisions = []  # (Loc, text)

    def file(self, path):
        return self.files.setdefault(path, File(path))

    def runtime(self, src, path, locs, why, **subs):
        """A fixed file that ships with the compiler, justified by the lines that need it."""
        text = (RUNTIME / src).read_text(encoding="utf-8")
        for k, v in subs.items():
            text = text.replace(f"@@{k}@@", v)
        self.files[path] = File(path)
        return self.files[path].w(text.rstrip("\n"), sorted(set(locs)), why)

    def decide(self, loc, text):
        if (loc, text) not in self.decisions:
            self.decisions.append((loc, text))

    def source_map(self):
        out = {}
        for p in sorted(self.files):
            ranges = []
            for n, (_, locs, why) in enumerate(self.files[p].lines, 1):
                src = [str(x) for x in locs if x]
                if ranges and ranges[-1]["source"] == src and ranges[-1]["why"] == why:
                    ranges[-1]["end"] = n
                else:
                    ranges.append({"start": n, "end": n, "source": src, "why": why})
            out[p] = ranges
        return out

    def unjustified(self):
        return [f"{p}:{r['start']}" for p, rs in self.source_map().items() for r in rs if not r["source"]]
