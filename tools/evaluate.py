"""Measures how well an agent does the AI's part: 54 sentences of every kind, in tests/evaluate.

    python tools/evaluate.py                  with the agent from 'vpp compiler agent'
    python tools/evaluate.py --with COMMAND   with a command that reads a question and prints an answer

The scripts have tests that a person wrote (their names start with "hand:"), so the agent does not grade itself. It costs about 200 questions."""
import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from vpp import agents, compiler, deps, resolve, review, testing  # noqa: E402
from vpp.parser import VppError  # noqa: E402

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--with", dest="command")
p.add_argument("--model")
p.add_argument("--no-review", action="store_true", help="skip the three reviewers, who cost the most")
a = p.parse_args()
deps.known()
ask = agents.current(a.command, a.model)
if not ask:
    sys.exit("choose an agent first: vpp compiler agent")
total, first, later, refused, failed, trouble = 0, 0, 0, 0, 0, []
folder = Path(tempfile.mkdtemp(prefix="vpp-evaluate-"))
for src in sorted((ROOT / "tests" / "evaluate").glob("*.vpp")):
    here = folder / src.name
    shutil.copy(src, here)
    app = compiler.load(here, pending_ok=True)
    whole = True
    for r in app.pending:
        total += 1
        problems = None
        for turn in range(resolve.RETRIES):
            try:
                value, problems = resolve.settle(r, ask(r, problems))
            except resolve.Impossible as e:
                refused, whole, problems = refused + 1, False, None
                trouble.append(f"{r.loc} says it is not possible: {e.msg}")
                break
            except VppError as e:
                problems = [e.msg]
            if not problems:
                app.lock.put(r, value, ask.label)
                first, later = first + (not turn), later + bool(turn)
                break
        else:
            failed, whole = failed + 1, False
            trouble.append(f"{r.loc} {r.word[:60]!r}: {'; '.join(problems)[:200]}")
        print(".", end="", flush=True)
    app.lock.save()
    if not whole:
        trouble.append(f"{src.name} was not compiled, because it is not complete")
        continue
    app = compiler.load(here)
    compiler.write(compiler.generate(app), folder / src.stem)
    try:
        compiler.build(app, folder / src.stem)
        trouble += testing.run(app, folder / src.stem) if app.block("tests") else []
    except VppError as e:
        trouble.append(f"{src.name} does not compile: {e}")
        continue
    if not a.no_review:
        trouble += review.review(app, ask)
print(f"\n{ask.label}: {total} sentences\n  {first} right for the compiler at once\n  {later} after another try\n  {refused} said to be impossible\n  {failed} given up")
print("\n".join(["", "What went wrong:", *trouble]) if trouble else "Everything compiles, passes its tests and is approved.")
print(f"The code is in {folder}")
os._exit(bool(trouble))
