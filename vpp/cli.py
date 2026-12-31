"""The vpp command."""
import argparse
import json
import os
import re
import sys
from pathlib import Path

from . import __version__, agents, agree, compiler, deps, editor, keywords, lsp, project, race, resolve, review, run, testing, update, work
from .parser import VppError, source

def folder_for(a):
    return Path(a.out) if a.out else project.build_folder(a.file)


def ask(a):
    if resolve.LOCKED:
        return None
    return agents.current(getattr(a, "agent_command", None), a.model)


def say_open(app):
    for r in app.pending:
        print(f"  {r.loc}  {r.kind} {r.word!r}")


def cmd_init(a):
    project.init(a.folder, a.kind)


def cmd_new(a):
    p = Path(a.file)
    if p.exists():
        raise VppError(f"{p} already exists")
    p.write_text(project.single(p.stem), encoding="utf-8", newline="\n")
    print(f"Vee made {p}, with one empty page. Next: vpp run {p}")


def warn(app):
    for w in app.warnings:
        print(f"warning: {w}", file=sys.stderr)


def planned(fn):
    """A command that means something else for a plan. The plan part is in work.py."""
    def run_it(a):
        now = work.of(a.file)
        return getattr(work, fn.__name__[4:])(a, now) if now else fn(a)
    run_it.__name__ = fn.__name__
    return run_it


def cmd_plan(a):
    work.plan(a, ask)


@planned
def cmd_check(a):
    app = compiler.load(a.file, pending_ok=True)
    warn(app)
    if app.pending:
        print(f"{a.file} is well formed. {len(app.pending)} open word(s) still need the AI:")
        say_open(app)
        return
    compiler.generate(app)
    print(f"{a.file} is fine.")


def cmd_ask(a):
    app = compiler.load(a.file, pending_ok=True)
    app.lock.save()
    print(json.dumps([r.as_dict() for r in app.pending], indent=2, ensure_ascii=False))


def cmd_answer(a):
    app = compiler.load(a.file, pending_ok=True)
    raw = sys.stdin.read() if a.answers == "-" else Path(a.answers).read_text(encoding="utf-8")
    try:
        answers = json.loads(raw)
    except ValueError as e:
        raise VppError(f"the answers are not valid JSON: {e}")
    if not isinstance(answers, dict):
        raise VppError("the answers must be one JSON object: {\"id\": {...}}")
    open_ = {r.id: r for r in app.pending}
    bad, settled = [f"{k}: nobody asked this" for k in answers if k not in open_], {}
    for k, r in open_.items():
        if k in answers:
            settled[k], problems = resolve.settle(r, answers[k], print)
            bad += [f"{k} ({r.word!r}): {p}" for p in problems or []]
    if bad:
        raise VppError("the answers were rejected, and nothing was saved\n  " + "\n  ".join(bad))
    for k, v in settled.items():
        app.lock.put(open_[k], v, a.by)
    app.lock.save()
    left = len(open_) - len(answers)
    print(f"Locked {len(answers)} answer(s). {left} still open." if left else f"Locked {len(answers)} answer(s). Ready to build.")


def compiled(a):
    app = compiler.load(a.file, ask(a))
    warn(app)
    out = compiler.generate(app)
    compiler.write(out, folder_for(a))
    app.lock.save()
    return app


def cmd_compile(a):
    app = compiled(a)
    print(f"{len(app.out.files)} files in {folder_for(a)}, to read and try. Only 'vpp build' can make them ready to ship.\nfingerprint {compiler.digest(app.out)}")


@planned
def cmd_run(a):
    sys.exit(run.run(make(a), folder_for(a), a.only, a.port))


@planned
def cmd_build(a):
    make(a)


def make(a):
    for last in (False, True):  # AI-written code that does not compile gets one more try
        app, passed = review.gate(a.file, ask(a), a.agents)
        compiler.write(app.out, folder_for(a))
        app.lock.save()
        try:
            done = compiler.build(app, folder_for(a))
            break
        except compiler.NotCompiled as e:
            messages = review.broken(app, e, ask(a))
            if not messages:
                raise
            if last or not ask(a):
                raise review.Refused(messages)
            print("Code from the AI does not compile. Asking for new code…", flush=True)
    run_tests(app, folder_for(a))
    warn(app)
    for what, where in done:
        print(f"{what}: {where}")
    review.write_pass(folder_for(a), passed)
    print(f"fingerprint {passed['fingerprint']}")
    return app


def run_tests(app, folder):
    tests = app.block("tests")
    if tests:
        print(f"Running {len(tests)} test(s) on the real server…", flush=True)
    bad = testing.run(app, folder)
    if bad:
        raise review.Refused(bad)
    loose = testing.untested(app)
    if loose:
        print(f"note: no test covers the code the AI wrote for {loose[0].loc}" + (f" and {len(loose) - 1} more" if len(loose) > 1 else "") + '. Add \'with tests:\' and a line such as test("what must be true")')


def cmd_test(a):
    app = compiled(a)
    if not app.block("tests"):
        raise VppError("this script has no tests", hint='add \'with tests:\' and under it a line such as test("people only see their own tasks")')
    compiler.cargo(app, folder_for(a), "backend")
    run_tests(app, folder_for(a))
    print("All tests passed. Only 'vpp build' can make the program ready to ship.")


def cmd_data(a):
    app = make(a)
    if not app.pg:
        raise VppError("this script stores no data")

    def sure(question):
        try:
            return a.yes or input(question).strip() == "delete"
        except EOFError:
            return False
    sys.exit(run.data(app, folder_for(a), a.delete_unused, sure))


def cmd_gate(a):
    review.gate(a.file, ask(a), a.agents)
    print("This program may ship.")


def cmd_review(a):
    app = compiler.load(a.file, ask(a))
    if a.prepare:
        folders = review.prepare(app, a.prepare)
        if not folders:
            print("Nothing to review. All AI-written code is approved.")
            return
        print("Start one agent in each folder, and tell it to follow TASK.md:\n")
        for d in folders:
            print(f"  {d}")
        print(f"\nThen run: vpp review {a.file} --check {a.prepare}")
        return
    app.lock.save()
    if a.check:
        messages = review.check(app, a.check)
    else:
        who = ask(a)
        if review.unsealed(app) and not who:
            raise VppError("reviewing needs an agent", hint="choose one with 'vpp compiler agent', or start your own with --prepare")
        messages = review.review(app, who)
    if messages:
        raise review.Refused(messages)
    print(f"All {len(review.written(app))} piece(s) of AI-written code are approved.")


def cmd_verify(a):
    prints = set()
    for _ in range(a.times):
        app = compiler.load(a.file, ask(a))
        prints.add(compiler.digest(compiler.generate(app)))
    if len(prints) > 1:
        raise VppError(f"{a.times} compiles gave {len(prints)} different programs")
    app.lock.save()
    print(f"{a.times} compiles, 1 program\nfingerprint {prints.pop()}")


def cmd_agree(a):
    if not agree.main(a):
        sys.exit(1)


def cmd_explain(a):
    app = compiler.load(a.file, ask(a))
    compiler.generate(app)
    print("What the compiler decided for you:\n")
    for loc, text in sorted(app.out.decisions, key=lambda d: (d[0].file, d[0].line)):
        print(f"  {str(loc):<18} {text}")
    words = [(r, app.lock.words[r.id]) for r in app.requests]
    if words:
        print(f"\nOpen words, kept in {app.lock.path.name}:\n")
        for r, e in words:
            v = compute_line(e["value"]) if r.kind == "compute" else "code" if "code" in e["value"] else ", ".join(f"{k} {x}" for k, x in e["value"].items() if k != "colors")
            seal = e.get("review", {}).get("seal") == review.seal(r, e["value"]) if "code" in e["value"] else None
            if e.get("source") and e["source"] != r.source:
                v += ", a copy of an older ready-made part"
            v += "" if seal is None else ", approved by 3 agents" if seal else ", NOT approved yet"
            print(f"  {str(r.loc):<18} {r.kind} {r.word!r} by {e['by']}: {v}")


def cmd_again(a):
    app = compiler.load(a.file, pending_ok=True)
    path, _, line = a.where.replace("\\", "/").rpartition(":")
    if not line.isdigit():
        raise VppError("name the line, such as 12 or pages/home.vpp:12")
    hit = [r for r in app.requests if r.id in app.values and r.loc.line == int(line) and (not path or Path(r.loc.file).name == Path(path).name)
           and app.lock.words[r.id]["by"] != "V++ library"]
    if not hit:
        raise VppError(f"the AI wrote nothing for {a.where}", hint="'vpp explain' lists what it wrote")
    for r in hit:
        del app.lock.words[r.id]
        app.lock.used.discard(r.id)
        print(f"Forgot the answer for {r.word!r}. The next build asks again.")
    app.lock.save()


def compute_line(v):
    times = sorted(v["race"]["times_ns"].items(), key=lambda x: x[1])
    out = "".join(f", {race.LANGS[k]} was out" for k in v["race"]["out"])
    return f"{race.LANGS[v['language']]} won (" + ", ".join(f"{race.LANGS[k]} {race.fmt(t)}" for k, t in times) + out + ")"


def cmd_trace(a):
    m = re.fullmatch(r"(.+):(\d+)", a.where.replace("\\", "/"))
    if not m:
        raise VppError("write a place such as app.vpp:12 or backend/src/api.rs:40")
    app = compiler.load(a.file, ask(a))
    out = compiler.generate(app)
    path, line = m[1], int(m[2])
    if path in out.files:
        if not 1 <= line <= len(out.files[path].lines):
            raise VppError(f"{path} has {len(out.files[path].lines)} lines")
        text, locs, why = out.files[path].lines[line - 1]
        print(f"{path}:{line}  {text.strip()}")
        print("exists because of " + ", ".join(map(str, locs)) + (f" ({why})" if why else ""))
        for loc in locs:
            print(f"  {loc}  {script_line(app, loc)}")
        return
    for label, (p, text) in app.prog.files.items():
        lines = text.splitlines()
        if p.name == Path(path).name:
            while 1 < line <= len(lines) and lines[line - 1].lstrip().startswith("."):
                line -= 1  # this line belongs to the one above
    want, n = f"{Path(path).name}:{line}", 0
    for p, ranges in out.source_map().items():
        for r in ranges:
            if want in r["source"]:
                n += 1
                print(f"  {p}:{r['start']}" + (f"-{r['end']}" if r["end"] > r["start"] else "") + (f"  {r['why']}" if r["why"] else ""))
    if not n:
        raise VppError(f"no generated code comes from {want}")


def script_line(app, loc):
    return " ".join(source(app.prog.files[loc.file][1], loc.line).split()) if loc.file in app.prog.files else ""


def cmd_compiler(a):
    agents.main(a)


def cmd_keywords(a):
    at = None
    for (t, _), k in keywords.KEYWORDS.items():
        if t != at:
            print(f"\nwith {t}:")
            at = t
        print(f"  {k.name:<13} {k.summary}\n  {'':<13} {k.example}")


VEE = r"""
      .--^--.
   .-( \   / )-.     V++ {version}
  (  | (o o) |  )    Say what you want. Decide what matters. Prove it.
   '-|  .v.  |-'
      \ '-' /        New here?  vpp plan "what you want"
       '---'         All commands:  vpp --help
"""


def main(argv=None):
    if not (sys.argv[1:] if argv is None else argv):
        print(VEE.replace("{version}", __version__))
        return
    p = argparse.ArgumentParser(prog="vpp", description="The V++ compiler.")
    p.add_argument("--version", action="version", version=f"V++ {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def cmd(name, fn, text, file=True, out=False):
        c = sub.add_parser(name, help=text, description=text)
        if file:
            c.add_argument("file", nargs=None if name == "new" else "?", help="the .vpp script" + ("" if name == "new" else " (default: main.vpp of this project)"))
            c.add_argument("--locked", action="store_true", help="never ask the AI: fail when the lockfile lacks an answer or an approval")
            c.add_argument("--model", default=os.environ.get("VPP_MODEL"), help="use another model this time")
        if out:
            c.add_argument("--out", help="folder for the result (default: build/<name>)")
        c.set_defaults(fn=fn)
        return c
    c = cmd("init", cmd_init, "start a project in this folder, or in a new one", file=False)
    c.add_argument("folder", nargs="?", help="a new folder for the project (default: this one)")
    c.add_argument("--kind", choices=list(project.KINDS), default="plan", help="plan: a plan that an agent builds (default). app, site and tui: ready-made apps, written by V++ itself")
    cmd("new", cmd_new, "start a script in one file")
    c = cmd("plan", cmd_plan, "say what you want, and decide what is missing", file=False)
    c.add_argument("wish", nargs="*", help="what the app must do, or what to change, in your own words")
    c.add_argument("--file", help="the plan (default: main.vpp of this project)")
    c.add_argument("--answer", action="append", metavar="ID=NUMBER", help="answer an open question")
    c.add_argument("--careful", action="store_true", help="take the careful answer for everything that is open")
    c.add_argument("--json", action="store_true", help="for agents: print the plan's decisions and open questions")
    c.add_argument("--model", default=os.environ.get("VPP_MODEL"), help="use another model this time")
    c.add_argument("--with", dest="agent_command", metavar="COMMAND", help="a command that reads a question and prints an answer")
    c = cmd("check", cmd_check, "start the app and try to break the rules of its plan. For a ready-made app: look for mistakes")
    c.add_argument("--mine", action="store_true", help="the app runs on another server, which is mine and may get test rows")
    c.add_argument("--all", action="store_true", help="show everything that was tried")
    c.add_argument("--json", action="store_true", help="for agents")
    c = cmd("build", cmd_build, "have an agent write the app from its plan, and check it. For a ready-made app: check that agents agree, then build", out=True)
    c.add_argument("--stack", help='for a plan: what to build it with, such as "Next.js and SQLite"')
    u = cmd("run", cmd_run, "start the app", out=True)
    u.add_argument("--port", type=int, help="port for the web app (default: 8080, or what the script says)")
    u.add_argument("--only", choices=["web", "tui"], help="which part to run, when a script makes both")
    t = cmd("test", cmd_test, "run the tests of the script, without the other checks", out=True)
    d = cmd("data", cmd_data, "show how the database differs from the script", out=True)
    d.add_argument("--delete-unused", action="store_true", help="delete what the script does not use any more, after a question")
    d.add_argument("--yes", action="store_true", help="do not ask")
    g = cmd("gate", cmd_gate, "only check if the script may ship")
    v = cmd("review", cmd_review, "have agents review the code the AI wrote")
    for x in (c, u, g, d):
        x.add_argument("-n", "--agents", type=int, default=review.AGENTS, help=f"how many agents compile it (at least {review.AGENTS})")
    for x in (c, u, g, v, d, t):
        x.add_argument("--with", dest="agent_command", metavar="COMMAND", help="a command that reads a question and prints an answer (default: the agent from 'vpp compiler agent')")
    v.add_argument("--prepare", metavar="FOLDER", help="only make the folders, to start your own reviewers in")
    v.add_argument("--check", metavar="FOLDER", help="count the votes of reviewers you started")
    cmd("compile", cmd_compile, "write the generated code only", out=True)
    cmd("verify", cmd_verify, "compile many times and compare").add_argument("-n", "--times", type=int, default=20)
    c = cmd("agree", cmd_agree, "have many agents compile the script, and check that they all get the same program")
    c.add_argument("-n", "--agents", type=int, default=4, help="how many agents (default: 4)")
    c.add_argument("--fresh", action="store_true", help="agents answer open words themselves, without the lockfile")
    c.add_argument("--with", dest="agent_command", metavar="COMMAND", help="a command that reads a question and prints an answer (default: the agent from 'vpp compiler agent')")
    c.add_argument("--build", action="store_true", help="also run the real compilers, and compare the finished web pages")
    c.add_argument("--run", metavar="COMMAND", help="a test to run in every result's folder")
    c.add_argument("--prepare", metavar="FOLDER", help="only make the folders, to start your own agents in")
    c.add_argument("--check", metavar="FOLDER", help="compare the results of agents you started")
    cmd("explain", cmd_explain, "list every decision made for you")
    cmd("again", cmd_again, "forget what the AI wrote for one line, so that the next build asks again").add_argument("where", help="the line, such as 12 or pages/home.vpp:12")
    cmd("trace", cmd_trace, "go from generated code to the script line, or back").add_argument("where")
    cmd("ask", cmd_ask, "print the questions the AI still has to answer, for an agent")
    c = cmd("answer", cmd_answer, "check and lock an agent's answers")
    c.add_argument("answers", help="a JSON file, or - to read standard input")
    c.add_argument("--by", default="agent", help="who answered, for the lockfile")
    c = cmd("compiler", cmd_compiler, "choose the agent and model that do the AI's part", file=False)
    c.add_argument("action", nargs="?", default="show", choices=["show", "agent", "model", "login", "logout", "test"])
    c.add_argument("name", nargs="?", help="the agent: " + ", ".join([*agents.AGENTS, "custom"]) + ". For model, the model. For login, the agent or the provider")
    c.add_argument("--model", help="the model, to skip the list")
    c.add_argument("--command", help="for the custom agent: a command that reads a question and prints an answer")
    cmd("editor", lambda a: editor.install(a.name), "install the plugin for your editor", file=False).add_argument(
        "name", choices=["nvim", "vscode", *editor.CODES[1:]])
    cmd("update", lambda a: update.main(a.to), "get the newest version of V++", file=False).add_argument("--to", metavar="VERSION", help="get this version instead, such as 0.2.0")
    cmd("lsp", lambda a: lsp.main(), "run the language server, for editors", file=False)
    cmd("keywords", cmd_keywords, "list the language", file=False)
    a = p.parse_args(argv)
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    deps.known()
    resolve.LOCKED = getattr(a, "locked", False)
    try:
        if "file" in a and a.fn not in (cmd_new, cmd_plan):
            a.file = project.find(a.file)
        a.fn(a)
    except review.Refused as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    except VppError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)
    except BrokenPipeError:
        sys.exit(0)
