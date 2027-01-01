"""The plan: what an app must do and who may do what. An agent writes the app, and probe.py tries to break the rules.

A script is a plan when it has with people:, with rules: or with pages:. Everything else goes to app.py."""
import re

from . import keywords
from .parser import PLAN, ListOf, Name, VppError

VERBS = ("add", "see", "change", "delete")
WORDS = ("owner", "signed-in", "everyone", "nobody")
DOOR = "door.json"


def is_plan(prog):
    return any(t in prog.targets for t in PLAN)


def snake(name):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def words(name):
    """OrderLine -> order line"""
    return snake(name).replace("_", " ")


def many(name):
    if name == "User":
        return "accounts"
    w = words(name)
    return w[:-1] + "ies" if re.search("[^aeiou]y$", w) else w + "es" if re.search("(s|x|ch|sh)$", w) else w + "s"


def one(name):
    if name == "User":
        return "an account"
    return an(words(name))


def an(w):
    return ("an " if w[0] in "aeio" or re.match("u(?!se|ni)|hour", w) else "a ") + w


class Rule:
    """Who may do one thing to one kind of data."""

    def __init__(self, verb, data, field, who, loc, text):
        self.verb, self.data, self.field, self.who, self.loc, self.text = verb, data, field, who, loc, text


class Plan:
    def __init__(self, prog):
        self.prog, self.name, self.about, self.data = prog, prog.name, prog.about, prog.data
        other = [t for t in prog.targets if t not in PLAN]
        if other:
            raise VppError(f"with {other[0]}: cannot be in a plan", prog.targets[other[0]][0],
                           "a plan says what the app must do, and an agent writes the app. Put the ready-made app in a script of its own")
        if prog.ui:
            raise VppError("UI rules cannot be in a plan", prog.ui[0].loc, 'say it on a page, such as .shows("a calm page in dark purple")')
        for t, (_, block) in prog.targets.items():
            for s in block:
                keywords.check_stmt(s, t, prog)
        self.block = lambda t: prog.targets.get(t, (None, []))[1]
        self.signup = self.signup_loc = None
        self.roles, self.rules, self.frozen, self.ranges, self.musts, self.decided = {}, {}, {}, {}, [], []
        self.pages = [(s.args[0], str(s.args[1]) if len(s.args) > 1 else "", [str(x) for x in (s.mod("shows").args if s.mod("shows") else [])],
                       [str(x) for x in (s.mod("lets").args if s.mod("lets") else [])], s.loc) for s in self.block("pages")]
        self.read_people()
        self.check_data()
        self.read_rules()

    def read_people(self):
        for s in self.block("people"):
            if s.head == "sign-up":
                if self.signup:
                    raise VppError("sign-up is used twice", s.loc)
                self.signup, self.signup_loc = s.args[0].text, s.loc
            else:
                r = s.args[0].text
                if r in self.roles or r in WORDS or not re.fullmatch("[a-z][a-z0-9-]*", r):
                    raise VppError(f"{r!r} cannot be the name of a role", s.loc, "use a new word in small letters, such as admin")
                self.roles[r] = s.loc
        if self.signup == "nobody" and self.roles:
            raise VppError("roles need accounts", next(iter(self.roles.values())), "write sign-up(anyone) or sign-up(invited)")

    def check_data(self):
        for d in self.data.values():
            seen = set()
            for f in d.fields:
                if f.name in seen:
                    raise VppError(f"{d.name} has two fields called {f.name}", f.loc)
                seen.add(f.name)
                kind = f.item if f.type == "list" and not f.choices else f.type
                if kind not in keywords.TYPES and kind not in self.data and kind != "choice":
                    raise VppError(f"unknown type {kind!r}", f.loc, keywords.suggest(kind, [*keywords.TYPES, *self.data]) or "use text, long, int, number, bool, date, time, email, url, file, image, or the name of other data")
                if f.options and isinstance(f.default, Name) and f.default.text not in f.options:
                    raise VppError(f"{f.default.text!r} is not one of the choices of {f.name}", f.loc)

    def field(self, d, name, loc):
        f = next((f for f in d.fields if f.name == name), None)
        if not f:
            raise VppError(f"{d.name} has no field {name!r}", loc, keywords.suggest(name, [f.name for f in d.fields]))
        return f

    def links(self, d):
        """The fields of d that hold a row of other data, except people."""
        return [f for f in d.fields if f.type in self.data and f.type != "User"]

    def groups(self, d):
        """Data that says which people belong to a row of d, such as Member with a link to Team and one to User."""
        return [m for m in self.data.values() if any(f.type == d.name for f in m.fields) and any(f.type == "User" for f in m.fields)]

    def check_who(self, d, who, loc, verb):
        links = [f.name for f in self.links(d)]
        can = [*WORDS, *self.roles, *links, *(f"{x}-owner" for x in links), *([] if verb == "add" else [m.name for m in self.groups(d)])]
        for w in who:
            if w not in can:
                hint = keywords.suggest(w, can) or f"it can be {', '.join(can)}"
                raise VppError(f"{w!r} is nobody that this plan knows", loc, f"add role({w}) under with people:" if re.fullmatch("[a-z][a-z-]*", w) and w.rstrip("s") in ("admin", "manager", "editor", "moderator", "teacher", "staff") else hint)
            if w not in ("everyone", "nobody") and self.signup == "nobody":
                raise VppError(f"{w!r} needs accounts, and sign-up(nobody) says there are none", loc, "use everyone or nobody")
            if verb == "add" and w == "owner":
                raise VppError("a new row has no owner yet", loc, f"write add({d.name}).by(signed-in)")
        if len(who) > 1 and ({"everyone", "nobody"} & set(who)):
            raise VppError(f"{'everyone' if 'everyone' in who else 'nobody'} cannot stand next to others", loc)

    def read_rules(self):
        for s in self.block("rules"):
            text = " ".join(self.source(s).split())
            if s.head in ("must", "decided"):
                (self.musts if s.head == "must" else self.decided).append((s.args[0], s.loc))
                continue
            d = self.data[s.args[0].text]
            f = self.field(d, s.args[1].text, s.loc) if len(s.args) > 1 else None
            if s.head in VERBS:
                if not s.mod("by"):
                    raise VppError(f"say who can {s.head} it", s.loc, f"{text}.by(owner)")
                who = [w.text for w in s.mod("by").args]
                if d.name == "User" and s.head == "add":
                    raise VppError("sign-up says who can make an account", s.loc, "write sign-up(anyone) or sign-up(invited) under with people:")
                self.check_who(d, who, s.loc, s.head)
                key = (s.head, d.name, f and f.name)
                if key in self.rules:
                    raise VppError(f"line {self.rules[key].loc.line} already says who can {s.head} this", s.loc, "keep one of the two lines")
                self.rules[key] = Rule(s.head, d, f, who, s.loc, text)
            elif s.head == "freeze":
                w = s.mod("when").kwargs if s.mod("when") else {}
                if len(w) != 1:
                    raise VppError("say when it freezes", s.loc, f"freeze({d.name}).when(status: done)")
                (name, v), = w.items()
                f = self.field(d, name, s.loc)
                if not (f.options and isinstance(v, Name) and v.text in f.options) and not (f.type == "bool" and isinstance(v, bool)):
                    raise VppError(f"{name} cannot be {v}", s.loc, f"use one of {', '.join(f.options)}" if f.options else "freeze works with a field that has choices, or with true and false")
                if d.name in self.frozen:
                    raise VppError(f"{d.name} freezes twice", s.loc)
                self.frozen[d.name] = (f, v.text if isinstance(v, Name) else v, s.loc, text)
            else:
                low, high = (s.mod(m).args[0] if s.mod(m) else None for m in ("from", "to"))
                if f.type not in ("int", "number"):
                    raise VppError(f"{f.name} is not a number", s.loc)
                if low is None and high is None or None not in (low, high) and low > high:
                    raise VppError("give the smallest value, the largest, or both", s.loc, f"range({d.name}, {f.name}).from(0).to(100)")
                self.ranges[d.name, f.name] = (low, high, s.loc, text)
        for (verb, name, f), r in self.rules.items():  # a circle would never end
            seen, now = {name}, r
            while verb == "see" and now:
                link = next((x for x in self.links(now.data) if x.name in now.who), None)
                if link and link.type in seen:
                    raise VppError(f"{name} and {link.type} each wait for the other to say who can see them", now.loc, "name the people in one of the two")
                seen.add(link.type if link else "")
                now = self.rules.get(("see", link.type, None)) if link else None

    def source(self, s):
        from .parser import source
        text = source(self.prog.files[s.loc.file][1], s.loc.line)
        return re.sub(r"\s+#[^\"]*$", "", re.sub(r"\n\s*(?=\.)", "", text))

    def rule(self, verb, name, field=None):
        """The rule for a field, or else the one for the whole row."""
        return self.rules.get((verb, name, field)) or self.rules.get((verb, name, None))

    def says(self, text):
        return any(t == text for t, _ in self.decided)


def who_words(plan, d, who):
    """The people of a rule in plain words."""
    out = []
    for w in who:
        link = next((f for f in plan.links(d) if w in (f.name, f"{f.name}-owner")), None)
        out.append({"owner": "the person themself" if d.name == "User" else f"whoever added the {words(d.name)}", "signed-in": "everyone with an account", "everyone": "anyone, even without an account", "nobody": "nobody"}.get(w)
                   or (f"whoever added its {link.name}" if link and w.endswith("-owner") else f"whoever can see its {link.name}" if link else None)
                   or (f"the people in its {many(w)}" if w in plan.data else f"every {w.replace('-', ' ')}"))
    return " and ".join(out) if len(out) < 3 else ", ".join(out[:-1]) + " and " + out[-1]


def add_lines(text, target, lines):
    """Puts lines at the end of 'with target:', or makes that block."""
    rows = text.rstrip("\n").split("\n")
    head = next((i for i, r in enumerate(rows) if re.match(rf"with\s+{target}\s*:", r)), None)
    if head is None:
        rows += ([""] if rows[-1].strip() else []) + [f"with {target}:"] + ["    " + x for x in lines]
        return "\n".join(rows) + "\n"
    last, pad = head, "    "
    for i in range(head + 1, len(rows)):
        if rows[i].strip() and not rows[i][0].isspace():
            break
        if rows[i].strip():
            if last == head:
                pad = re.match(r"\s*", rows[i])[0]
            last = i
    rows[last + 1:last + 1] = [pad + x for x in lines]
    return "\n".join(rows) + "\n"


def tell(v):
    return str(v) if isinstance(v, (Name, ListOf)) else ("yes" if v else "no") if isinstance(v, bool) else str(v)
