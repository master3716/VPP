"""The commands for plans: vpp plan, check, build and run."""
import json
import subprocess
import sys
from pathlib import Path

from . import agents, draft, gaps, pick, plan as plans, probe, project
from .parser import VppError, parse_file
from .plan import DOOR, add_lines

GUIDE, NOTES = "VPP.md", ".vpp"


def of(file):
    """The plan in this file, or None when the script makes a ready-made app."""
    prog = parse_file(file)
    return plans.Plan(prog) if plans.is_plan(prog) or not prog.targets and not prog.ui else None


def folder(file):
    return Path(file).resolve().parent


def save(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


def guide(root):
    """The files that tell any coding agent how to work here. Files that someone else wrote stay as they are."""
    p, made = root / GUIDE, []
    if not p.exists() or p.read_text(encoding="utf-8") != draft.WORK:
        made += [] if p.exists() else [GUIDE]
        save(p, draft.WORK)
    for name, text in (("AGENTS.md", f"Read {GUIDE} before you change anything.\n"), ("CLAUDE.md", f"@{GUIDE}\n")):
        q = root / name
        if not q.exists():
            save(q, text)
            made.append(name)
        elif GUIDE not in q.read_text(encoding="utf-8", errors="replace"):
            print(f"note: add this line to {name}, so that agents know about the plan:  {text.strip()}", file=sys.stderr)
    return made


# ---- vpp plan ----
def one_file(plan):
    if len(plan.prog.files) > 1:
        raise VppError("this plan has more than one file, so V++ does not know where a new line belongs", hint="put the lines in by hand, or keep the plan in one file")


def answer(file, q, n):
    """Writes the choice into the plan."""
    p = Path(file)
    _, target, lines = q.choices[n]
    text = add_lines(p.read_text(encoding="utf-8-sig"), target, lines)
    plans.Plan(parse_file(p, {p: text}))  # never save something that V++ cannot read
    save(p, text)
    return lines


def chosen(plan, said):
    """ID=NUMBER, from the command line."""
    key, _, n = said.partition("=")
    q = next((q for q in gaps.questions(plan) if q.key == key), None)
    if not q:
        raise VppError(f"there is no open question {key!r}", hint="vpp plan --json lists them")
    if not n.isdigit() or not 1 <= int(n) <= len(q.choices):
        raise VppError(f"{key} needs a number from 1 to {len(q.choices)}")
    return q, int(n) - 1


def ask_all(file):
    """Asks what the plan does not say. Every answer is saved at once, so stopping loses nothing."""
    asked, seen = 0, set()
    while True:
        left = [q for q in gaps.questions(of(file)) if q.key not in seen]
        if not left:
            return True
        if asked and asked % gaps.ENOUGH == 0:
            go = pick.choose(f"{len(left)} question(s) left.", ["Take the careful answer for the rest", "Ask me", "Stop here"])
            if go.startswith("Take"):
                careful(file)
                return True
            if go.startswith("Stop"):
                return False
        q = left[0]
        if q.why:
            print(f"\n{q.why}")
        later = "I don't know yet"
        labels = [c[0] for c in q.choices]
        got = pick.choose(q.ask, [*labels, later])
        if got == later:
            seen.add(q.key)
        else:
            for ln in answer(file, q, labels.index(got)):
                print(f"  {ln}")
        asked += 1


def careful(file):
    """Takes the first choice of every open question."""
    while True:
        qs = gaps.questions(of(file))
        if not qs:
            return
        for ln in answer(file, qs[0], 0):
            print(f"  {ln}")


def plan(a, ask):
    if len(a.wish) == 1 and a.wish[0].endswith(".vpp") and " " not in a.wish[0]:  # a file, as in "vpp check FILE", and not a wish
        if not Path(a.wish[0]).exists():
            raise VppError(f"there is no file {a.wish[0]}", hint='say what you want in your own words: vpp plan "a page where my football team says who comes to training"')
        a.file, a.wish = a.wish[0], []
    try:
        file = project.find(a.file)
    except VppError:
        if not a.wish:
            raise VppError("there is no plan here", hint='start one: vpp plan "a page where my football team says who comes to training"')
        file = str(Path(a.file or project.MAIN))
    p, wish = Path(file), " ".join(a.wish).strip()
    old = p.read_text(encoding="utf-8-sig") if p.exists() else ""
    if old and not of(file):
        raise VppError(f"{p.name} makes a ready-made app, and is not a plan", hint="start the plan in a folder of its own")
    if wish:
        if old:
            one_file(of(file))
        who = ask(a)
        if not who:
            raise VppError("this needs an agent", hint="choose one with 'vpp compiler agent'. In Claude Code or another agent, say: Read VPP.md and write the plan. 'vpp init' makes that file")
        if not a.json:
            print(f"Writing the plan with {who.label}…", flush=True)
        new, notes = draft.write(wish, old, who)
        gone = draft.lost(old, new)
        if gone and pick.interactive() and not a.json:
            print("This changes rules that you have:\n" + "\n".join("  " + x for x in gone))
            if pick.choose("Save it?", ["Yes", "No"]) == "No":
                print("Nothing was changed.")
                return
        save(p, new)
        made = guide(p.resolve().parent)
        if not a.json:
            print("\n" + "\n".join("  " + x for x in (draft.difference(old, new) if old else new.splitlines())))
            if gone and not pick.interactive():
                print("\nRules that changed:\n" + "\n".join("  " + x for x in gone))
            if notes:
                print(f"\n{notes}")
            if made:
                print(f"\nAlso made {', '.join(made)}, which tell coding agents how to work here.")
    if a.answer:
        for said in a.answer:
            now = of(file)
            one_file(now)
            q, n = chosen(now, said)
            for ln in answer(file, q, n):
                if not a.json:
                    print(f"  {ln}")
    if a.careful:
        one_file(of(file))
        careful(file)
    now = of(file)
    if not now.data and not now.pages:
        raise VppError(f"{p.name} is still empty", hint='say what you want: vpp plan "a page where my football team says who comes to training"')
    left = gaps.questions(now)
    if a.json:
        print(json.dumps({"plan": str(p), "decided": draft.in_words(now), "questions": [q.as_dict() for q in left]}, indent=2, ensure_ascii=False))
        return
    if left and pick.interactive() and not a.careful and not a.answer:
        one_file(now)
        print("\nThe plan leaves some things open. V++ asks about them now, and saves each answer at once.")  # no number: an answer can open more questions
        ask_all(file)
        now = of(file)
        left = gaps.questions(now)
    print(f"\nWhat {now.name} promises:\n")
    print("\n".join("  " + x for x in draft.in_words(now)) or "  nothing yet")
    if left:
        print("\nNot decided yet:\n")
        for q in left:
            print(f"  {q.key}: {q.ask}")
            for i, c in enumerate(q.choices, 1):
                print(f"      {i}. {c[0]}")
        print("\nAnswer with:  vpp plan --answer " + left[0].key + "=1")
    else:
        print("\nNext:  vpp build")


# ---- vpp check ----
MARK = {"holds": "ok    ", "broken": "BROKEN", "unproven": "?     "}


def try_rules(file, now, mine=False, quiet=False):
    say = (lambda t: None) if quiet else (lambda t: print(t + "…", file=sys.stderr, flush=True))
    return probe.check(now, folder(file), mine, say)


def report(now, results, unknown, count, full=False):
    bad = [r for r in results if r.state != "holds"]
    out = []
    by = {}
    for r in results:
        by.setdefault((str(r.loc), r.rule), []).append(r)
    for (loc, rule), rs in by.items():
        worst = "broken" if any(r.state == "broken" for r in rs) else "unproven" if any(r.state == "unproven" for r in rs) else "holds"
        out.append(f"{MARK[worst]} {rule}")
        for r in rs:
            if r.state != "holds":
                out.append(f"         {loc}: {r.what}")
                out += [f"         request  {r.sent}"] * bool(r.sent) + [f"         answer   {r.got}"] * bool(r.got)
            elif full:
                out.append(f"         {r.what}")
    broken = sum(r.state == "broken" for r in bad)
    out.append("")
    if broken:
        out.append(f"{broken} problem(s). The app does not do what the plan says.")
    if len(bad) > broken:
        out.append(f"{len(bad) - broken} rule check(s) could not be done, so they prove nothing yet.")
    if not results:
        out.append("The plan has no rules that can be tried.")
    elif not bad:
        out.append(f"Everything holds. {len(by)} rule(s), tried with {count} requests.")
    rest = [f"it says must(\"{t}\"), which needs a test of its own" for t, _ in now.musts] + [f"it says decided(\"{t}\"), which V++ did not try" for t, _ in now.decided] + unknown
    open_ = gaps.questions(now)
    rest += [f"not decided: {q.ask}" for q in open_]
    if rest:
        out += ["", "Not checked:"] + ["  " + x for x in rest]
    return "\n".join(out), not bad


def check(a, now):
    if not now.data and not now.pages:
        raise VppError(f"{a.file} is still empty", hint='say what you want: vpp plan "..."')
    has = (folder(a.file) / DOOR).exists()
    if not has:
        left = gaps.questions(now)
        if a.json:
            print(json.dumps({"ok": False, "app": False, "questions": [q.as_dict() for q in left]}, indent=2, ensure_ascii=False))
            sys.exit(1)
        print(f"{a.file} is a good plan." + (f" {len(left)} thing(s) are not decided. See them with: vpp plan" if left else ""))
        print(f"There is no {DOOR} yet, so there is no app to check. Next: vpp build")
        return
    results, unknown, count = try_rules(a.file, now, a.mine, a.json)
    text, good = report(now, results, unknown, count, a.all)
    if a.json:
        print(json.dumps({"ok": good, "app": True, "requests": count, "results": [r.as_dict() for r in results if a.all or r.state != "holds"], "not_checked": unknown + [t for t, _ in now.musts + now.decided],
                          "questions": [q.as_dict() for q in gaps.questions(now)]}, indent=2, ensure_ascii=False))
    else:
        print(text)
    if not good:
        sys.exit(1)


# ---- vpp build ----
def build(a, now):
    if not now.data and not now.pages:
        raise VppError(f"{a.file} is still empty", hint='say what you want: vpp plan "..."')
    root = folder(a.file)
    if gaps.questions(now) and pick.interactive():
        one_file(now)
        ask_all(a.file)
        now = of(a.file)
    guide(root)
    who = agents.current(None, a.model)
    note = root / NOTES / "brief.md"
    save(root / NOTES / ".gitignore", "*\n")
    results = None
    while True:
        save(note, draft.brief(now, Path(a.file).read_text(encoding="utf-8-sig"), a.stack, results))
        say = f"Read {NOTES}/brief.md and do what it says."
        start = who.agent.work(say, who.model) if who else None
        if not start or not pick.interactive():
            print(f"The brief is in {note.relative_to(root)}. Open your coding agent in this folder and say:\n\n  {say}\n\nThen run: vpp check")
            return
        print(f"\n{who.agent.title} opens now with the plan. Leave it when it is done, and V++ checks the app.\n")
        subprocess.run(start, cwd=root, env=probe.outside())
        now = of(a.file)
        if not (root / DOOR).exists():
            print(f"There is no {DOOR} yet, so the app cannot be checked. Run 'vpp build' to go on.")
            sys.exit(1)
        results, unknown, count = try_rules(a.file, now)
        text, good = report(now, results, unknown, count)
        print(text)
        if good:
            print("\nNext:  vpp run")
            return
        if pick.choose("Send the problems to the agent?", ["Yes", "No"]) == "No":
            sys.exit(1)
        results = [r for r in results if r.state != "holds"]


# ---- vpp run ----
def run(a, now):
    root = folder(a.file)
    if not (root / DOOR).exists():
        raise VppError(f"there is no {DOOR}, so V++ does not know how to start the app", hint="build it first: vpp build")
    door = probe.Door(root / DOOR, now)
    if not door.start:
        raise VppError(f'{DOOR} has no "start"')
    port = str(a.port or 3000)
    print(f"Starting {now.name}: {door.url.replace('{port}', port)}", flush=True)
    try:
        sys.exit(subprocess.run(door.start.replace("{port}", port), shell=True, cwd=root, env={**probe.outside(), "PORT": port}).returncode)
    except KeyboardInterrupt:
        sys.exit(0)
