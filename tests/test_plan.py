"""Plans: the language, the questions, the draft and the check of a running app."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from vpp import cli, draft, gaps, lsp, plan, probe, work  # noqa: E402
from vpp.parser import VppError  # noqa: E402

DATA = 'app("X")\n\ndata Note:\n    title: text\n    state: open | done = open\n    amount: int\n\n'
PEOPLE = "with people:\n    sign-up(anyone)\n    role(admin)\n\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def rules(self, *lines, data=DATA, people=PEOPLE):
        return draft.read(data + people + "with rules:\n" + "".join(f"    {x}\n" for x in lines or ['decided("nothing")']))

    def fails(self, message, *lines, **more):
        with self.assertRaises(VppError) as e:
            self.rules(*lines, **more)
        self.assertIn(message, str(e.exception))

    def vpp(self, *args, ok=True):
        """Runs a command in the test folder. Returns what it printed."""
        out, here = io.StringIO(), os.getcwd()
        os.chdir(self.dir)
        try:
            with redirect_stdout(out), redirect_stderr(out):
                cli.main(list(args))
            code = 0
        except SystemExit as e:
            code = e.code or 0
        finally:
            os.chdir(here)
        self.assertEqual(code == 0, ok, out.getvalue())
        return out.getvalue()


class Language(Base):
    def test_mistakes(self):
        for message, line in (("nobody that this plan knows", "see(Note).by(boss)"), ("a new row has no owner yet", "add(Note).by(owner)"), ("say who can see it", "see(Note)"),
                              ("cannot stand next to others", "see(Note).by(everyone, admin)"), ("has no field 'titel'", "see(Note, titel).by(owner)"), ("state cannot be gone", "freeze(Note).when(state: gone)"),
                              ("title is not a number", "range(Note, title).from(0)"), ("give the smallest", "range(Note, amount)"), ("there is no data called", "see(Notes).by(owner)")):
            with self.subTest(line):
                self.fails(message, line)
        self.fails("already says who can see this", "see(Note).by(owner)", "see(Note).by(admin)")
        self.fails("says there are none", "see(Note).by(owner)", people="with people:\n    sign-up(nobody)\n")
        self.fails("cannot be in a plan", "see(Note).by(owner)", people=PEOPLE + "with backend:\n    crud(Note)\n")
        circle = DATA + "data Page:\n    note: Note\n    above: Page?\n\n"
        self.fails("wait for the other", "see(Page).by(above)", data=circle)

    def test_shared_rows(self):
        data = 'app("X")\ndata User: name\ndata Team: name\ndata Member:\n    team: Team\n    person: User\ndata Task:\n    team: Team\n    title: text\n'
        p = self.rules("see(Team).by(owner, Member)", "see(Task).by(team)", "delete(Task).by(owner, team-owner)", data=data)
        self.assertEqual(plan.who_words(p, p.data["Team"], ["owner", "Member"]), "whoever added the team and the people in its members")
        self.assertEqual(plan.who_words(p, p.data["Task"], ["team-owner"]), "whoever added its team")

    def test_a_plan_is_not_a_ready_made_app(self):
        (self.dir / "main.vpp").write_text(DATA + PEOPLE, encoding="utf-8")
        for command in ("review", "compile", "gate", "explain"):
            self.assertIn("is a plan", self.vpp(command, ok=False))

    def test_the_editor_shows_what_is_open(self):
        path = self.dir / "main.vpp"
        path.write_text(DATA + PEOPLE + "with rules:\n    see(Note).by(boss)\n", encoding="utf-8")
        text = path.read_text(encoding="utf-8")
        doc = lsp.Doc(path.as_uri(), text, {})
        with self.subTest("open"):
            self.assertTrue(any("nobody that this plan knows" in p[2] for p in doc.problems))
            doc = lsp.Doc(path.as_uri(), text.replace("boss", "owner"), {})
            self.assertTrue(any("Who can add a note?" in p[2] and p[1] == 3 for p in doc.problems))


class Questions(Base):
    def keys(self, p):
        return [q.key for q in gaps.questions(p)]

    def test_what_is_missing_is_asked(self):
        self.assertEqual(self.keys(draft.read(DATA + "with pages:\n    page(\"A\")\n")), ["accounts"])
        self.assertEqual(self.keys(self.rules()), ["add:Note", "see:Note", "edit:Note", "freeze:Note", "range:Note.amount"])

    def test_every_answer_closes_its_question(self):
        """Whatever people choose, V++ can read the plan and does not ask the same again."""
        start = 'app("X")\n\ndata User: name, email, phone: text?\n' + DATA.split("\n", 2)[2] + "data Comment:\n    note: Note\n    text: text\n    phone: text\n"
        for n in range(6):
            text, asked = start, set()
            for _ in range(60):
                qs = gaps.questions(draft.read(text))
                if not qs:
                    break
                q = qs[0]
                self.assertNotIn(q.key, asked)
                asked.add(q.key)
                _, target, lines = q.choices[min(n, len(q.choices) - 1)]
                text = plan.add_lines(text, target, lines)
            self.assertEqual(gaps.questions(draft.read(text)), [], n)

    def test_the_careful_answer_does_not_make_an_app_useless(self):
        q = next(q for q in gaps.questions(self.rules("add(Note).by(admin)")) if q.key == "see:Note")
        self.assertEqual(q.choices[0][2], ["see(Note).by(signed-in)"])

    def test_a_state_on_the_way_is_not_the_last_one(self):
        """An invoice is sent and then paid. One that freezes when it is sent can never be paid."""
        for options, last in (("draft | sent | paid", "paid"), ("open | approved | shipped | cancelled", "shipped"), ("planned | done | cancelled", "done"), ("new | cancelled", "cancelled")):
            with self.subTest(options):
                p = draft.read('app("X")\ndata Bill:\n    state: ' + options + "\n" + PEOPLE + "with rules:\n    change(Bill).by(owner)\n")
                q = next(q for q in gaps.questions(p) if q.key == "freeze:Bill")
                self.assertEqual(q.choices[0][2], [f"freeze(Bill).when(state: {last})"])

    def test_two_answers_never_mean_the_same(self):
        """Everyone with an account sees every customer, so "whoever can see its customer" is the same people."""
        data = 'app("X")\ndata Customer: name\ndata Bill:\n    customer: Customer\n    title: text\n'
        rules = ("add(Customer).by(signed-in)", "change(Customer).by(owner)", "delete(Customer).by(owner)")
        for who, there in (("signed-in", False), ("owner", True)):
            for q in gaps.questions(self.rules(f"see(Customer).by({who})", *rules, data=data)):
                if q.key in ("add:Bill", "see:Bill"):
                    self.assertEqual("Whoever can see its customer" in [c[0] for c in q.choices], there, (who, q.key))

    def test_every_role_can_be_chosen(self):
        """In a school with a parent and a teacher, the teacher must be among the choices too."""
        p = self.rules(people="with people:\n    sign-up(anyone)\n    role(parent)\n    role(teacher)\n")
        for q in gaps.questions(p):
            if q.key in ("add:Note", "edit:Note", "see:Note"):
                with self.subTest(q.key):
                    said = [c[0] for c in q.choices]
                    self.assertTrue(any("every teacher" in x.lower() for x in said), said)
                    self.assertEqual(len(said), len(set(said)))

    def test_private_fields(self):
        p = self.rules("see(User).by(signed-in)", data='app("X")\ndata User: name, email, phone: text\n')
        self.assertIn("private:User.phone", self.keys(p))
        p = self.rules("see(User).by(signed-in)", 'decided("Everyone with an account may see the phone of an account")', data='app("X")\ndata User: name, phone: text\n')
        self.assertNotIn("private:User.phone", self.keys(p))

    def test_lines_go_into_their_block(self):
        self.assertEqual(plan.add_lines("with rules:\n  a()\n\n# end\nwith pages:\n  b()\n", "rules", ["c()"]), "with rules:\n  a()\n  c()\n\n# end\nwith pages:\n  b()\n")
        self.assertEqual(plan.add_lines("x\n", "rules", ["c()"]), "x\n\nwith rules:\n    c()\n")


class Draft(Base):
    def agent(self, *plans):
        """A command that answers with these plans, one after the other."""
        (self.dir / "answers.json").write_text(json.dumps(plans), encoding="utf-8")
        (self.dir / "agent.py").write_text("import json, sys\nq = sys.stdin.read()\na = json.load(open('answers.json'))\njson.dump(a[1:], open('answers.json', 'w'))\n"
                                           "open('asked.txt', 'a').write(q)\nprint(json.dumps({'plan': a[0], 'notes': 'I left out who may join.'}))\n", encoding="utf-8")
        return f'"{sys.executable}" agent.py'

    def test_from_a_sentence_to_a_plan(self):
        good = 'app("Notes")\n\ndata Note:\n    title: text\n\nwith pages:\n    page("Notes", "/").shows("my notes")\n'
        said = self.vpp("plan", "a page for my notes", "--with", self.agent('app("Notes")\nwith rules:\n    see(Nothing).by(owner)\n', good))
        self.assertIn("I left out who may join.", said)
        self.assertIn("Who can make an account?", said)
        asked = (self.dir / "asked.txt").read_text(encoding="utf-8")
        self.assertIn("a page for my notes", asked)
        self.assertIn("Your last answer was rejected", asked)
        self.assertIn("vpp check", (self.dir / "VPP.md").read_text(encoding="utf-8"))
        self.assertIn("sign-up(anyone)", self.vpp("plan", "--answer", "accounts=2"))
        self.assertIn("there is no open question", self.vpp("plan", "--answer", "accounts=2", ok=False))
        got = json.loads(self.vpp("plan", "--json"))
        self.assertEqual([q["id"] for q in got["questions"]], ["add:Note", "see:Note", "edit:Note"])
        self.vpp("plan", "--careful")
        self.assertEqual(json.loads(self.vpp("plan", "--json"))["questions"], [])
        self.assertIn("There is no door.json yet", self.vpp("check"))
        self.assertIn("brief.md", self.vpp("build"))
        self.assertIn("Whoever added the note can see a note.", (self.dir / ".vpp" / "brief.md").read_text(encoding="utf-8"))

    def test_a_file_is_not_a_wish(self):
        """vpp check takes a file, so people write vpp plan FILE too. That must never reach the agent as a wish."""
        (self.dir / "other.vpp").write_text(DATA + PEOPLE, encoding="utf-8")
        self.assertIn("Who can add a note?", self.vpp("plan", "other.vpp", "--with", "exit 1"))
        self.assertIn("there is no file nope.vpp", self.vpp("plan", "nope.vpp", "--with", "exit 1", ok=False))

    def test_a_lost_rule_is_shown(self):
        old = DATA + PEOPLE + "with rules:\n    see(Note).by(owner)\n    delete(Note).by(nobody)\n"
        new = DATA + PEOPLE + "with rules:\n    see(Note).by(signed-in)\n"
        self.assertEqual(draft.lost(old, new), ["see(Note).by(owner)  ->  see(Note).by(signed-in)", "delete(Note).by(nobody)  is gone"])

    def test_files_of_others_are_left_alone(self):
        (self.dir / "AGENTS.md").write_text("My own rules.\n", encoding="utf-8")
        self.vpp("init")
        self.assertEqual((self.dir / "AGENTS.md").read_text(encoding="utf-8"), "My own rules.\n")
        self.assertIn("still empty", self.vpp("check", ok=False))


# A mistake in tests/plan/app.py -> the rules that must fail because of it.
LEAKS = {
    "": [], "anyone-invites": ["add(Member)"], "change": ["change(Project)", "change(Project, phase)"], "choice": ["phase:"], "delete-frozen": ["freeze(Project)"],
    "emails": ["see(User, email)"], "frozen": ["freeze(Project)"], "guest": ["see(User)", "see(Project)", "see(Task)"], "hidden-field": ["see(Project, budget)"], "list": ["see(Project)"],
    "one-field": ["change(Project, phase)"], "open-sign-up": ["sign-up(invited)"], "outsider": ["see(Project)", "see(Member)", "see(Task)"], "pretends": ["change(Project, phase)"],
    "makes-self-admin": ["role(admin)"], "others-name": ["see(Project)"],
    "range": ["range(Project, budget)"], "says-no-but-does": ["delete(Project)"], "broken-address": ["see(Project)"],
}


def check(folder, leak="", *more):
    r = subprocess.run([sys.executable, "-m", "vpp", "check", str(folder), "--json", *more], cwd=ROOT, env={**os.environ, "LEAK": leak}, capture_output=True, text=True, encoding="utf-8", timeout=240)
    return json.loads(r.stdout) if r.stdout else r.stderr


class Pages(Base):
    def test_sentences_are_english(self):
        self.assertEqual([plan.an(w) for w in ("amount", "price", "hour", "user", "order line")], ["an amount", "a price", "an hour", "a user", "an order line"])

    def test_a_number_on_a_page_is_not_part_of_another(self):
        """A price of 5 is not on a page that shows 50, 1.5 or 2035."""
        p = draft.read('app("X")\ndata Tool:\n    name: text\n    price: number\n' + PEOPLE + "with rules:\n    see(Tool).by(everyone)\n")
        d = p.data["Tool"]
        w = probe.World.__new__(probe.World)
        w.plan, w.cast = p, []
        w.door = type("Door", (), {"data": {"Tool": {"see": {"send": "GET /"}}}})()
        ann = type("Ann", (), {"account": True, "roles": set()})()
        row = probe.Row(d, "9", ann, {"name": "mark1", "price": 7})
        for page, new in (("mark1 <b>50</b>", None), ("mark1 <b>1.5</b>", None), ("mark1 <b>7</b> since 2035", False), ("mark1 <b>5</b>", True), ("mark1 costs 5.", True), ("mark1 <b>$5.00</b>", True), ("mark1 <b>-5</b>", None)):
            with self.subTest(page):
                w.look = lambda *_, page=page: [(probe.Reply(200, page), "GET /")]
                self.assertEqual(w.has(row, d.fields[1], 5), new)
        for value, page, yes in ((1234, "1,234.00", True), (1234, "1.234,00 €", True), (1234, "1 234", True), (1234, "11,234", False), (1234, "1,234,567", False), (-1, "-1.00", True), (-1, "1", False),
                                 ("paid", "unpaid", False), ("paid", "<b>paid</b>", True), ("2035-01-02", "2035-01-02T10:00", True), ("2035-01-02", "2035-01-021", False)):
            with self.subTest(page, value=value):
                self.assertEqual(probe.on_page(value, page), yes)


class Check(Base):
    def app(self, name="plan"):
        """A test app, started with this Python."""
        shutil.copytree(ROOT / "tests" / name, self.dir / "app", ignore=shutil.ignore_patterns("keepers.txt"))
        door = json.loads((self.dir / "app" / "door.json").read_text(encoding="utf-8").replace("python3 ", json.dumps(f'"{sys.executable}" ')[1:-1]))
        self.save(door)
        return self.dir / "app"

    def save(self, door):
        (self.dir / "app" / "door.json").write_text(json.dumps(door), encoding="utf-8")

    def test_every_mistake_is_found(self):
        app = self.app()
        with ThreadPoolExecutor(4) as pool:
            got = dict(zip(LEAKS, pool.map(lambda leak: check(app, leak), LEAKS)))
        for leak, rules in LEAKS.items():
            with self.subTest(leak or "an app without mistakes"):
                self.assertIsInstance(got[leak], dict, got[leak])
                self.assertEqual(got[leak]["ok"], not rules, got[leak]["results"])
                want = "unproven" if leak == "broken-address" else "broken"
                for rule in rules:
                    self.assertTrue(any(r["state"] == want and r["rule"].startswith(rule) for r in got[leak]["results"]), (rule, got[leak]["results"]))

    def test_the_mistake_says_what_happened(self):
        r = next(r for r in check(self.app(), "says-no-but-does")["results"] if r["rule"].startswith("delete(Project)"))
        self.assertEqual(r["what"], "Ben, with an account, deleted Ann's project")
        self.assertRegex(r["request"], r"^DELETE /projects/\d+$")
        self.assertTrue(r["answer"].startswith("403"))  # it said no, and did it
        self.assertTrue(any("does not accept a budget of -1" in r["what"] for r in check(self.dir / "app", "", "--all")["results"]))

    def test_an_app_with_pages_and_forms(self):
        """It answers 200 when it says no, so only what people see afterwards counts."""
        app = self.app("plan-forms")
        got = check(app)
        self.assertTrue(got["ok"], got["results"])
        self.assertTrue(any("in another person's name" in x for x in got["not_checked"]))
        for leak, rule in (("others-requests", "see(Request)"), ("in-a-comment", "see(Request)"), ("delete", "delete(Tool)"), ("edit", "change(Tool)"), ("price", "range(Tool, price)")):
            with self.subTest(leak):
                got = check(app, leak)["results"]
                self.assertEqual({r["rule"].split(".")[0] for r in got}, {rule})
                if leak == "in-a-comment":
                    self.assertIn("<!-- mark", got[0]["answer"])

    def test_another_row_with_the_same_number_is_no_leak(self):
        """Ben sees his own budget. When Ann's is the same number, V++ said that he saw hers, in about one of 6000 checks."""
        app, value = self.app(), probe.World.value
        plan_ = work.of(app / "main.vpp")
        same = lambda w, d, f, by, links: 42 if f.name == "budget" else value(w, d, f, by, links)  # noqa: E731
        os.environ["LEAK"] = ""
        self.addCleanup(os.environ.pop, "LEAK", None)
        for leak, said in (("", []), ("hidden-field", ["Mia, with an account, saw the budget of Ann's project"])):
            os.environ["LEAK"] = leak
            with self.subTest(leak or "an app without mistakes"), mock.patch.object(probe.World, "value", same):
                self.assertEqual([r.what for r in probe.check(plan_, app)[0] if r.state != "holds"], said)

    def test_an_app_with_only_numbers(self):
        """Every small number is on every page, rooms have the same ids as bookings, and a page that says no answers 200."""
        app = self.app("plan-numbers")
        text = (app / "main.vpp").read_text(encoding="utf-8")
        for name in ("JSON", "PRIVATE"):
            self.addCleanup(os.environ.pop, name, None)
        fee = ["Ben, with an account, saw the fee of Ann's booking"]
        both = lambda did: [f"{who}, {did} Ann's booking" for who in ("Ben, with an account", "Librarian, with the role librarian")]  # noqa: E731
        seen = [*both("saw"), "Librarian, with the role librarian, saw the fee of Ann's booking"]
        for private, leaks in (("", {"": [], "fee": fee, "loose-fee": fee, "change": both("changed"), "delete": both("deleted")}), ("1", {"": [], "list": seen, "page": seen, "delete": both("deleted")})):
            (app / "main.vpp").write_text(text.replace("see(Booking).by(signed-in)", "see(Booking).by(owner)").replace("owner, librarian", "owner") if private else text, encoding="utf-8")
            for as_json in ("", "1"):
                os.environ.update(JSON=as_json, PRIVATE=private)
                with ThreadPoolExecutor(4) as pool:
                    got = list(pool.map(lambda leak: check(app, leak), leaks))
                for (leak, said), g in zip(leaks.items(), got):
                    with self.subTest(leak or "an app without mistakes", json=as_json, private=private):
                        self.assertEqual([r["what"] for r in g["results"]], said)
        for as_json in ("", "1"):
            os.environ["JSON"] = as_json
            self.assertEqual({r["rule"].split(",")[0] for r in check(app, "range")["results"]}, {"range(Booking", "range(Room"})

    def test_what_cannot_be_compared_is_not_called_safe(self):
        """No second row can be made. A value inside another row is not Ann's, and a value next to the rows may be hers."""
        p = work.of(self.app() / "main.vpp")
        w, d = probe.World.__new__(probe.World), p.data["Project"]
        w.plan, w.door = p, probe.Door(self.dir / "app" / "door.json", p)
        w.compare = mock.Mock(side_effect=probe.Broken("no"))
        row, budget = probe.Row(d, 7, None, {"budget": 42}), next(f for f in d.fields if f.name == "budget")
        for body, held, sure in (([{"id": 8, "budget": 42}], None, False), ([{"id": 8}, {"budget": 42}], None, None), ([{"id": 7, "budget": 42}], True, None), ([{"id": 7, "budget": 41}], False, False), ([{"id": 42}], False, False)):
            with self.subTest(body):
                reply = probe.Reply(200, json.dumps(body))
                self.assertIs(w.holds(reply, row, "budget"), held)
                if held is None:
                    self.assertIs(w.sure(mock.Mock(), row, [budget], "list", reply), sure)
        for a, b, yes in (("2031-05-03", "2031-05-03T00:00:00.000Z", True), ("2031-05-03T10:00:00Z", "2031-05-03T10:00:00+00:00", True), ("2031-05-03", "2031-05-04", False), ("2031-05-03", "2031-05-03T10:00:00Z", False), (5, "5.0", True), ("a", "a", True)):
            self.assertEqual(probe.same(a, b), yes, (a, b))

    def test_an_answer_that_repeats_the_address(self):
        """"There is no mark1" shows nothing that the person did not send."""
        p = work.of(self.app("plan-names") / "main.vpp")
        w, d = probe.World.__new__(probe.World), p.data["Recipe"]
        w.plan, w.door = p, probe.Door(self.dir / "app" / "door.json", p)
        row = probe.Row(d, "mark1", None, {"title": "mark1"})
        for status, asked, seen in ((404, "GET /recipes/mark1", False), (404, "GET /recipes", True), (200, "GET /recipes/mark1", True)):
            reply = probe.Reply(status, "there is no mark1")
            reply.asked = asked
            self.assertEqual(w.holds(reply, row), seen, (status, asked))

    def test_an_app_where_names_are_addresses(self):
        """A new title gives a recipe a new address, and a new nick gives a person a new token. Neither is a broken rule."""
        app = self.app("plan-names")
        got = check(app, "", "--all")
        self.assertTrue(got["ok"], [r for r in got["results"] if r["state"] != "holds"])
        self.assertTrue(any(r["what"] == "Ann can change their own recipe" for r in got["results"]))
        for leak, said in (("edit", "Ben, with an account, changed Ann's recipe"), ("delete", "Ben, with an account, deleted Ann's recipe"), ("remark", "Ben, with an account, deleted Ann's remark")):
            with self.subTest(leak):  # one mistake, one sentence, and nothing that is not true
                self.assertEqual([r["what"] for r in check(app, leak)["results"]], [said])
        door = json.loads((app / "door.json").read_text(encoding="utf-8"))
        del door["data"]["User"]["change"]["keep"]
        self.save(door)
        got = [(r["state"], r["what"]) for r in check(app)["results"]]  # the door is wrong, and not the app. One sentence says so
        self.assertEqual([x[0] for x in got], ["unproven"], got)
        self.assertIn("no longer knows Ann", got[0][1])

    def test_a_refusal_for_another_reason_proves_nothing(self):
        """When nobody can add a recipe, nobody can add one in the name of someone else either. That says nothing about the rule."""
        got = check(self.app("plan-names"), "no-recipes", "--all")["results"]
        self.assertFalse([r for r in got if r["state"] == "holds" and "in Ben's name" in r["what"]])

    def test_an_admin_by_sign_up(self):
        app = self.app()
        text = (app / "main.vpp").read_text(encoding="utf-8").replace("sign-up(invited)", "sign-up(anyone)")
        (app / "main.vpp").write_text(text, encoding="utf-8")
        door = json.loads((app / "door.json").read_text(encoding="utf-8"))
        door["people"]["join"] = [{**door["people"]["open"][0], "keep": {"user_id": "id"}}, door["people"]["join"][2]]
        self.save(door)
        self.assertTrue(check(app, "open-sign-up")["ok"])
        os.environ["LEAK2"] = "1"
        self.addCleanup(os.environ.pop, "LEAK2")
        self.assertEqual([r["what"] for r in check(app, "open-sign-up")["results"]], ["Mallory made an account and made herself admin with it"])

    def test_an_app_that_wants_the_newest_version(self):
        """Ann changes a project and then the admin does. An app that refuses old versions is right, and the admin has seen the new one."""
        app = self.app()
        os.environ["VERSIONS"] = "1"
        self.addCleanup(os.environ.pop, "VERSIONS")
        door = json.loads((app / "door.json").read_text(encoding="utf-8"))
        door["data"]["Project"]["see"]["keep"] = {"version": "version"}
        door["data"]["Project"]["change"]["headers"] = {"If-Match": "{version}"}
        self.save(door)
        got = check(app)
        self.assertTrue(got["ok"], got["results"])
        for leak, rule in (("change", "change(Project)"), ("says-no-but-does", "delete(Project)"), ("frozen", "freeze(Project)")):
            with self.subTest(leak):
                self.assertTrue(any(r["state"] == "broken" and r["rule"].startswith(rule) for r in check(app, leak)["results"]))

    def test_a_token_of_someone_else_proves_nothing(self):
        """Ben may not see Ann's project. With the token from Ann's page he is refused for the token, which hides that he could change it."""
        app = self.app()
        os.environ["FORMS"] = "1"
        self.addCleanup(os.environ.pop, "FORMS")
        door = json.loads((app / "door.json").read_text(encoding="utf-8"))
        door["data"]["Project"]["see"]["keep"] = {"form": "form"}
        door["data"]["Project"]["change"]["headers"] = {"X-Form": "{form}"}
        text = (app / "main.vpp").read_text(encoding="utf-8")
        for plan_, name in ((text, "others see it too"), (text.replace("see(Project).by(owner, Member, admin)", "see(Project).by(owner)").replace("change(Project, phase).by(owner, admin)", "change(Project, phase).by(owner)"), "only Ann sees it")):
            (app / "main.vpp").write_text(plan_, encoding="utf-8")
            self.save(door)
            with self.subTest(name):
                got = check(app, "change")
                self.assertFalse(got["ok"])
                self.assertTrue(any(r["state"] == "unproven" and "looks like a token" in r["what"] for r in got["results"]), got["results"])

    def test_a_door_to_nowhere_proves_nothing(self):
        app = self.app()
        door = json.loads((app / "door.json").read_text(encoding="utf-8"))
        door["data"]["Task"]["delete"] = {"send": "DELETE /nothing/{id}"}
        door["data"]["Task"].pop("change")
        self.save(door)
        got = check(app)
        self.assertFalse(got["ok"])
        self.assertTrue(any(r["rule"].startswith("delete(Task)") for r in got["results"]))
        self.assertTrue(any("does not say how to change" in r["what"] for r in got["results"]))

    def test_an_app_that_does_not_start_says_why(self):
        app = self.app()
        (app / "app.py").write_text("raise SystemExit('the database is missing')", encoding="utf-8")
        self.assertIn("the database is missing", check(app))

    def test_other_servers_are_left_alone(self):
        app = self.app()
        door = json.loads((app / "door.json").read_text(encoding="utf-8"))
        del door["start"]
        door["url"] = "https://example.com"
        self.save(door)
        self.assertIn("is not on this computer", check(app))
        door["url"], door["start"] = "http://localhost:{port}", f'"{sys.executable}" app.py'
        door["data"]["Task"]["list"] = {"send": "GET https://example.com/tasks"}
        self.save(door)
        self.assertIn("not the app's own address", json.dumps(check(app)))

    def test_both_addresses_of_localhost(self):
        """Some apps listen only on 127.0.0.1, and some only on ::1."""
        from http.server import BaseHTTPRequestHandler, HTTPServer
        import socket
        import threading

        class Six(HTTPServer):
            address_family = socket.AF_INET6

        class Hello(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(self.headers["Host"].encode())

            def log_message(self, *_):
                pass
        app = self.app()
        for kind, ip in ((HTTPServer, "127.0.0.1"), (Six, "::1")):
            try:
                server = kind((ip, 0), Hello)
            except OSError:
                continue  # this computer has no IPv6
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.save({"url": f"http://localhost:{server.server_port}"})
            p = work.of(app / "main.vpp")
            with probe.World(p, probe.Door(app / "door.json", p), app) as w:
                self.assertEqual(w.address, ip)
                self.assertEqual(w.fresh("Ann", "").send({"send": "GET /"}).body, f"localhost:{server.server_port}")

    def test_mistakes_in_the_door(self):
        app = self.app()
        good = (app / "door.json").read_text(encoding="utf-8")
        for change, message in (({"ulr": 1}, "unknown word 'ulr'"), ({"url": "localhost"}, "needs a url"), ({"data": {"Nope": {}}}, "no data called 'Nope'"), ({"data": {"Task": {"add": {"send": "tasks"}}}}, "Task.add needs a request")):
            self.save({**json.loads(good), **change})
            self.assertIn(message, check(app))

    def test_addresses_that_the_door_forgot(self):
        app = self.app()
        (app / "server.ts").write_text('app.delete("/projects/:id/force", x);\napp.get("/tasks/:id", y);\n', encoding="utf-8")
        (app / "table.js").write_text("const routes = {\n  'POST /tasks': add,\n  'POST /tasks/:id/steal': steal,\n  \"GET /secrets\": ({ user }) => all(),\n};\n", encoding="utf-8")
        (app / "tests").mkdir()
        (app / "tests" / "test_it.py").write_text('@app.get("/only-in-a-test")\ndef x(): pass\n', encoding="utf-8")
        (app / "app" / "api" / "wipe").mkdir(parents=True)
        (app / "app" / "api" / "wipe" / "route.ts").write_text("export async function POST() {}\n", encoding="utf-8")
        got = probe.forgotten(app, probe.Door(app / "door.json", work.of(app / "main.vpp")))
        self.assertEqual(got, ["POST /api/wipe in app/api/wipe/route.ts", "DELETE /projects/:id/force in server.ts", "GET /secrets in table.js", "POST /tasks/:id/steal in table.js"])

    def test_one_reason_is_said_once(self):
        """When no project can be added, every rule about projects fails for the same reason."""
        app = self.app()
        door = json.loads((app / "door.json").read_text(encoding="utf-8"))
        door["data"]["Project"]["add"]["json"]["phase"] = "gone"
        self.save(door)
        said = [r["what"] for r in check(app)["results"] if "could not add a project" in r["what"]]
        self.assertEqual(len(said), len({r.split(" (")[0] for r in said}), said)

    @unittest.skipUnless(shutil.which("node") and int(subprocess.run(["node", "-p", "process.versions.node.split('.')[0]"], capture_output=True, text=True).stdout or 0) >= 24
                         or shutil.which("node") and subprocess.run(["node", "-e", "require('node:sqlite')"], capture_output=True).returncode == 0, "needs Node.js with SQLite")
    def test_the_example(self):
        got = check(ROOT / "examples" / "training", "", "--all")
        self.assertTrue(got["ok"], got)
        self.assertEqual(got["questions"], [])
        self.assertIn("A session cannot be deleted while it has answers", got["not_checked"])  # a promise that nobody tried is never silent


if __name__ == "__main__":
    unittest.main()
