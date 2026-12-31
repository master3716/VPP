"""Run with: python -m unittest discover tests"""
import argparse
import contextlib
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from vpp import agents, agree, broker, cli, colors, compiler, deps, draft, keywords, library, parts, pg, pick, race, resolve, review, testing
from vpp import __version__, editor, project, update
from vpp.parser import VppError

ROOT = Path(__file__).parent.parent
SCRIPTS = sorted((ROOT / "examples").glob("*.vpp")) + [ROOT / "examples" / "game-night" / "main.vpp", ROOT / "docs" / "main.vpp"]
DATA = "data User: email, password\ndata Task:\n    title: text\n    done: bool\n    status: a | b = a\n"
WEB = 'with web-ui:\n    page("Home", "/"):\n'

FAKE_AGENT = """import json, random, sys
q = sys.stdin.read()
s = json.loads(q[q.index("schema:") + 7:])
print("Sure!", json.dumps({k: random.choice(v["enum"]) for k, v in s["properties"].items()}))
"""

FAKE_TEAM = """import json, pathlib, sys
q = sys.stdin.read()
if "You are a reviewer" in q:
    print(json.dumps({"reason": "x", "verdict": "wrong" if "BAD" in q else "pass", "suggestion": "say it better" if "BAD" in q else ""}))
else:
    seen = pathlib.Path(__file__).with_name("seen")
    print(json.dumps({"code": "/* GOOD */ Ok(json!(null))" if seen.exists() else "/* BAD */ Ok(json!(null))", "notes": ""}))
    seen.touch()
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        old = dict(os.environ)  # the tests never see the agent or key of whoever runs them
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(old)))
        os.environ.pop("ANTHROPIC_API_KEY", None)
        os.environ["VPP_CONFIG"] = str(self.dir / "config")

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
        app = compiler.load(self.script(project.single("notes")))
        self.assertIn("web/src/main.tsx", compiler.generate(app).files)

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


class Pictures(Base):
    SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1">\n</svg>\n'

    def test_pictures_are_built_in_and_reach_every_agent(self):
        (self.dir / "images").mkdir()
        (self.dir / "images" / "a.svg").write_text(self.SVG, newline="")
        p = self.script('UI.logo("images/a.svg")\n' + WEB + '        image("images/a.svg", "A").size(30)\n')
        first = compiler.digest(compiler.generate(compiler.load(p)))
        self.assertEqual(review.gate(p, show=lambda *_: None)[1]["fingerprint"], first)
        (self.dir / "images" / "a.svg").write_text(self.SVG.replace("\n", "\r\n"), newline="")
        self.assertEqual(first, compiler.digest(compiler.generate(compiler.load(p))))

    def test_picture_mistakes(self):
        for name, message in (("no.svg", "cannot find"), ("../a.svg", "outside"), ("a.exe", "not a picture")):
            self.fails(WEB + f'        image("{name}", "A")\n', message)


class Projects(Base):
    def setUp(self):
        super().setUp()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.dir)

    def quiet(self, *a):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            project.init(*a)
        return out.getvalue()

    def test_every_kind_needs_no_ai_and_compiles(self):
        for kind in ("app", "site", "tui"):
            self.quiet("my-" + kind, kind)
            app = compiler.load(self.dir / ("my-" + kind) / "main.vpp", pending_ok=True)
            self.assertEqual(app.pending, [])
            self.assertEqual(app.prog.name, "My " + kind)
            compiler.generate(app)

    def test_it_is_only_a_start(self):
        self.quiet("shop", "app")
        made = sorted(str(p.relative_to(self.dir / "shop")).replace(os.sep, "/") for p in (self.dir / "shop").rglob("*"))
        self.assertEqual(made, [".gitignore", "backend.vpp", "data.vpp", "images", "main.vpp", "pages", "pages/home.vpp", "tests.vpp"])
        app = compiler.load(self.dir / "shop" / "main.vpp")
        self.assertEqual((dict(app.models), list(app.prog.targets)), ({}, ["web-ui"]))
        self.assertLess(sum(len(p.read_text().splitlines()) for p in (self.dir / "shop").rglob("*.vpp")), 15)

    def test_init_here_leaves_other_files_alone(self):
        (self.dir / ".gitignore").write_text("mine")
        self.quiet(None, "site")
        self.assertEqual((self.dir / ".gitignore").read_text(), "mine")
        with self.assertRaisesRegex(VppError, "already exists"):
            self.quiet(None, "site")

    def test_init_never_writes_over_a_script(self):
        (self.dir / "data.vpp").write_text("# mine")
        with self.assertRaisesRegex(VppError, "data.vpp already exists"):
            self.quiet(None, "app")
        self.assertFalse((self.dir / "main.vpp").exists())

    def test_projects_do_not_share_a_build_folder(self):
        names = [project.build_folder(self.dir / d / "main.vpp").name for d in ("My Shop!", "blog", "\u05e9\u05dc\u05d5\u05dd")]
        self.assertEqual(names, ["my-shop", "blog", "app"])
        self.assertEqual(project.build_folder("notes.vpp").name, "notes")

    def test_the_main_script_is_found(self):
        with self.assertRaisesRegex(VppError, "no main.vpp"):
            project.find()
        self.quiet("shop", "app")
        for where in ("shop", "shop/pages"):
            os.chdir(self.dir / where)
            self.assertEqual(Path(project.find()).resolve(), (self.dir / "shop" / "main.vpp").resolve())
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(Path(project.find("home.vpp")).name, "main.vpp")
        Path("other.vpp").write_text("# not part of it")
        self.assertEqual(project.find("other.vpp"), "other.vpp")


class Update(Base):
    def say(self, newest, *a):
        with mock.patch.object(update, "newest", lambda: newest), contextlib.redirect_stdout(io.StringIO()) as out:
            update.main(*a)
        return out.getvalue()

    def test_what_it_says(self):
        self.assertIn("newest version", self.say(__version__))
        self.assertIn("newest version", self.say("0.0.9"))
        self.assertIn("installed V++ with Python", self.say("99.10.0"))
        with self.assertRaisesRegex(VppError, "not a version"):
            self.say("1.0.0", "latest; rm")


class Neovim(Base):
    def install(self):
        env = {"XDG_CONFIG_HOME": str(self.dir / "config"), "XDG_DATA_HOME": str(self.dir / "data"), "NVIM_APPNAME": "nv"}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(io.StringIO()) as out:
            editor.install("nvim")
        return out.getvalue()

    def test_plain_neovim_gets_no_lazy_file(self):
        self.assertNotIn("lazy.nvim", self.install())
        self.assertFalse((self.dir / "config").exists())

    def test_lazyvim_gets_a_file_that_is_never_written_over(self):
        data = self.dir / "data" / ("nv-data" if os.name == "nt" else "nv")
        plugins = self.dir / "config" / "nv" / "lua" / "plugins"
        (data / "lazy" / "lazy.nvim").mkdir(parents=True)
        self.assertIn("Add this to your list", self.install())
        plugins.mkdir(parents=True)
        self.install()
        self.assertIn("site/pack/vpp/start/vpp", (plugins / "vpp.lua").read_text())
        self.assertTrue((data / "site/pack/vpp/start/vpp/lua/vpp/init.lua").exists())
        (plugins / "vpp.lua").write_text("mine")
        self.install()
        self.assertEqual((plugins / "vpp.lua").read_text(), "mine")


class Roles(Base):
    HEAD = """app("Clubs")
data User: name, email, password
data Club: name
data Score:
    club: Club
    player: text
    points: int = 0
with backend:
"""

    def app(self, *lines, page='        text("a")'):
        return compiler.load(self.script(self.HEAD + "".join(f"    {x}\n" for x in lines) + 'with web-ui:\n    page("Home", "/"):\n' + page + "\n"))

    def test_every_change_is_checked_first(self):
        out = compiler.generate(self.app("login(User).admins()", "crud(Club).public().admins()", "crud(Score).public().follows(club).unique(club, player)",
                                         page="        ranking(Score, by: points, of: club)"))
        api = out.files["backend/src/api.rs"].text()
        for fn, check in (("create_club", "must_be_admin"), ("update_club", "may_change_club(&app, &session, id)"), ("delete_club", "must_be_admin"),
                          ("create_score", "may_change_club(&app, &session, input.club)"), ("update_score", "may_change_club(&app, &session, now)"),
                          ("add_points_to_score", "may_change_club(&app, &session, now)"), ("delete_score", "may_change_club(&app, &session, now)"),
                          ("admins_of_club", "must_be_admin"), ("add_admin_of_club", "must_be_admin"), ("remove_admin_of_club", "must_be_admin")):
            body = api.split(f"pub async fn {fn}(")[1].split("\n}")[0]
            self.assertIn("session: Session", body.split("{")[0], fn)
            self.assertIn(check, body, fn)
            changes = re.search("INSERT|UPDATE|DELETE", body)
            if changes:
                self.assertLess(body.index(check), changes.start(), fn)
        self.assertIn("may_change_club(&app, &session, input.club)", api.split("pub async fn update_score(")[1].split("\n}")[0])
        self.assertNotIn("session", api.split("pub async fn list_scores(")[1].split("{")[0])
        sql = out.files["backend/src/schema.rs"].text()
        self.assertRegex(sql, r'name: "club".*REFERENCES \\"clubs\\"\(id\) ON DELETE CASCADE')
        self.assertIn('unique: &["club", "player"]', sql)

    def test_scripts_without_admins_have_no_trace_of_them(self):
        out = compiler.generate(self.app("login(User)", "crud(Club)"))
        self.assertFalse([n for n, f in out.files.items() if n.startswith("backend/src/") and "is_admin" in f.text()])
        self.assertNotIn("backend/src/roles.rs", out.files)

    def test_mistakes(self):
        for lines, page, message in (
                (["login(User)", "crud(Club).write(admin)"], None, "needs admins"),
                (["login(User).admins()", "crud(Club).admins().write(admin)"], None, "use one of"),
                (["login(User).admins()", "crud(Club).public(write).write(admin)"], None, "cannot be used together"),
                (["login(User).admins()", "crud(Club)", "crud(Score).follows(club)"], None, "needs crud(Club).admins()"),
                (["login(User).admins()", "crud(Club).admins()", "crud(Score).follows(player)"], None, "needs a link"),
                (["login(User).admins().closed()"], None, "able to register"),
                (["login(User)", "crud(Club)"], "        people()", "people needs login"),
                (["login(User)", "crud(Club)"], '        show(admin):\n            text("a")', "show(admin) needs"),
                (["login(User)", "crud(Club)", "crud(Score)"], "        ranking(Score, by: player, of: club)", "counts whole numbers"),
                (["login(User)", "crud(Club)", "crud(Score)"], "        ranking(Score, by: points)", "needs by and of")):
            with self.subTest(message), self.assertRaisesRegex(VppError, re.escape(message)):
                compiler.generate(self.app(*lines, page=page or '        text("a")'))


class LongLines(Base):
    def page(self, body):
        out = self.make(WEB + textwrap.indent(textwrap.dedent(body), " " * 8))
        return re.sub(r'line="[^"]*"', "", out.files["web/src/pages/Page0.tsx"].text().split("return (")[1])

    def test_text_can_be_wrapped(self):
        self.assertEqual(self.page('''
            text("""
                One long
                paragraph.
            """)
            list(
                """First
                thing""",
                "Second",
            )
        '''), self.page('''
            text("One long paragraph.")
            list("First thing", "Second")
        '''))

    def test_a_dot_continues_the_line_above(self):
        self.assertEqual(self.page('''
            button("Go")
                .to("/")
                .style("apple")
            hero("A", "B")
                .align(center):
                text("in it")
        '''), self.page('''
            button("Go").to("/").style("apple")
            hero("A", "B").align(center):
                text("in it")
        '''))

    def test_mistakes(self):
        self.fails(WEB + '        button("Go")\n        .to("/")\n', "indent it more")
        self.fails(WEB + '        text("""a\n\n        b""")\n', "empty line")
        self.fails(WEB + '        button("Go")\n            .too("/")\n', "app.vpp:4")


class Wishes(Base):
    TEXT = ("data User: email, password\ndata Task:\n    title: text\n    due: date?\nwith backend:\n    login(User)\n    crud(Task).owned()\nwith web-ui:\n"
            '    page("Tasks", "/").does("greet people"):\n        form(login)\n        form(register)\n        card("All"):\n            table(Task)\n                .does("mark late tasks")\n')
    CODE = 'import type { Change, Row } from "../lib";\nexport const css = `& tr.late { color: var(--danger); }`;\nexport function change(row: Row): Change { return row.due ? { className: "late" } : {}; }'

    def test_a_wish_is_locked_and_reviewed(self):
        p = self.script(self.TEXT)
        app = compiler.load(p, pending_ok=True)
        page, table = app.pending
        self.assertEqual((page.loc.line, table.loc.line), (9, 14))
        self.assertIn("due (date, such as 2026-12-31, or null)", table.prompt)
        self.assertNotIn("function change", page.prompt)
        self.assertNotIn("password", table.prompt)
        app.lock.put(page, {"code": "export default function Extra({ children }: { children: unknown }) { return children; }", "notes": ""}, "test")
        app.lock.put(table, {"code": self.CODE, "notes": ""}, "test")
        app.lock.save()
        app = compiler.load(p)
        self.assertEqual(len(review.unsealed(app)), 2)  # both have to pass the reviewers
        out = compiler.generate(app)
        text = out.files["web/src/pages/Page0.tsx"].text()
        self.assertIn('<Extra by={Extra1} name="x-1">', text)
        self.assertIn('<Extra by={Extra2} name="x-2" rows>', text)
        self.assertIn("tr.late", out.files["web/src/extras/Extra2.tsx"].text())
        # Moving the line, or changing another part, does not ask again.
        self.script(self.TEXT.replace('        form(register)\n', '        form(register)\n        text("hi")\n'))
        self.assertEqual(compiler.load(p).pending, [])

    def test_what_a_wish_may_not_do(self):
        self.assertEqual(resolve.extra_problems(self.CODE), [])
        for code, message in ((self.CODE.replace("return row", 'fetch("/x"); return row'), "fetch("), (self.CODE.replace("} from", "} from 'x'; import y from"), "only import"),
                              (self.CODE.replace("import type", "import"), "only import"), (self.CODE.replace("; }`", "; } } body { }`"), "braces"),
                              (self.CODE.replace("color: var(--danger)", "background: url(http://x)"), "url("), (self.CODE + "\nexport const other = 1;", "export only"),
                              ("", "export only"), ("export default function Extra() { return null; }", "children")):
            self.assertIn(message, " ".join(resolve.extra_problems(code)), code)

    def test_what_is_not_possible_is_said(self):
        app = compiler.load(self.script(self.TEXT), pending_ok=True)
        with self.assertRaisesRegex(VppError, "not possible with .does..: it cannot sort"):
            resolve.settle(app.pending[1], {"code": "", "notes": "CANNOT: it cannot sort"})


class Edits(Base):
    TEXT = ("data User: email, password\ndata Task:\n    title: text\n    due: date?\nwith backend:\n    login(User)\n    crud(Task).owned()\nwith web-ui:\n"
            '    page("Tasks", "/"):\n        form(login).edit("say hello")\n        table(Task).edit().edit("no lines")\n')

    def test_an_edit_gets_the_part_and_stays_apart_from_editing_rows(self):
        p = self.script(self.TEXT)
        app = compiler.load(p, pending_ok=True)
        login, table = app.pending
        self.assertIn("export function AuthForm(", login.prompt)
        self.assertIn("function FormBox(", login.prompt)
        self.assertIn("due (date, such as 2026-12-31, or null)", table.prompt)
        for r in app.pending:
            code = parts.web(r.part) + ("export const css = `& td { border: 0; }`;\n" if r is table else "")
            self.assertEqual(resolve.check(r, {"code": code, "notes": ""}), [])
            app.lock.put(r, {"code": code, "notes": ""}, "test")
        app.lock.save()
        app = compiler.load(p)
        self.assertEqual(len(review.unsealed(app)), 2)
        page = compiler.generate(app).files["web/src/pages/Page0.tsx"].text()
        self.assertIn('import { AuthForm as Edit1 } from "../edits/Edit1";', page)
        self.assertIn("<Edit2 model={taskModel} canEdit ", page)
        self.assertIn("<Extra by={{ css: css2 }}", page)

    def test_what_an_edit_may_not_do(self):
        good = parts.web("AuthForm")
        for old, new, message in (("setUser(got)", 'api("/api/tasks/1", "DELETE"); setUser(got)', '"/api/tasks/1"'), ('from "../lib"', 'from "../models"', "only import"),
                                  ("export function AuthForm", "export function Other", "export AuthForm"), ("setUser(got)", "const f = api; setUser(got)", "asks the server"),
                                  ("api, ", "api as other, ", "only import"), ("setUser(got)", "document.cookie; setUser(got)", "document.cookie")):
            self.assertIn(old, good)
            self.assertIn(message, " ".join(resolve.edit_problems(good.replace(old, new, 1), "AuthForm")), new)

    def test_edit_needs_a_part_and_a_sentence(self):
        for text, message in ((self.TEXT.replace('.edit("say hello")', ".edit()"), "needs a sentence"), (self.TEXT.replace('"/"):', '"/").edit("x"):'), "no code of its own"),
                              (self.TEXT.replace('.edit().edit("no lines")', '.edit("a").edit("b")'), "used twice")):
            with self.assertRaisesRegex(VppError, message):
                compiler.load(self.script(text), pending_ok=True)


class Suggestions(Base):
    TEXT = Wishes.TEXT

    def test_reviewers_suggest_a_line(self):
        p = self.script(self.TEXT)
        app = compiler.load(p, pending_ok=True)
        for r in app.pending:
            app.lock.put(r, {"code": "export const css = ``;", "notes": ""}, "test")
        app.lock.save()
        app = compiler.load(p)
        votes = {review.seal(r, v): [{"reason": "x", "verdict": "wrong", "suggestion": 'mark "late" tasks'}, {"reason": "x", "verdict": "pass", "suggestion": "no"},
                                     {"reason": "x", "verdict": "unclear", "suggestion": 'mark "late" tasks'}] for r, v in review.written(app)}
        page, table = review.judge(app, votes)
        self.assertEqual(table.count("suggestion:"), 1)
        self.assertIn('14 | .does("mark \\"late\\" tasks")', table)
        self.assertIn('9 | page("Tasks", "/").does("mark \\"late\\" tasks"):', page)
        again = compiler.load(p, pending_ok=True).pending
        self.assertIn("agent 1: x", resolve.AGAIN[again[0].id])  # the next author hears why

    def test_the_author_suggests_what_is_possible(self):
        app = compiler.load(self.script(self.TEXT), pending_ok=True)
        with self.assertRaises(VppError) as e:
            resolve.settle(app.pending[1], {"code": "", "notes": "CANNOT: it cannot sort. TRY: mark late tasks with a label"})
        self.assertIn("it cannot sort.", str(e.exception))
        self.assertIn('change it to:  .does("mark late tasks with a label")', str(e.exception))

    def test_answers_that_keep_failing_end_with_a_better_line(self):
        def ask(r, problems=None):
            return {"sentence": "mark tasks before today"} if r.kind == "reword" else {"code": "", "notes": ""}
        ask.label = "test"
        with self.assertRaises(VppError) as e:
            compiler.load(self.script(self.TEXT), ask)
        self.assertIn('.does("mark tasks before today")', str(e.exception))

    def test_code_that_does_not_compile_is_thrown_away(self):
        p = self.script(self.TEXT)
        app = compiler.load(p, pending_ok=True)
        for r in app.pending:
            app.lock.put(r, {"code": "export const css = ``;", "notes": ""}, "test")
        app.lock.save()
        app = compiler.load(p)
        out = compiler.generate(app)
        ai = compiler.by_ai(out, "web/src/extras/Extra2.tsx", 2, "no such thing")
        self.assertEqual(compiler.by_ai(out, "web/src/pages/Page0.tsx", 1, "x"), [])
        text, = review.broken(app, compiler.NotCompiled("x", ai), None)
        self.assertIn("V005", text)
        self.assertIn("no such thing", text)
        self.assertEqual(len(compiler.load(p, pending_ok=True).pending), 1)


class Terminal(Base):
    TEXT = 'data Task:\n    title: text\n    done: bool\nwith tui:\n    screen("Home"):\n        table(Task).does("mark open ones")\n        stat("All", Task).edit("bigger")\n        widget("a clock")\n'
    DOES = "use crate::engine::*;\npub fn change(row: &Record, now: NaiveDateTime, theme: &Theme) -> Change { Change::default() }"

    def test_the_ai_can_help_in_a_terminal_too(self):
        app = compiler.load(self.script(self.TEXT), pending_ok=True)
        self.assertEqual([r.kind for r in app.pending], ["tui-does", "tui-edit", "tui-widget"])
        does, edit, widget = app.pending
        self.assertIn("Task: title (text); done (bool)", does.prompt)
        self.assertIn("let Item::Stat {", edit.prompt)
        self.assertNotIn("{{", does.prompt + edit.prompt + widget.prompt)
        self.assertEqual(does.problems(self.DOES), [])
        self.assertEqual(edit.problems(parts.terminal("stat")[0]), [])

    def test_what_terminal_code_may_not_do(self):
        does = compiler.load(self.script(self.TEXT), pending_ok=True).pending[0]
        for more, message in (("fn f() { std::fs::read(x); }", "std::fs"), ("use std::process::Command;", "process"), ("use crate::parts::*;", "crate::"), ("fn f() { x.unwrap(); }", "unwrap"),
                              ("fn f() { chrono::Local::now(); }", "time from now"), ("pub fn other() {}", "make only"), ("pub const KEYS: &str = \"x\";", "belong together"),
                              ("pub const KEYS: &str = \"x\"; pub fn f() {}\npub fn key(k: char) { match k { 'q' => 1 } }", "'q' is taken"), ("#[no_mangle] fn f() {}", "#[")):
            self.assertIn(message, " ".join(does.problems(self.DOES + "\n" + more)), more)

    def test_buttons_know_where_they_go(self):
        for line, message in (('button("X").to("Nowhere")', "no screen called"), ('button("X").to("Nowhere").runs("ls")', r"needs .to\(\) or .runs"), ('link("X").to("javascript:alert(1)")', "no screen called"),
                              ('row.edit("x"):\n            text("x")', "no code of its own")):
            with self.assertRaisesRegex(VppError, message):
                app = compiler.load(self.script('with tui:\n    screen("Home"):\n        ' + line + "\n"), pending_ok=True)
                compiler.generate(app)

    def test_every_terminal_word_is_in_the_script_that_gets_compiled(self):
        text = "".join((ROOT / "tests" / "everything" / f"{n}.vpp").read_text(encoding="utf-8") for n in ("terminal", "server"))
        for t, n in keywords.KEYWORDS:
            if t == "tui":
                self.assertRegex(text, rf"(?m)^\s*{n}\b", n)


class Agents(Base):
    def test_the_guide_for_developers_names_every_file(self):
        guide = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        for f in (ROOT / "vpp").glob("*.py"):
            if f.name not in ("__init__.py", "__main__.py", "colors.py", "library.py", "icons.py", "pick.py"):
                self.assertIn(f.name, guide)


class Tools(Base):
    def setUp(self):
        super().setUp()
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        p = mock.patch.dict(os.environ, {"VPP_HOME": str(self.home)})
        p.start()
        self.addCleanup(p.stop)

    def test_a_changed_download_is_refused(self):
        f = self.home / "x"
        f.write_bytes(b"hello")
        good = hashlib.sha256(b"hello").hexdigest()
        self.assertEqual(deps.fetch(f.as_uri(), good, "x"), b"hello")
        with self.assertRaisesRegex(VppError, "damaged"):
            deps.fetch(f.as_uri(), good.replace(good[0], "x"), "x")

    def test_files_stay_in_their_folder(self):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("in/a.txt", "a")
            z.writestr("in/../../b.txt", "b")
            z.writestr("out/c.txt", "c")
        deps.unpack(b.getvalue(), self.home / "to", "in/")
        self.assertEqual([p.name for p in self.home.rglob("*") if p.is_file()], ["a.txt"])

    def test_half_an_installation_is_not_used(self):
        def broken(d):
            (d / "part").write_text("x")
            raise VppError("no internet")
        with self.assertRaises(VppError):
            deps.install("thing", "1", broken)
        self.assertEqual(list((self.home / "tools").iterdir()), [])
        made = deps.install("thing", "1", lambda d: (d / "all").write_text("x"))
        self.assertEqual(deps.install("thing", "1", broken), made)  # it is there, so nothing runs

    def test_projects_do_not_share_data(self):
        self.assertNotEqual(pg.place(self.home / "a" / "app"), pg.place(self.home / "b" / "app"))

    def test_nothing_is_downloaded_when_turned_off(self):
        with mock.patch.dict(os.environ, {"VPP_NO_INSTALL": "1", "PATH": ""}), mock.patch.object(deps, "_npm", None):
            with self.assertRaisesRegex(VppError, "Node.js 22.13 or newer is not installed"):
                deps.npm()


class Stable(Base):
    """Scripts and lockfiles of released versions. They are never changed: a new V++ must not ask about them again."""
    TEXT = "data Task:\n    title: text\nwith backend:\n    crud(Task)\n" + WEB + '        table(Task).edit("no lines")\n        widget("a clock")\n'

    def test_old_scripts_need_no_ai_and_keep_their_approvals(self):
        old = [p for p in (ROOT / "tests" / "stable").rglob("*.vpp") if Path(str(p) + ".lock").exists()]
        self.assertGreater(len(old), 6)
        for p in old:
            with self.subTest(str(p.relative_to(ROOT))):
                app = compiler.load(p, pending_ok=True)
                self.assertEqual([r.word for r in app.pending], [])
                compiler.generate(app)
                was = json.loads(Path(str(p) + ".lock").read_text(encoding="utf-8"))["words"]
                self.assertEqual(sum("review" in e for e in was.values()), sum(not v for v in [r in [x for x, _ in review.unsealed(app)] for r, _ in review.written(app)]))

    def answered(self):
        p = self.script(self.TEXT)
        app = compiler.load(p, pending_ok=True)
        for r in app.pending:
            if r.kind in ("edit", "widget"):
                v = app.lock.put(r, {"code": parts.web("Rows") if r.kind == "edit" else "export default function Widget() { return null; }", "notes": ""}, "me")
                app.lock.words[r.id]["review"] = {"seal": review.seal(r, v), "passed": 3}
        app.lock.save()
        return p

    def test_a_better_part_does_not_ask_again(self):
        p = self.answered()
        with mock.patch.object(parts, "web", lambda name, real=parts.web: real(name) + "// better\n"):
            app = compiler.load(p)
            self.assertEqual(review.unsealed(app), [])
            with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                cli.main(["explain", str(p)])
            self.assertIn("a copy of an older ready-made part", out.getvalue())

    def test_locked_never_asks(self):
        p = self.answered()
        self.addCleanup(setattr, resolve, "LOCKED", False)
        with mock.patch("sys.stdout", new_callable=io.StringIO):
            cli.main(["check", str(p), "--locked"])
        Path(str(p) + ".lock").unlink()
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
            cli.main(["compile", str(p), "--locked", "--out", str(self.dir / "out")])
        self.assertIn("--locked does not ask the AI", err.getvalue())

    def test_again_forgets_one_line(self):
        p = self.answered()
        with mock.patch("sys.stdout", new_callable=io.StringIO):
            cli.main(["again", str(p), "8"])
        self.assertEqual([r.kind for r in compiler.load(p, pending_ok=True).pending], ["widget"])

    def test_a_lockfile_from_the_future(self):
        p = self.answered()
        lock = Path(str(p) + ".lock")
        lock.write_text(lock.read_text(encoding="utf-8").replace('"vpp-lock": 1', '"vpp-lock": 2'), encoding="utf-8")
        with self.assertRaisesRegex(VppError, "newer V"):
            compiler.load(p)


class DataChanges(Base):
    """What a server does with old tables is tested on a real database, in tests/live.py."""

    def test_was(self):
        def app(text):
            return compiler.load(self.script(text))
        a = app("data Todo was Task:\n    name: text was title = \"x\"\nwith backend:\n    crud(Todo)\n")
        out = compiler.generate(a).files["backend/src/schema.rs"].text()
        self.assertIn('name: "todos", was: "tasks"', out)
        self.assertIn('name: "name", was: "title"', out)
        for text, message in (("data A: x was y, y\nwith backend:\n    crud(A)\n", "not possible"), ("data A was B: x\ndata B: y\nwith backend:\n    crud(A)\n    crud(B)\n", "still used")):
            with self.assertRaisesRegex(VppError, message):
                app(text)

    def test_moving_a_line_changes_nothing(self):
        mark = [re.search(r'MARK: &str = "(\w+)"', compiler.generate(compiler.load(self.script(text))).files["backend/src/schema.rs"].text())[1]
                for text in ("data A: x\nwith backend:\n    crud(A)\n", "\n\n# a\ndata A: x\nwith backend:\n    crud(A)\n", "data A: x, y\nwith backend:\n    crud(A)\n")]
        self.assertEqual(mark[0], mark[1])
        self.assertNotEqual(mark[0], mark[2])


class AppTests(Base):
    """The rules of 'with tests:'. tests/live.py runs them on a real server."""
    TEXT = "data User: name, email, password\ndata Task:\n    title: text\n    status: a | b = a\nwith backend:\n    login(User)\n    crud(Task).owned()\nwith tests:\n"

    def test_the_ai_writes_steps_that_are_checked(self):
        p = self.script(self.TEXT + '    test("mine are mine")\n')
        r = [x for x in compiler.load(p, pending_ok=True).pending if x.kind == "test"][0]
        self.assertIn("crud(Task).owned()", r.prompt)
        for code, message in (('as("D")\nadd(Task)', "expects nothing"), ("expect(Tusk)", "no data called"), ('expect(Task, titel: "x")', "no field 'titel'"), ("expect(Task, status: c)", "cannot be 'c'"),
                              ("jobs()\nexpect(Task)", "needs an every"), ('call("/api/x").refused()', "no route"), ("import os", "")):
            bad = resolve.check(r, {"code": code, "notes": ""})
            self.assertTrue(bad)
            self.assertIn(message, bad[0])
        good = {"code": 'as("D")\nadd(Task, title: "x").age(3 days)\nexpect(Task).count(1)', "notes": ""}
        self.assertEqual(resolve.check(r, good), [])
        app = compiler.load(p, pending_ok=True)
        app.lock.put(r, good, "me")
        app.lock.save()
        app = compiler.load(p)
        self.assertEqual([len(steps) for _, steps, _ in testing.tests_of(app)], [3])
        self.assertEqual(len(review.unsealed(app)), 1)  # three agents check the steps too

    def test_mistakes(self):
        for text, message in (('    as("x")\n', "inside a test"), ('    test("a"):\n        wait(2)\n', "a length of time"), ('    test("a"):\n        jobs()\n    test("a"):\n        jobs()\n', "needs an every"),
                              ('    test("a"):\n        add(Task).refuse()\n', "refused"), ('    test("a"):\n        change(Task)\n', "needs new values"), ('    test("a"):\n        expect-mail("x")\n', "needs a mail line")):
            with self.assertRaisesRegex(VppError, message):
                compiler.load(self.script(self.TEXT + text), pending_ok=True)


class SmallQueue(Base):
    def test_messages_wait_for_the_next_start(self):
        b = broker.Broker(self.dir / "q.json")
        b.queues["a"] = broker.Queue()
        b.queues["a"].waiting.append((b"\x90", b"hello"))
        b.stop()
        again = broker.Broker(self.dir / "q.json")
        self.addCleanup(again.stop)
        self.assertEqual(list(again.queues["a"].waiting), [(b"\x90", b"hello")])


@unittest.skipIf(os.name == "nt", "it runs in a Linux container")
class Backups(Base):
    def test_a_backup_never_replaces_another(self):
        """A restore saves the data of now first. In the same second, that once wrote over the backup to restore."""
        tools, saved = self.dir / "bin", self.dir / "saved"
        tools.mkdir()
        saved.mkdir()
        for name, does in (("pg_dump", 'for a; do case $a in --file=*) echo $$ > "${a#--file=}";; esac; done'), ("pg_restore", ":"), ("psql", ":")):
            (tools / name).write_text("#!/bin/sh\n" + does + "\n")
            (tools / name).chmod(0o755)
        text = (ROOT / "vpp/runtime/host/backup.sh").read_text(encoding="utf-8").replace("/backups", str(saved)).replace("@@KEEP@@", "3").replace("@@GAP@@", "86400")
        script = self.script(text, "backup.sh")
        env = {**os.environ, "PATH": f"{tools}:{os.environ['PATH']}"}
        subprocess.run(["sh", str(script), "now"], env=env, check=True, capture_output=True)
        first = next(saved.iterdir())
        was = first.read_text()
        subprocess.run(["sh", str(script), "restore", first.name], env=env, check=True, capture_output=True)
        self.assertEqual(first.read_text(), was)
        self.assertEqual(len(list(saved.glob("*.dump"))), 2)


class NothingTwice(Base):
    PAGE = ('app("X")\ndata Task:\n    title: text\nwith backend:\n    crud(Task)\nwith web-ui:\n    page("Home", "/"):\n'
            '        table(Task).does("add a card above it")\n{}    page("Other", "/other"):\n        form(Task).align(center)\n')

    def load(self, more=""):
        return compiler.load(self.script(self.PAGE.format(more)), pending_ok=True)

    def test_the_ai_sees_the_other_lines(self):
        alone, both = self.load().pending[0], self.load('        card("New"):\n            form(Task)\n').pending[0]
        self.assertEqual(alone.id, both.id)  # nobody is asked again
        self.assertNotIn("ALREADY THERE", alone.prompt)
        self.assertEqual(alone.beside, [])
        self.assertIn('card("New")\n', both.prompt)
        self.assertRegex(both.prompt, r"app.vpp:10: +form\(Task\)\n")
        self.assertEqual(both.beside, ["form(Task)"])
        self.assertNotIn("/other", both.prompt)

    def test_a_new_line_is_reviewed_again_but_not_written_again(self):
        def approve(app):
            got = [{"reason": "ok", "verdict": "pass", "suggestion": ""}] * 3
            self.assertEqual(review.judge(app, {review.seal(r, v): got for r, v in review.unsealed(app)}), [])
        app = self.load()
        r = app.pending[0]
        app.lock.put(r, {"code": "export const css = `& .btn { color: var(--text) }`;", "notes": ""}, "me")
        app.lock.save()
        approve(self.load())
        self.assertEqual(review.unsealed(self.load()), [])
        self.assertEqual(review.unsealed(self.load('        text("Hello")\n')), [])
        more = self.load("        form(Task)\n")
        self.assertEqual((more.pending, len(review.unsealed(more))), ([], 1))
        approve(more)
        self.assertEqual(review.unsealed(self.load("        form(Task)\n")), [])
        self.assertEqual(review.unsealed(self.load()), [])  # a line less makes nothing twice
        old = self.load()
        del old.lock.words[r.id]["review"]["beside"]
        old.lock.save()
        self.assertEqual(review.unsealed(self.load("        form(Task)\n")), [])  # approved by an older V++

    def test_the_same_line_twice(self):
        def said(more):
            return [(w.loc.line, w.msg) for w in self.load(more).warnings]
        self.assertEqual(said('        form(Task)\n        card("New"):\n            form(Task).style("quiet")\n'), [(11, "app.vpp:9 already makes this form, so it is here twice")])
        self.assertEqual(said('        form(Task)\n        table(Task).edit()\n        text("a")\n        text("a")\n'), [])
        self.assertEqual(said('        tabs():\n            tab("A"):\n                form(Task)\n            tab("B"):\n                form(Task)\n'), [])


class Lists(Base):
    DATA = 'app("X")\ndata Task:\n    title: text\n    '

    def load(self, line, rest=""):
        return compiler.load(self.script(self.DATA + line + "\n" + rest))

    def test_the_types(self):
        app = self.load('tags: list(text) = list("a", "it\'s")\n    days: list(mon | tue) = list(tue)\n    marks: list(number)\n    on: list(date)',
                        'with backend:\n    crud(Task)\nwith web-ui:\n    page("H", "/"):\n        form(Task)\nwith tui:\n    screen("H"):\n        form(Task)\n')
        out = compiler.generate(app)
        all_ = {k: f.text() for k, f in out.files.items()}
        rust = "".join(t for k, t in all_.items() if k.startswith("backend/") and k.endswith(".rs"))
        for part in ("Vec<String>", "Vec<f64>", "Vec<NaiveDate>", "at most 200 values", "pick each choice once"):
            self.assertIn(part, rust)
        self.assertIn('Kind::List("choice")', "".join(t for k, t in all_.items() if k.startswith("tui/")))
        self.assertIn("'it''s'", "".join(all_.values()))
        self.assertIn('("mon" | "tue")[]', "".join(t for k, t in all_.items() if k.startswith("web/")))

    def test_mistakes(self):
        for line, message in (("tags: list", "say what is in the list"), ("tags: list(text)?", "needs no ?"), ("tags: list(Task)", "cannot hold links"),
                              ("tags: list(bool)", "cannot hold 'bool'"), ("tags: list(a | a)", "two choices are the same"), ("tags: list(int) = list(1.5)", "cannot have that default"),
                              ("tags: list(a | b) = list(c)", "cannot have that default"), ('tags: list(text) = "a"', "cannot have that default"), ("tags: list(text", "never closed")):
            self.fails(self.DATA + line + "\n" + WEB + '        text("a")\n', message)

    def test_routes_and_compute(self):
        route = 'with backend:\n    route("/api/x").takes(a: list({})){}.returns(b: int).does("count them")\n'
        app = compiler.load(self.script('app("X")\n' + route.format("text", "")), pending_ok=True)
        self.assertIn("a (list(text))", " ".join(str(vars(r)) for r in app.requests))
        self.fails('app("X")\n' + route.format("text", ".method(get)"), "cannot take a list")
        self.fails('app("X")\n' + route.format("Task", ""), "say what is in the list")
        asks = [[r.id for r in compiler.load(self.script(f'app("X")\nwith backend:\n    compute("/api/x").takes(a: {t}).returns(b: int).does("add them")\n'), pending_ok=True).requests] for t in ("ints", "list(int)")]
        self.assertEqual(*asks)  # the same question, so nobody's AI is asked again


class Buttons(Base):
    def test_a_button_may_do_nothing(self):
        out = compiler.generate(compiler.load(self.script(WEB + '        button("Soon")\n        icon-button(trash, "Soon")\n')))
        page = out.files["web/src/pages/Page0.tsx"].text()
        self.assertNotIn("to=", page)
        self.assertNotIn("calls=", page)
        out = compiler.generate(compiler.load(self.script('with tui:\n    screen("Home"):\n        button("Soon")\n')))
        self.assertIn("Go::Nowhere", "".join(f.text() for k, f in out.files.items() if k.startswith("tui/")))


class Icons(Base):
    def test_only_used_icons_are_shipped(self):
        out = compiler.generate(compiler.load(self.script(WEB + '        icon-button(trash, "Delete").to("/")\n')))
        icons = out.files["web/src/icons.tsx"].text()
        self.assertIn('"trash": <svg', icons)
        self.assertEqual(icons.count("<svg"), 1)
        self.assertIn('text={"Delete"}', out.files["web/src/pages/Page0.tsx"].text())
        out = compiler.generate(compiler.load(self.script(WEB + '        text("a")\n')))
        self.assertNotIn("web/src/icons.tsx", out.files)

    def test_mistakes(self):
        for line, message in (('icon-button(trsh, "Delete").to("/")', "did you mean 'trash'"), ('icon-button("trash", "Delete").to("/")', "the name of an icon"),
                              ('icon-button(trash).to("/")', "needs text in quotes"), ('button("X").to("/").calls("/api/x")', "cannot have both .to() and .calls()")):
            self.fails(WEB + f"        {line}\n", message)


class SourceLink(Base):
    def test_it_reaches_the_menu(self):
        out = compiler.generate(compiler.load(self.script('UI.source("https://github.com/you/app")\n' + WEB + '        text("a")\n')))
        self.assertIn('source={{ to: "https://github.com/you/app", label: "GitHub", icon: icons["github"] }}', out.files["web/src/main.tsx"].text())
        out = compiler.generate(compiler.load(self.script('UI.source("https://git.example.com/app")\n' + WEB + '        text("a")\n')))
        self.assertIn('label: "Source code", icon: icons["code"]', out.files["web/src/main.tsx"].text())

    def test_only_web_addresses(self):
        for bad in ("github.com/you/app", "javascript:alert(1)", "https://a b"):
            self.fails(f'UI.source("{bad}")\n' + WEB + '        text("a")\n', "not a web address")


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
        prog = Program(Path("x"), data={n: Data(n, [Field("title", "text", [], False, None, at)], at) for n in ("Task", "User", "Score", "Invoice")})
        prog.data["Invoice"].fields.append(Field("status", "choice", ["open", "paid"], False, None, at))
        for (target, name), k in keywords.KEYWORDS.items():
            with self.subTest(f"{target} {name}"):
                if name == "test":
                    keywords.check_stmt(parse_block(logical_lines(k.example + '\n  as("Dana")', "x"), 0, 0)[0][0], target, prog)
                    continue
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
        for p in parse_file(ROOT / "docs" / "main.vpp").targets["web-ui"][1]:
            if p.head == "page":
                for s in walk(p.block):
                    if s.head == "code" and s.mod("lang") and s.mod("lang").args[0].text == "vpp":
                        yield p.args[1], s.loc, s.args[0]

    def test_tutorial_is_a_working_app(self):
        parts = [c if c.startswith(("app", "with")) else "with web-ui:\n    " + c.replace("\n", "\n    ")
                 for page, _, c in self.blocks() if page == "/ready-made"]
        app = compiler.load(self.script("\n\n".join(parts)), pending_ok=True)
        self.assertEqual([r.kind for r in app.pending], ["rust", "edit", "extra"])
        for r in app.pending:
            app.values[r.id] = {"code": "Ok(json!({}))", "notes": ""}
        self.assertIn("helm/templates/app.yaml", compiler.generate(app).files)

    def test_code_in_the_guides_is_valid(self):
        extra = {n: f"data {n}:\n    title: text\n    notes: long?\n    done: bool\n    due: date?\n    priority: low | high = low\n"
                    "    status: todo | doing | done = todo\n" for n in ("Task", "Post", "Order")}
        extra["User"] = "data User: email, password\n"
        n = 0
        for page, loc, code in self.blocks():
            if page in ("/", "/plan-words"):  # parts of a plan
                continue
            if re.search(r"^with (people|rules|pages):", code, re.M):  # a plan
                with self.subTest(str(loc)):
                    draft.read(code)
                continue
            if page in ("/ready-made", "/plan", "/backend", "/web-ui", "/helm", "/host", "/tui", "/tests", "/shared"):
                continue
            with self.subTest(str(loc)):
                n += 1
                code = re.sub(r'include\("[^"]*"\)|UI\.logo\(.*?\)|\.picture\(.*?\)|image\(.*?\)\.size\(300\)', lambda m: 'text("a")' if m[0][:5] == "image" else "", code)
                if re.fullmatch(r'app\("[^"]*"\)\s*', code):  # a main.vpp that only includes other files
                    continue
                if code.startswith("table"):
                    code = 'page("a", "/"):\n    ' + code
                if not code.startswith(("with", "data", "app")):
                    target = "web-ui" if code.startswith(("UI", "page")) else "backend"
                    code = f"with {target}:\n    " + code.replace("\n", "\n    ")
                    code += '\n    page("a", "/"):\n        text("a")' if "\n    UI" in code else ""
                text = "".join(d for name, d in extra.items() if f"data {name}" not in code and f"was {name}:" not in code) + code
                need = ["login(User)"] if "login(" not in text and ("with backend" in text or "Task)" in text) else []
                need += [f"crud({o})" for o in extra if o != "User" and f"crud({o})" not in text and re.search(rf"(table|board|create,) ?\(?{o}", text)]
                if need:
                    text += "\nwith backend:\n    " + "\n    ".join(need)
                if "\nwith " not in "\n" + text:
                    text += f"\nwith backend:\n    login(User)\n    crud({code.split()[1].strip(':')})\n"
                app = compiler.load(self.script(text), pending_ok=True)
                for r in app.pending:
                    app.values[r.id] = {"code": "Ok(json!(null))", "notes": ""}
                if not [r for r in app.pending if r.kind != "rust"]:
                    compiler.generate(app)
        self.assertGreater(n, 12)

    def test_reference_is_up_to_date(self):
        def now():
            return {p.name: p.read_bytes().replace(b"\r", b"") for p in (ROOT / "docs" / "pages" / "reference").glob("*.vpp")}
        before = now()
        subprocess.run([sys.executable, str(ROOT / "docs" / "make_reference.py")], check=True)
        self.assertEqual(before, now())

    def test_every_page_file_is_included(self):
        folder = ROOT / "docs"
        self.assertEqual({p.resolve() for p in (folder / "pages").rglob("*.vpp")}, project.includes(folder / "main.vpp"))


class Agree(Base):
    def runs(self, count=3, fresh=False, script=ROOT / "examples" / "tasks.vpp"):
        return self.dir / "run", agree.prepare(script, self.dir / "run", count, fresh)

    def done(self, folder, plan, command=None):
        self.assertEqual([agree.work(folder, plan, a, agents.current(command)) for a in plan["agents"]], [None] * len(plan["agents"]))
        lines = []
        return agree.report(agree.compare(folder), lines.append), "\n".join(lines)

    def test_same_lockfile_same_program(self):
        ok, text = self.done(*self.runs())
        self.assertTrue(ok)
        self.assertIn("byte for byte", text)

    def test_catches_cheating_and_mistakes(self):
        folder, plan = self.runs(4)
        for a in plan["agents"]:
            agree.work(folder, plan, a)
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
            agree.prepare(script, self.dir / "no", 2, False)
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
        self.assertIn("pages/reference/web.vpp", self.runs(2, script=ROOT / "docs" / "main.vpp")[1]["inputs"])


class Gate(Base):
    TEXT = ("data User: email, password\ndata Task:\n    title: text\n    done: bool\nwith backend:\n    login(User)\n"
            '    crud(Task).owned()\n    route("/api/open").returns(open: int).does("count my tasks that are not done")\n')

    def written(self, code='Ok(json!({ "open": 1 }))'):
        p = self.script(self.TEXT)
        app = compiler.load(p, pending_ok=True)
        for r in app.pending:
            app.lock.put(r, {"code": code, "notes": ""}, "test")
        app.lock.save()
        return p

    def vote(self, p, *verdicts):
        app = compiler.load(p)
        (r, v), = review.written(app)
        return review.judge(app, {review.seal(r, v): [{"reason": "because", "verdict": x, "suggestion": "" if x == "pass" else "count \"open\" tasks"} for x in verdicts]})

    def refused(self, p, code):
        with self.assertRaises(review.Refused) as e:
            review.gate(p, show=lambda *_: None)
        self.assertIn(f"error[{code}]", str(e.exception))
        self.assertIn("app.vpp:8", str(e.exception))

    def test_no_review_no_build(self):
        self.refused(self.written(), "V001")

    def test_all_three_must_agree(self):
        p = self.written()
        self.assertIn("V001", self.vote(p, "pass", "pass")[0])
        self.assertIn("V003", self.vote(p, "pass", "pass", "unclear")[0])
        self.refused(p, "V001")
        self.assertEqual(self.vote(p, "pass", "pass", "pass"), [])
        app, passed = review.gate(p, show=lambda *_: None)
        self.assertEqual((passed["agents"], passed["reviewed"]), (4, 1))

    def test_wrong_code_is_thrown_away(self):
        p = self.written()
        self.assertIn("V002", self.vote(p, "pass", "wrong", "pass")[0])
        self.assertEqual(len(compiler.load(p, pending_ok=True).pending), 1)

    def test_changing_the_code_voids_the_seal(self):
        p = self.written()
        self.vote(p, "pass", "pass", "pass")
        lock = compiler.lock_path(p)
        lock.write_text(lock.read_text(encoding="utf-8").replace('\\"open\\": 1', '\\"open\\": 2'), encoding="utf-8")
        self.refused(p, "V001")

    def test_bad_code_is_rejected_written_again_and_approved(self):
        fake = self.script(FAKE_TEAM, "team.py")
        p, said = self.script(self.TEXT), []
        app, passed = review.gate(p, agents.current(f'"{sys.executable}" "{fake}"'), show=said.append)
        self.assertEqual(passed["reviewed"], 1)
        self.assertIn("GOOD", review.written(app)[0][1]["code"])
        self.assertTrue(any("found a mistake" in x for x in said))
        self.assertEqual(review.gate(p, show=said.append)[1], passed)  # approved once, so nobody is asked again

    def test_fewer_agents_are_refused(self):
        with self.assertRaises(VppError):
            review.gate(self.written(), agents=2)

    def test_compiling_takes_the_pass_away(self):
        p, out = self.written(), self.dir / "out"
        app = compiler.load(p)
        compiler.write(compiler.generate(app), out)
        review.write_pass(out, {})
        compiler.write(app.out, out)
        self.assertFalse((out / review.PASSED).exists())
        self.assertIn(f"COPY {review.PASSED}", app.out.files["Dockerfile"].text())

    def test_everything_in_the_repository_may_ship(self):
        for s in SCRIPTS:
            with self.subTest(s.name):
                review.gate(s, show=lambda *_: None)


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
        os.environ.update(ANTHROPIC_BASE_URL=f"http://127.0.0.1:{s.server_port}", ANTHROPIC_API_KEY="test")
        return seen

    def test_asks_once_retries_and_locks(self):
        good = library.STYLES["friendly"]
        seen = self.serve([{**good, "radius": 7}, good])
        p = self.script(WEB + '        text("a").style("bubblegum")\n')
        first = compiler.digest(compiler.generate(compiler.load(p, agents.current())))
        self.assertEqual(len(seen), 2)
        self.assertIn("rejected", seen[1][1]["messages"][0]["content"])
        self.assertNotIn("temperature", seen[0][1])
        self.assertEqual(seen[0][1]["output_config"]["format"]["type"], "json_schema")
        self.assertEqual(first, compiler.digest(compiler.generate(compiler.load(p))))
        self.assertEqual(len(seen), 2, "a locked word is never asked again")

    def test_no_key_says_what_to_do(self):
        self.fails(WEB + '        text("a").style("bubblegum")\n', "vpp compiler agent")


COMPUTE = 'with backend:\n    compute("/api/sum").takes(values: ints).returns(total: int).does("the sum of the values, 0 for none")\n'
SUM_C = """#include <stddef.h>
#include <stdint.h>
int32_t compute_sum(const int64_t *in_values, size_t in_values_len, int64_t *out_total) {
    uint64_t t = 0;
    for (size_t i = 0; i < in_values_len; i++) t += (uint64_t)in_values[i];
    *out_total = (int64_t)t;
    return 0;
}
"""
SUM = {"c": SUM_C, "cpp": SUM_C.replace("int32_t compute_sum", 'extern "C" int32_t compute_sum').replace("*out_total) {", "*out_total) noexcept {"),
       "rust": "pub fn compute_sum(in_values: &[i64]) -> Option<(i64,)> {\n    Some((in_values.iter().fold(0, |a, b| a.wrapping_add(*b)),))\n}\n", "notes": ""}


@unittest.skipUnless(all(race.tool(x) for x in race.LANGS), "needs C, C++ and Rust compilers")
class Race(Base):
    TYPES = ("compute_sum", [("values", "ints")], [("total", "int")])

    def go(self, **change):
        return race.race({**SUM, **change}, *self.TYPES)

    def test_right_versions_all_run(self):
        w = self.go()
        self.assertEqual((set(w["race"]["times_ns"]), w["race"]["out"]), (set(race.LANGS), {}))

    def test_slow_version_loses(self):
        slow = SUM["rust"].replace("    Some", "    let mut x = 1u64;\n    for i in 0..20_000_000u64 { x = std::hint::black_box(x ^ i); }\n    if x == 7 { return None; }\n    Some")
        self.assertNotEqual(self.go(rust=slow)["language"], "rust")

    def test_wrong_version_is_outvoted(self):
        w = self.go(c=SUM_C.replace("t = 0;", "t = 1;"))
        self.assertIn("wrong answer", w["race"]["out"]["c"])
        self.assertNotEqual(w["language"], "c")

    def test_version_that_does_not_compile_is_out(self):
        self.assertIn("does not compile", self.go(cpp=SUM["cpp"].replace("uint64_t t", "nonsense t"))["race"]["out"]["cpp"])

    @unittest.skipUnless(sys.platform == "linux" and not os.environ.get("VPP_BARE"), "needs the memory checker")
    def test_reading_past_the_end_is_caught(self):
        self.assertIn("memory", self.go(c=SUM_C.replace("i < in_values_len", "i <= in_values_len"))["race"]["out"]["c"])

    def test_no_majority_stops_the_build(self):
        with self.assertRaises(VppError) as e:
            self.go(c=SUM_C.replace("t = 0;", "t = 1;"), rust=SUM["rust"].replace("fold(0", "fold(2"))
        self.assertIn("no majority", str(e.exception))

    def test_answer_races_locks_and_builds_the_same(self):
        p = self.script(COMPUTE)
        app = compiler.load(p, pending_ok=True)
        (req,) = app.pending
        value, bad = resolve.settle(req, SUM)
        self.assertIsNone(bad)
        app.lock.put(req, value, "test")
        app.lock.save()
        files = compiler.generate(compiler.load(p)).files
        end = {"rust": "rs"}.get(value["language"], value["language"])
        self.assertIn(f"backend/src/compute/compute_sum.{end}", files)
        self.assertEqual("backend/build.rs" in files, value["language"] != "rust")
        (r, v), = review.written(compiler.load(p))
        self.assertNotEqual(review.seal(r, v), review.seal(r, {**v, "language": "c" if v["language"] != "c" else "cpp"}))


class RaceRules(Base):
    def test_risky_code_never_runs(self):
        for lang, code in (("c", SUM_C + '#include <stdio.h>'), ("c", SUM_C.replace("t = 0;", 't = 0; system("x");')), ("c", "extern int x;" + SUM_C),
                           ("cpp", SUM["cpp"].replace("t = 0;", 't = 0; asm("");')), ("cpp", SUM_C), ("rust", "unsafe {}" + SUM["rust"]), ("rust", "fn other() {}")):
            self.assertTrue(race.problems(lang, code, "compute_sum"), code[:40])
        for lang in race.LANGS:
            self.assertEqual(race.problems(lang, SUM[lang], "compute_sum"), [])

    def test_inputs_are_always_the_same(self):
        t = [("a", "numbers"), ("b", "text"), ("c", "int")]
        self.assertEqual(race.pack([v for _, v in race.cases(t)], t), race.pack([v for _, v in race.cases(t)], t))

    def test_mistakes(self):
        self.fails(COMPUTE.replace(".takes(values: ints)", ""), "needs .takes()")
        self.fails(COMPUTE.replace("total: int", "total: text"), "cannot use 'text'")
        self.fails(COMPUTE.replace("compute(", "route("), "only works in what compute takes")


FAKE_CLI = """import json, os, sys
a, home = sys.argv[1:], os.path.dirname(os.path.abspath(__file__))
flag = os.path.join(home, "signed-in")
open(os.path.join(home, "calls"), "a").write(json.dumps([a, os.getcwd()]) + chr(10))
if a[:2] == ["auth", "status"]:
    print(json.dumps({"loggedIn": os.path.exists(flag)}))
elif a[:2] == ["auth", "login"]:
    open(flag, "w").close()
elif "-p" in a:
    q = sys.stdin.read()
    print("Here you go: " + json.dumps({"answer": 42} if "6 times 7" in q else %s))
else:
    sys.exit(3)
""" % json.dumps(library.STYLES["friendly"])


class ChoosingAnAgent(Base):
    def install(self):
        """A stand-in for the claude command."""
        d = self.dir / "bin"
        d.mkdir()
        (d / "fake.py").write_text(FAKE_CLI)
        if os.name == "nt":
            (d / "claude.cmd").write_text(f'@"{sys.executable}" "%~dp0fake.py" %*\n')
        else:
            (d / "claude").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{d}/fake.py" "$@"\n')
            (d / "claude").chmod(0o755)
        os.environ["PATH"] = str(d) + os.pathsep + os.environ["PATH"]
        return d

    def quiet(self, *a, **k):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            agents.setup(*a, **k)
        return out.getvalue()

    def test_needs_a_sign_in_first(self):
        self.install()
        with self.assertRaises(VppError) as e:
            self.quiet("claude", "claude-opus-5-6")
        self.assertIn("not signed in", str(e.exception))
        self.assertIsNone(agents.current())

    def test_choose_then_compile(self):
        d = self.install()
        (d / "signed-in").touch()
        self.assertIn("It works", self.quiet("claude", "claude-opus-5-6"))
        now = agents.current()
        self.assertEqual(now.label, "claude/claude-opus-5-6")
        p = self.script(WEB + '        text("a").style("bubblegum")\n')
        app = compiler.load(p, now)
        app.lock.save()
        self.assertIn('"by": "claude/claude-opus-5-6"', compiler.lock_path(p).read_text())
        args, folder = json.loads((d / "calls").read_text().splitlines()[-1])
        self.assertEqual(args[args.index("--tools") + 1], "")  # the agent gets no tools
        self.assertNotEqual(Path(folder).resolve(), self.dir.resolve())  # and does not see the project
        self.assertEqual(agents.current(model="other").model, "other")

    def command(self, name, code):
        d = self.dir / "bin"
        d.mkdir(exist_ok=True)
        (d / f"{name}.py").write_text("import json, os, sys\nhome = os.path.dirname(os.path.abspath(__file__))\n" + code)
        if os.name == "nt":
            (d / f"{name}.cmd").write_text(f'@"{sys.executable}" "%~dp0{name}.py" %*\n')
        else:
            (d / name).write_text(f'#!/bin/sh\nexec "{sys.executable}" "{d}/{name}.py" "$@"\n')
            (d / name).chmod(0o755)
        os.environ["PATH"] = str(d) + os.pathsep + os.environ["PATH"]
        return d

    AGY = """
if sys.argv[1:] == ["models"]:
    print("gemini-4-neon-high      Gemini Neon (High)")
    print("gemini-3.1-pro-high     Gemini 3.1 Pro (High)")
elif len(sys.argv) == 1:
    open(os.path.join(home, "in"), "w").close()
elif not os.path.exists(os.path.join(home, "in")):
    sys.exit("Error: authentication required")
else:
    assert json.loads(sys.stdin.readline())["message"]["content"].startswith("What is 6")
    print(json.dumps({"event": "init"}))
    print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": json.dumps({"answer": 42})}}))
"""

    def test_antigravity(self):
        d = self.command("agy", self.AGY)
        self.assertEqual(agents.AGENTS["antigravity"].models(), ["gemini-4-neon-high", "gemini-3.1-pro-high"])
        with self.assertRaisesRegex(VppError, "authentication required"):
            self.quiet("antigravity", "gemini-4-neon-high")
        # In a terminal it offers to sign in, and tries again.
        with mock.patch.object(pick, "interactive", lambda: True), mock.patch.object(pick, "choose", lambda *a: "Yes"):
            self.assertIn("It works", self.quiet("antigravity", "gemini-4-neon-high"))
        self.assertTrue((d / "in").exists())
        self.assertEqual(agents.current().label, "antigravity/gemini-4-neon-high")

    def test_gemini_cli_that_google_closed(self):
        said = ["IneligibleTierError: This client is no longer supported for Gemini Code Assist for individuals.",
                "please migrate to the Antigravity suite of products: https://antigravity.google",
                "    at throwIneligibleOrProjectIdError (file:///C:/Users/A%20B/chunk.js:310176:11)"]
        self.command("gemini", f"sys.exit({chr(10).join(said)!r})\n")
        with mock.patch.object(pick, "interactive", lambda: True), self.assertRaises(VppError) as e:
            self.quiet("gemini", "auto")
        self.assertIn("no longer lets personal accounts", str(e.exception))
        self.assertIn("antigravity", e.exception.hint)

    def test_reasons_are_readable(self):
        self.assertEqual(agents.reason("Loading\nError: quota is used up\n    at f (file:///x.js:1:2)\n    at node:internal/x\n"), "Error: quota is used up")

    def test_gemini_api(self):
        seen = []

        class Google(http.server.BaseHTTPRequestHandler):
            def reply(self, code, body):
                self.send_response(code)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def do_GET(self):
                if self.headers["x-goog-api-key"] != "good":
                    return self.reply(400, {"error": {"message": "API key not valid."}})
                self.reply(200, {"models": [{"name": f"models/{n}", "supportedGenerationMethods": m} for n, m in (
                    ("gemini-9-flash", ["generateContent"]), ("gemini-9-image", ["generateContent"]), ("embedding-1", ["embedContent"]))]})

            def do_POST(self):
                seen.append((self.path, json.loads(self.rfile.read(int(self.headers["content-length"])))))
                self.reply(200, {"candidates": [{"finishReason": "STOP", "content": {"parts": [
                    {"text": "hm", "thought": True}, {"text": json.dumps({"answer": 42})}]}}]})

            def log_message(self, *a):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Google)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = {"GOOGLE_GEMINI_BASE_URL": f"http://127.0.0.1:{server.server_port}", "no_proxy": "127.0.0.1", "GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""}
        with mock.patch.dict(os.environ, env):
            agent = agents.AGENTS["gemini-api"]
            with mock.patch("getpass.getpass", lambda *_: "bad"), contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(VppError, "not valid"):
                agent.login()
            self.assertFalse(agent.signed_in())
            with mock.patch("getpass.getpass", lambda *_: "good"), contextlib.redirect_stdout(io.StringIO()):
                agents.main(argparse.Namespace(action="login", name="gemini-api"))  # before any agent is set
            self.assertEqual(agent.models(), ["gemini-9-flash"])
            self.assertIn("It works", self.quiet("gemini-api", "gemini-9-flash"))
            self.assertEqual(seen[0][0], "/v1beta/models/gemini-9-flash:generateContent")

    def test_a_broken_agent_is_not_saved(self):
        with self.assertRaises(VppError):
            self.quiet("custom", command=f'"{sys.executable}" -c "print(1)"')
        self.assertIsNone(agents.current())

    def test_unknown_and_missing_agents(self):
        os.environ["PATH"] = str(self.dir)
        for name, message in (("cluade", "did you mean 'claude'"), ("codex", "npm install")):
            with self.assertRaises(VppError) as e:
                self.quiet(name)
            self.assertIn(message, str(e.exception))

    def test_keys_are_private(self):
        agents.write("credentials.json", {"claude-api": "secret"}, secret=True)
        if os.name != "nt":
            self.assertEqual((agents.config_dir() / "credentials.json").stat().st_mode & 0o777, 0o600)
        self.assertTrue(agents.AGENTS["claude-api"].signed_in())

    def test_picker(self):
        options, state = ["openai/gpt", "anthropic/opus", "anthropic/sonnet"], ("", 0, None)
        for key in [*"anth", "down", "enter"]:
            state = pick.step(options, state[0], state[1], key)
        self.assertEqual(state[2], "anthropic/sonnet")
        self.assertIsNone(pick.step(options, "zzz", 0, "enter")[2])
        self.assertEqual(pick.step(options, "ab", 1, "back"), ("a", 0, None))


if __name__ == "__main__":
    unittest.main()
