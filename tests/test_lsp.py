"""The language server, spoken to the way an editor does it."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
TEXT = '''app("Demo")

data User: email, password
data Task:
    title: text
    done: bool

with backend:
    login(User)
    crud(Task).owned()

with web-ui:
    UI.palette("ocean")
    page("Home", "/"):
        form(login)
        button("Go").to("/list")
    page("List", "/list").private():
        table(Task).columns(title)
'''


class Editor:
    def __init__(self, folder):
        self.p = subprocess.Popen([sys.executable, "-m", "vpp", "lsp"], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.n, self.uri, self.told = 0, (Path(folder) / "app.vpp").resolve().as_uri(), []
        self.hello = self.ask("initialize", {})

    def send(self, m):
        b = json.dumps({"jsonrpc": "2.0", **m}).encode()
        self.p.stdin.write(b"Content-Length: %d\r\n\r\n" % len(b) + b)
        self.p.stdin.flush()

    def get(self):
        size = int(self.p.stdout.readline().split(b":")[1])
        self.p.stdout.readline()
        return json.loads(self.p.stdout.read(size))

    def ask(self, method, params):
        self.n += 1
        self.send({"id": self.n, "method": method, "params": params})
        while (m := self.get()).get("id") != self.n:
            self.told.append(m)
        return m.get("result")

    def show(self, text):
        self.text = text
        self.send({"method": "textDocument/didOpen", "params": {"textDocument": {"uri": self.uri, "text": text}}})
        return self.get()["params"]["diagnostics"]

    def at(self, what, mark):
        """Asks about the place of | in mark, for example 'page("Ho|me"'."""
        i = self.text.index(mark.replace("|", "")) + mark.index("|")
        line = self.text.count("\n", 0, i)
        return self.ask("textDocument/" + what, {"textDocument": {"uri": self.uri}, "position": {"line": line, "character": i - self.text.rfind("\n", 0, i) - 1}})

    def names(self, mark):
        return [x["label"] for x in self.at("completion", mark)["items"]]

    def close(self):
        self.ask("shutdown", {})
        self.send({"method": "exit"})
        self.p.communicate(timeout=10)
        return self.p.returncode


class Lsp(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir, self.e = Path(d.name), Editor(d.name)
        self.addCleanup(lambda: self.assertEqual(self.e.close(), 0))

    def test_good_script_has_no_errors(self):
        self.assertEqual(self.e.show(TEXT), [])

    def test_every_mistake_is_shown_at_its_word(self):
        d = self.e.show(TEXT.replace("button(", "buton(").replace(".owned", ".ownd"))
        self.assertEqual(sorted(x["range"]["start"]["line"] for x in d), [9, 15])
        r = next(x for x in d if "buton" in x["message"])["range"]
        self.assertEqual((r["start"]["character"], r["end"]["character"]), (8, 13))
        fix = self.e.ask("textDocument/codeAction", {"textDocument": {"uri": self.e.uri}, "range": r, "context": {"diagnostics": d}})
        self.assertIn("Change to 'button'", [f["title"] for f in fix])

    def test_mistakes_that_need_the_whole_script(self):
        self.assertIn("no page at /lost", self.e.show(TEXT.replace('.to("/list")', '.to("/lost")'))[0]["message"])

    def test_one_file_of_a_project(self):
        (self.dir / "main.vpp").write_text('app("P")\ninclude("data.vpp")\ninclude("back.vpp")\ninclude("web.vpp")\n')
        (self.dir / "data.vpp").write_text("data User: email, password\ndata Task:\n    title: text\n")
        (self.dir / "back.vpp").write_text('with backend:\n    login(User)\n    crud(Task).owned()\n    route("/api/n").method(get).returns(n: int).does("count")\n')
        self.e.uri = (self.dir / "web.vpp").as_uri()
        text = 'with web-ui:\n    page("Home", "/"):\n        form(login)\n    page("List", "/list").private():\n        table(Task).columns(title)\n'
        (self.dir / "web.vpp").write_text(text)
        self.assertEqual([d for d in self.e.show(text) if d["severity"] == 1], [])
        self.assertTrue(self.e.at("definition", "table(Ta|sk)")["uri"].endswith("data.vpp"))
        d = self.e.show(text.replace("title)", "titel)"))
        self.assertIn(4, [x["range"]["start"]["line"] for x in d])
        self.e.show(text + '        stat("Tasks", "/api')
        self.assertIn("/api/n", self.e.names('stat("Tasks", "/api|'))

    def test_extras_on_their_own_line(self):
        self.e.show('with web-ui:\n    page("Home", "/"):\n        button("Go")\n            .to("/")\n            .st')
        self.assertIn("style", self.e.names('            .st|'))

    def test_icon_names(self):
        self.e.show('with web-ui:\n    page("Home", "/"):\n        icon-button(tra')
        self.assertIn("trash", self.e.names("icon-button(tra|"))

    def test_completion(self):
        self.e.show(TEXT)
        self.assertIn("crud", self.e.names("    crud|(Task)"))
        self.assertNotIn("page", self.e.names("    crud|(Task)"))
        self.assertEqual(set(self.e.names("    page|(\"Home\"")), {"page", "UI"})
        self.assertIn("table", self.e.names("        table|(Task)"))
        self.assertIn("owned", self.e.names("crud(Task).ow|ned"))
        self.assertIn("title", self.e.names("columns(ti|tle"))
        self.assertIn("Task", self.e.names("table(Ta|sk"))
        self.assertIn("/list", self.e.names('.to("/l|ist'))
        self.assertIn("midnight", self.e.names('UI.palette("oc|ean'))
        self.assertIn("date", self.e.names("    title: te|xt"))
        self.assertIn("layout", self.e.names("UI.pal|ette"))
        self.assertIn("helm", self.e.names("with back|end"))
        self.assertIn("with tui", self.e.names("dat|a User"))

    def test_hover_and_definition(self):
        self.e.show(TEXT)
        text = self.e.at("hover", "    lo|gin(User)")["contents"]["value"]
        self.assertIn("Accounts, sign-in", text)
        self.assertIn("Argon2id", text)  # what the compiler decided for this line
        self.assertIn("Each row belongs", self.e.at("hover", ".ow|ned")["contents"]["value"])
        self.assertEqual(self.e.at("definition", "table(Ta|sk)")["range"]["start"]["line"], 3)
        self.assertEqual(self.e.at("definition", '.to("/li|st")')["range"]["start"]["line"], 16)

    def test_outline_and_formatting(self):
        self.e.show(TEXT.replace("    crud(Task).owned()", "    crud(Task).owned()   ") + "\n\n")
        got = self.e.ask("textDocument/documentSymbol", {"textDocument": {"uri": self.e.uri}})
        self.assertEqual([x["name"] for x in got], ["User", "Task", "with backend", "with web-ui"])
        self.assertEqual(self.e.ask("textDocument/formatting", {"textDocument": {"uri": self.e.uri}})[0]["newText"], TEXT)

    def test_half_typed_lines_never_break_it(self):
        for i in range(0, len(TEXT), 7):
            cut = TEXT[:i]
            self.e.show(cut)
            p = {"textDocument": {"uri": self.e.uri}, "position": {"line": cut.count("\n"), "character": len(cut) - cut.rfind("\n") - 1}}
            for what in ("completion", "hover", "definition", "documentSymbol"):
                self.e.ask("textDocument/" + what, p)
        self.assertEqual(self.e.show(TEXT), [])

    def test_ai_words_are_notes_not_errors(self):
        d = self.e.show(TEXT.replace("    crud(Task).owned()", '    crud(Task).owned()\n    route("/api/n").returns(n: int).does("count my tasks")'))
        self.assertEqual([x["severity"] for x in d], [3])


if __name__ == "__main__":
    unittest.main()
