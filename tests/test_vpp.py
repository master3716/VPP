"""Run with: python -m unittest discover tests"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from vpp import agree, colors, compiler, keywords, library, resolve
from vpp.cli import STARTER
from vpp.parser import VppError

ROOT = Path(__file__).parent.parent
SCRIPTS = sorted((ROOT / "examples").glob("*.vpp")) + [ROOT / "docs" / "docs.vpp"]
DATA = "data User: email, password\ndata Task:\n    title: text\n    done: bool\n    status: a | b = a\n"
WEB = 'with web-ui:\n    page("Home", "/"):\n'

FAKE_AGENT = """import json, random, sys
q = sys.stdin.read()
s = json.loads(q[q.index("schema:") + 7:])
print("Sure!", json.dumps({k: random.choice(v["enum"]) for k, v in s["properties"].items()}))
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def script(self, text, name="app.vpp"):
        p = self.dir / name
        p.write_text(text, encoding="utf-8")
        return p

    def make(self, text):
        return compiler.generate(compiler.load(self.script(text)))

    def fails(self, text, message):
        with self.assertRaises(VppError) as e:
            self.make(text)
        self.assertIn(message, str(e.exception))
        return str(e.exception)


class Same(Base):
    def test_examples_are_the_same_every_time(self):
        for s in SCRIPTS:
            with self.subTest(s.name):
                prints = {compiler.digest(compiler.generate(compiler.load(s))) for _ in range(5)}
                self.assertEqual(len(prints), 1)

    def test_place_and_line_endings_do_not_matter(self):
        src = ROOT / "examples" / "tasks.vpp"
        shutil.copy(str(src) + ".lock", self.dir / "tasks.vpp.lock")
        (self.dir / "tasks.vpp").write_bytes(src.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        a, b = (compiler.digest(compiler.generate(compiler.load(p))) for p in (src, self.dir / "tasks.vpp"))
        self.assertEqual(a, b)

    def test_every_line_has_a_reason(self):
        for s in SCRIPTS:
            self.assertEqual(compiler.generate(compiler.load(s)).unjustified(), [])

    def test_starter_needs_no_ai(self):
        app = compiler.load(self.script(STARTER), pending_ok=True)
        self.assertEqual(app.pending, [])
        self.assertIn("backend/src/main.rs", compiler.generate(app).files)

    def test_old_files_are_removed(self):
        two = WEB + '        text("a")\n    page("More", "/more"):\n        text("b")\n'
        out = self.dir / "out"
        compiler.write(self.make(two), out)
        self.assertTrue((out / "web/src/pages/Page1.tsx").exists())
        compiler.write(self.make(WEB + '        text("a")\n'), out)
        self.assertFalse((out / "web/src/pages/Page1.tsx").exists())

    def test_will_not_overwrite_a_strange_folder(self):
        (self.dir / "out").mkdir()
        (self.dir / "out" / "mine.txt").write_text("x")
        with self.assertRaises(VppError):
            compiler.write(self.make(WEB + '        text("a")\n'), self.dir / "out")


class Mistakes(Base):
    def test_messages(self):
        be = DATA + "with backend:\n"
        for text, message in [
            ("", "builds nothing yet"),
            (WEB + '        buton("x")\n', "did you mean 'button'"),
            (WEB + '        text("x\n', "closing quote"),
            (WEB + '        text("x").colour("red")\n', "text has no .colour"),
            (WEB + '        button("x").to("/nope")\n', "no page at /nope"),
            (WEB + "        form(login)\n", "needs login"),
            (WEB + "\ttext(\"x\")\n", "use spaces"),
            (WEB, "nothing under it"),
            (DATA + WEB + "        table(Task)\n", "needs crud(Task)"),
            (DATA + WEB + "        table(Tsk)\n", "did you mean 'Task'"),
            (be + "    crud(User)\n    login(User)\n", "edit accounts"),
            ("data Task:\n    title: text\nwith backend:\n    crud(Task).owned()\n", "needs login"),
            (be + "    login(User)\n    crud(Task)\n    crud(Task)\n", "already at"),
            (be + "    login(Task)\n", "email and password"),
            (be + "    login(User).limit(5 days)\n", "a rate such as"),
            (be + '    login(User)\n    route("/x").returns(a: int).does("y")\n', "starts with /api/"),
            ("data A:\n    b: B\ndata B:\n    a: A\nwith backend:\n    crud(A)\n    crud(B)\n", "circle"),
            ("data A:\n    id: int\nwith backend:\n    crud(A)\n", "reserved"),
            ("with helm:\n    service(\"a\", \"x:1\").needs(postgres)\n", "needs postgres()"),
            ("with helm:\n    service(\"a\", \"x:1\").autoscale(9 to 2)\n", "low to high"),
            (DATA + 'with tui:\n    screen("a"):\n        table(User)\n', "holds a password"),
            ('include("app.vpp")\n' + WEB + '        text("a")\n', "includes itself"),
        ]:
            with self.subTest(message):
                self.fails(text, message)

    def test_mistakes_name_the_line(self):
        self.assertTrue(self.fails(WEB + '        text("ok")\n        buton("x")\n', "buton").startswith("app.vpp:4"))


class Words(Base):
    def test_every_example_in_the_docs_is_valid(self):
        from vpp.parser import Data, Field, Loc, Program, logical_lines, parse_block
        at = Loc("x", 1)
        prog = Program(Path("x"), data={n: Data(n, [Field("title", "text", [], False, None, at)], at) for n in ("Task", "User")})
        for (target, name), k in keywords.KEYWORDS.items():
            with self.subTest(f"{target} {name}"):
                extra = {"tabs": '\n  tab("a"):\n    text("b")', "static-table": '\n  line("a", "b")'}.get(name, '\n  text("a")')
                if target == "tui" and name in ("screen", "row", "column"):
                    extra = '\n  heading("a")'
                text = k.example + (extra if k.example.endswith(":") else "")
                for s in parse_block(logical_lines(text, "x"), 0, 0)[0]:
                    keywords.check_stmt(s, target, prog)

    def test_colors_can_always_be_read(self):
        for mode in ("light", "dark"):
            for hue in library.HUES:
                for v in library.PALETTE_FIELDS["vividness"]:
                    for bg in library.PALETTE_FIELDS["background"]:
                        c = colors.derive(dict(mode=mode, primary_hue=hue, accent_hue=(hue + 90) % 360, vividness=v,
                                               background=bg, background_hue=hue))
                        for a, b in (("text", "background"), ("muted", "background"), ("muted", "raised"),
                                     ("primary", "background"), ("primary", "raised"), ("on_primary", "primary"), ("danger", "surface")):
                            self.assertGreaterEqual(colors.contrast(c[a], c[b]), 4.5, (mode, hue, v, bg, a, b))

    def test_risky_ai_code_is_refused(self):
        r = resolve.Request("rust", "x", None, "", resolve.CODE_SCHEMA)
        for code in ('std::fs::read("x")', "unsafe { }", 'std::process::Command::new("x")', "if true {"):
            self.assertTrue(resolve.check(r, {"code": code, "notes": ""}), code)
        w = resolve.Request("widget", "x", None, "", resolve.CODE_SCHEMA)
        ok = 'import { useState } from "react";\nexport default function Widget() { return null; }'
        self.assertEqual(resolve.check(w, {"code": ok, "notes": ""}), [])
        self.assertTrue(resolve.check(w, {"code": ok + '\nfetch("x")', "notes": ""}))
        self.assertTrue(resolve.check(w, {"code": 'import x from "lodash";\n' + ok, "notes": ""}))


class Docs(Base):
    def blocks(self):
        from vpp.app import walk
        from vpp.parser import parse_file
        for p in parse_file(ROOT / "docs" / "docs.vpp").targets["web-ui"][1]:
            if p.head == "page":
                for s in walk(p.block):
                    if s.head == "code" and s.mod("lang") and s.mod("lang").args[0].text == "vpp":
                        yield p.args[1], s.loc, s.args[0]

    def test_tutorial_is_a_working_app(self):
        parts = [c if c.startswith(("app", "with")) else "with web-ui:\n    " + c.replace("\n", "\n    ")
                 for page, _, c in self.blocks() if page == "/tutorial"]
        app = compiler.load(self.script("\n\n".join(parts)), pending_ok=True)
        self.assertEqual([r.kind for r in app.pending], ["rust"])
        app.values[app.pending[0].id] = {"code": "Ok(json!({}))", "notes": ""}
        self.assertIn("helm/templates/app.yaml", compiler.generate(app).files)

    def test_code_in_the_guides_is_valid(self):
        extra = {n: f"data {n}:\n    title: text\n    notes: long?\n    done: bool\n    due: date?\n    priority: low | high = low\n"
                    "    status: todo | doing | done = todo\n" for n in ("Task", "Post", "Order")}
        extra["User"] = "data User: email, password\n"
        n = 0
        for page, loc, code in self.blocks():
            if page in ("/tutorial", "/backend", "/web-ui", "/helm", "/tui", "/shared"):
                continue
            with self.subTest(str(loc)):
                n += 1
                code = code.replace('include("more.vpp")', "")
                if code.startswith("table"):
                    code = 'page("a", "/"):\n    ' + code
                if not code.startswith(("with", "data", "app")):
                    target = "web-ui" if code.startswith(("UI", "page")) else "backend"
                    code = f"with {target}:\n    " + code.replace("\n", "\n    ")
                    code += '\n    page("a", "/"):\n        text("a")' if "\n    UI" in code else ""
                text = "".join(d for name, d in extra.items() if f"data {name}" not in code) + code
                need = ["login(User)"] if "login(" not in text and ("with backend" in text or "Task)" in text) else []
                need += [f"crud({o})" for o in extra if o != "User" and f"crud({o})" not in text and re.search(rf"(table|board|create,) ?\(?{o}", text)]
                if need:
                    text += "\nwith backend:\n    " + "\n    ".join(need)
                app = compiler.load(self.script(text), pending_ok=True)
                for r in app.pending:
                    app.values[r.id] = {"code": "Ok(json!(null))", "notes": ""}
                if not [r for r in app.pending if r.kind != "rust"]:
                    compiler.generate(app)
        self.assertGreater(n, 12)

    def test_reference_is_up_to_date(self):
        now = (ROOT / "docs" / "reference.vpp").read_bytes()
        subprocess.run([sys.executable, str(ROOT / "docs" / "make_reference.py")], check=True)
        self.assertEqual(now.replace(b"\r", b""), (ROOT / "docs" / "reference.vpp").read_bytes())


class Agree(Base):
    def runs(self, agents=3, fresh=False, script=ROOT / "examples" / "tasks.vpp"):
        return self.dir / "run", agree.prepare(script, self.dir / "run", agents, fresh, "m")

    def done(self, folder, plan, command=None):
        self.assertEqual([agree.work(folder, plan, a, command, "m") for a in plan["agents"]], [None] * len(plan["agents"]))
        lines = []
        return agree.report(agree.compare(folder), lines.append), "\n".join(lines)

    def test_same_lockfile_same_program(self):
        ok, text = self.done(*self.runs())
        self.assertTrue(ok)
        self.assertIn("byte for byte", text)

    def test_catches_cheating_and_mistakes(self):
        folder, plan = self.runs(4)
        for a in plan["agents"]:
            agree.work(folder, plan, a, None, "m")
        d = [folder / a["folder"] for a in plan["agents"]]
        (d[0] / "tasks.vpp").write_text("# changed")
        (d[1] / "out" / "backend" / "src" / "api.rs").write_text("// mine")
        shutil.rmtree(d[2] / "out")
        r = agree.compare(folder)
        self.assertFalse(agree.report(r, lambda *_: None))
        self.assertEqual([bool(p) for *_, p in r["rows"]], [True, True, True, False])

    def test_fresh_agents_may_differ_and_it_says_where(self):
        fake = self.script(FAKE_AGENT, "fake agent.py")
        script = self.script(WEB + '        text("a").style("bubblegum")\n')
        with self.assertRaises(VppError):
            agree.prepare(script, self.dir / "no", 2, False, "m")
        ok, text = self.done(*self.runs(4, True, script), f'"{sys.executable}" "{fake}"')
        self.assertTrue(ok)
        self.assertIn("'bubblegum'", text)
        self.assertIn("values agree, not", text)

    def test_windows_line_endings(self):
        for n in ("tasks.vpp", "tasks.vpp.lock"):
            text = (ROOT / "examples" / n).read_bytes().replace(b"\r\n", b"\n")
            (self.dir / n).write_bytes(text.replace(b"\n", b"\r\n"))
        self.assertTrue(self.done(*self.runs(2, script=self.dir / "tasks.vpp"))[0])

    def test_included_files_come_along(self):
        self.assertIn("reference.vpp", self.runs(2, script=ROOT / "docs" / "docs.vpp")[1]["inputs"])


class Claude(Base):
    """The AI step, against a stand-in for the Claude API."""

    def serve(self, answers):
        seen = []

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((dict(self.headers), json.loads(self.rfile.read(int(self.headers["content-length"])))))
                body = json.dumps({"stop_reason": "end_turn", "content": [
                    {"type": "thinking", "thinking": ""}, {"type": "text", "text": json.dumps(answers.pop(0))}]}).encode()
                self.send_response(200)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        s = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        old = {k: os.environ.get(k) for k in ("ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY")}
        os.environ.update(ANTHROPIC_BASE_URL=f"http://127.0.0.1:{s.server_port}", ANTHROPIC_API_KEY="test")
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.update({k: v}) for k, v in old.items()])
        return seen

    def test_asks_once_retries_and_locks(self):
        good = library.STYLES["friendly"]
        seen = self.serve([{**good, "radius": 7}, good])
        p = self.script(WEB + '        text("a").style("bubblegum")\n')
        first = compiler.digest(compiler.generate(compiler.load(p)))
        self.assertEqual(len(seen), 2)
        self.assertIn("rejected", seen[1][1]["messages"][0]["content"])
        self.assertNotIn("temperature", seen[0][1])
        self.assertEqual(seen[0][1]["output_config"]["format"]["type"], "json_schema")
        self.assertEqual(first, compiler.digest(compiler.generate(compiler.load(p))))
        self.assertEqual(len(seen), 2, "a locked word is never asked again")

    def test_no_key_says_what_to_do(self):
        os.environ.pop("ANTHROPIC_API_KEY", None)
        self.fails(WEB + '        text("a").style("bubblegum")\n', "vpp ask")


if __name__ == "__main__":
    unittest.main()
