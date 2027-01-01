"""What a plan does not say yet. The questions come from these rules and not from an AI, so everyone gets asked the same."""
import re

from .plan import many, one, who_words, words

ENOUGH = 5  # after this many, people may take the careful answer for the rest
PRIVATE = re.compile(r"(^|_)(e?mail|phone|mobile|address|birth(day|date)?|born|salary|income|iban|bank|card|passport|ssn|health|diagnosis|medication|password|secret|token|note|notes)($|_)")
COUNTED = re.compile(r"(^|_)(amount|price|cost|total|quantity|qty|count|stock|points|score|age|hours|minutes|weight|size|seats|balance|fee)($|_)")
FINAL = ("paid", "done", "sent", "approved", "closed", "published", "signed", "finished", "completed", "cancelled", "canceled", "shipped", "submitted", "archived", "final")
GIVEN_UP = ("cancelled", "canceled", "archived")


class Question:
    """The first choice is the careful one."""

    def __init__(self, key, ask, why, choices, loc=None):
        self.key, self.ask, self.why, self.choices, self.loc = key, ask, why, choices, loc  # choices: [(label, target, [lines])]

    def as_dict(self):
        return {"id": self.key, "question": self.ask, "why": self.why, "choices": [c[0] for c in self.choices], "careful": self.choices[0][0]}


def rule(*lines):
    return "rules", list(lines)


def decided(text):
    return "rules", [f'decided("{text}")']


def questions(plan):
    out = []
    own = [d for d in plan.data.values() if d.name != "User"]
    if not plan.data:
        return out
    if not plan.signup:
        return [Question("accounts", "Who can make an account?", "Every other rule depends on knowing who someone is.", [
            ("Only people I invite", "people", ["sign-up(invited)"]), ("Anyone", "people", ["sign-up(anyone)"]),
            ("Nobody. The app has no accounts", "people", ["sign-up(nobody)"])], plan.prog.name_loc)]
    alone = plan.signup == "nobody"
    roles = list(plan.roles)
    boss = roles[0] if roles else None

    def people(d, verb):
        """The choices for one rule, careful ones first."""
        got = [] if alone else [["owner"], *([["owner", *roles]] if boss else [])]
        for g in plan.groups(d) if verb != "add" else []:
            got.append([*(["owner"]), g.name])
        for f in plan.links(d):
            see = plan.rule("see", f.type)
            if verb in ("see", "add") and see and see.who in (["signed-in"], ["everyone"]):
                continue  # everyone sees those, so this would only be another name for everyone
            got.append([f.name] if verb in ("see", "add") else [f"{f.name}-owner"])
        if verb != "see":
            got += [[r] for r in roles] + ([roles] if len(roles) > 1 else [])
        return got + ([] if alone else [["signed-in"]]) + ([["everyone"]] if verb == "see" or alone else []) + ([["nobody"]] if verb != "see" else [])

    def pick(d, verbs, sets):
        out = []
        for w in sets:
            label = who_words(plan, d, w)
            out.append((label[0].upper() + label[1:], *rule(*(f"{v}({d.name}).by({', '.join(w)})" for v in verbs))))
        return out

    user = plan.data.get("User")
    if user and not alone and ("see", "User", None) not in plan.rules:
        wide = [["signed-in"]] + ([["everyone"]] if plan.signup == "anyone" else [])
        out.append(Question("see:User", "Who can see who the members are?", "Email addresses and phone numbers are asked about separately.",
                            pick(user, ["see"], [["owner"], *([["owner", boss]] if boss else []), *wide]), user.loc))
    for d in own:
        if ("add", d.name, None) not in plan.rules:
            sets = sorted((w for w in people(d, "add") if "owner" not in w), key=lambda w: w == ["nobody"])
            out.append(Question(f"add:{d.name}", f"Who can add {one(d.name)}?", "Rows that anyone can add are where spam comes from.",
                                pick(d, ["add"], sets if boss or alone or plan.links(d) else [["signed-in"], ["nobody"]]), d.loc))
        if ("see", d.name, None) not in plan.rules:
            sets, adds = people(d, "see"), plan.rule("add", d.name)
            if adds and set(adds.who) <= set(roles):  # what only coaches add is there for the others to see
                sets = [["signed-in"], *([r] for r in roles), *(w for w in sets if w != ["signed-in"] and "owner" not in w)]
            out.append(Question(f"see:{d.name}", f"Who can see {one(d.name)}?", "This is the mistake that leaks people's data most often.", pick(d, ["see"], sets), d.loc))
        open_ = [v for v in ("change", "delete") if (v, d.name, None) not in plan.rules]
        if open_:
            out.append(Question(f"edit:{d.name}", f"Who can {' or '.join(open_)} {one(d.name)}?", "If nobody says it, apps often check that someone is signed in, and not who it is.", pick(d, open_, people(d, "change")), d.loc))
    for d in plan.data.values():
        see = plan.rule("see", d.name)
        wide = see and set(see.who) - {"owner", "nobody", *roles}
        for f in d.fields:
            if f.type == "password" or not (wide and (PRIVATE.search(f.name) or f.type == "email")) or ("see", d.name, f.name) in plan.rules:
                continue
            fine = f"{who_words(plan, d, see.who) if see else 'other people'} may see the {f.name.replace('_', ' ')} of {one(d.name)}"
            fine = fine[0].upper() + fine[1:]
            if not plan.says(fine):
                few = ["owner", *([boss] if boss else [])] if not alone else ["nobody"]
                small = who_words(plan, d, few)
                out.append(Question(f"private:{d.name}.{f.name}", f"Who can see the {f.name.replace('_', ' ')} of {one(d.name)}?", "It looks private, and more people can see the rest.",
                                    [(f"Only {small}", *rule(f"see({d.name}, {f.name}).by({', '.join(few)})")), ("Everyone who can see the rest", *decided(fine))], f.loc))
    if user and not alone and ("change", "User", None) not in plan.rules:
        out.append(Question("edit:User", "Who can change someone's details?", "", pick(user, ["change"], [["owner"], *([["owner", boss]] if boss else [])]), user.loc))
    for d in own:
        change = plan.rule("change", d.name)
        for f in d.fields:
            last = next((o for o in reversed(f.options) if o in FINAL and o not in GIVEN_UP), None) or next((o for o in f.options if o in FINAL), None)  # sent comes before paid
            fine = f"{one(d.name).capitalize()} can still change after it is {last}"
            if last and d.name not in plan.frozen and not plan.says(fine) and not (change and change.who == ["nobody"]):
                out.append(Question(f"freeze:{d.name}", f"Can {one(d.name)} change after it is {last}?", "Records that change afterwards are hard to trust.",
                                    [("No, it stays as it is", *rule(f"freeze({d.name}).when({f.name}: {last})")), ("Yes", *decided(fine))], f.loc))
                break
        for f in d.fields:
            fine = f"The {f.name.replace('_', ' ')} of {one(d.name)} can be below 0"
            if f.type in ("int", "number") and COUNTED.search(f.name) and (d.name, f.name) not in plan.ranges and not plan.says(fine):
                out.append(Question(f"range:{d.name}.{f.name}", f"Can the {f.name.replace('_', ' ')} of {one(d.name)} be below 0?", "Forms rarely check this on the server.",
                                    [("No", *rule(f"range({d.name}, {f.name}).from(0)")), ("Yes", *decided(fine))], f.loc))
    for d in own:
        gone = plan.rule("delete", d.name)
        for c in own:
            if gone and gone.who != ["nobody"] and any(f.type == d.name for f in c.fields):
                texts = [(f"{one(d.name).capitalize()} cannot be deleted while it has {many(c.name)}", "It cannot be deleted while it has any"), (f"When {one(d.name)} is deleted, its {many(c.name)} go too", "They are deleted too"),
                         (f"When {one(d.name)} is deleted, its {many(c.name)} stay", "They stay")]
                if not any(plan.says(t) for t, _ in texts):
                    out.append(Question(f"gone:{d.name}.{c.name}", f"What happens to its {many(c.name)} when {one(d.name)} is deleted?", "Databases do something here even if nobody chose it.", [(label, *decided(t)) for t, label in texts], c.loc))
        change = plan.rule("change", d.name)
        if change and (len(change.who) > 1 or set(change.who) - {"owner", "nobody"}):
            texts = [(f"When two people change the same {words(d.name)}, the second one is told and nothing is lost", "The second person is told, and nothing is lost"), (f"When two people change the same {words(d.name)}, the last one wins", "The last one wins")]
            if not any(plan.says(t) for t, _ in texts):
                out.append(Question(f"both:{d.name}", f"What if two people change the same {words(d.name)} at once?", "Without a choice, someone's work disappears silently.", [(label, *decided(t)) for t, label in texts], d.loc))
    return out
