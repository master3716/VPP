"""Every fixed word in the language. The checker and the docs both read this table."""
import difflib
from dataclasses import dataclass

from .icons import ICONS
from .parser import Name, Quantity, VppError


@dataclass
class Keyword:
    target: str
    name: str
    sig: str
    summary: str
    example: str
    mods: tuple = ()
    block: str = "no"  # no | optional | required
    kwargs: str = ""   # "" none, "a b" those names, "*" any name


@dataclass
class Mod:
    sig: str
    summary: str
    kwargs: str = ""


STYLED = ("style", "align")
ROWS = ("columns", "edit", "delete", "search", "filter", "live") + STYLED
LAYOUT = STYLED + ("does",)  # in a terminal app these only place what is in them, so there is nothing to edit
TUI = LAYOUT + ("edit",)
WORKLOAD = ("env", "secret", "resources", "run", "needs")

MODS = {
    "rules/by": Mod("*who:who", "owner is who added the row. signed-in is anyone with an account. everyone needs no account. nobody. Or a role such as admin. "
                    "A link such as project means whoever can see that project, and project-owner who added it. Data such as Member, with a link to the row and one to User, means the people in it."),
    "rules/when": Mod("", "The value that freezes the row.", "*"),
    "rules/from": Mod("least:amount", "The smallest value."),
    "rules/to": Mod("most:amount", "The largest value."),
    "pages/shows": Mod("*what:str", "What people see there, in plain words."),
    "pages/lets": Mod("*what:str", "What people can do there, in plain words."),
    "style": Mod("word:str", "Gives this element and everything in it a look, by name."),
    "align": Mod("side:start|center|end", "Aligns the content."),
    "pool": Mod("size:int", "Most database connections open at once. Default 10."),
    "limit": Mod("rate:rate", "Most sign-in attempts for one account from one address. Default 5 per minute."),
    "session": Mod("length:duration", "How long a sign-in lasts. Default 7 days."),
    "closed": Mod("", "Turns off public registration."),
    "admins": Mod("", "In login: the first account is the admin, and admins can make others admins. In crud: each row also has its own admins, who can change it and what follows it."),
    "google": Mod("", "Adds a button to sign in with a Google account."),
    "confirm": Mod("", "New accounts have to open a link in an email first, so every address is real."),
    "says": Mod("text:str", "The email has these words in it."),
    "write": Mod("who:admin", "Only admins can add, change and delete rows. Needs login(...).admins()."),
    "follows": Mod("link:name", "Whoever can change the linked row can change these rows, and they go when it goes."),
    "unique": Mod("*fields:name", "No two rows can have the same values in these fields."),
    "owned": Mod("", "Each row belongs to the user who made it, and only they can see or change it."),
    "public": Mod("what:write?", "Reading needs no sign-in. public(write) opens changes too."),
    "only": Mod("*actions:list|create|update|delete", "Builds only these actions."),
    "search": Mod("*fields:name", "Lets people search. In crud, name the text fields to search in."),
    "sort": Mod("field:name", "Order of rows. A minus sign puts the largest or newest first."),
    "page": Mod("size:int", "Rows per page. Default 20."),
    "method": Mod("verb:get|post", "HTTP method. Default get, or post when the route takes values."),
    "takes": Mod("", "Values the route needs, with their types.", "*"),
    "returns": Mod("", "Values the route answers with, with their types.", "*"),
    "does": Mod("what:str", "Says in plain words what the code must do. On a page or in a terminal, what to add around the part. The AI writes it, and the lockfile keeps it."),
    "on": Mod("event:create|update|delete data:data", "Sends the row when this happens."),
    "log": Mod("", "Writes each message to the log."),
    "private": Mod("who:admin?", "Only signed-in users can open the page. private(admin) opens it to admins only."),
    "group": Mod("title:str", "Puts the page under this title in the menu."),
    "hidden": Mod("", "Leaves the page out of the menu."),
    "lang": Mod("name:vpp|shell|c|rust|tsx|yaml|json|sql|lua|text", "Colors the code. Default text."),
    "title": Mod("text:str", "A title above the element."),
    "kind": Mod("kind:info|success|warning", "What sort of note it is. Default info."),
    "by": Mod("who:str", "Who said it."),
    "to": Mod("path:str", "Where it leads: a page path, a section such as /about#team, or a full address. In tui, the title of a screen or a full address."),
    "runs": Mod("command:str", "Runs a command on the user's computer when pressed, and shows its output."),
    "calls": Mod("path:str", "Runs a backend route when clicked."),
    "columns": Mod("*fields:name", "Which fields to show, in order. Default all."),
    "edit": Mod("what:str?", "Says in plain words what to change inside a ready-made part. The AI gets the part's own code and changes a copy. Without a sentence, on table and cards, it lets people change rows."),
    "delete": Mod("", "Lets people delete rows."),
    "filter": Mod("", "Shows only rows that match. Works on choice and bool fields.", "*"),
    "live": Mod("", "Refreshes every 5 seconds."),
    "version": Mod("number:str", "Chart version. Default 0.1.0."),
    "description": Mod("text:str", "Chart description."),
    "port": Mod("number:int", "Port the container listens on. Default 8080."),
    "replicas": Mod("count:int", "How many copies run. Default 1."),
    "autoscale": Mod("range:range", "Adds copies under load, for example autoscale(2 to 10, cpu: 70%).", "cpu"),
    "ingress": Mod("host:str", "Opens the service to the internet at this host.", "tls class"),
    "env": Mod("", "Plain environment variables.", "*"),
    "secret": Mod("*names:name", "Environment variables whose values are given at install time."),
    "resources": Mod("", "CPU and memory for each copy.", "cpu memory"),
    "health": Mod("path:str", "Path that answers when the service is well."),
    "run": Mod("command:str", "Command to run instead of the image's own."),
    "needs": Mod("*what:postgres|rabbitmq", "Passes the connection address of a service in this chart."),
    "size": Mod("width:int", "Width in pixels. It never grows wider than the screen."),
    "picture": Mod("file:str words:str", "A picture beside the title, with words for people who cannot see it."),
    "schedule": Mod("cron:str", "When to run, in cron format."),
    "storage": Mod("size:size", "Disk size. Default 5gb."),
    "every": Mod("gap:duration", "How often to run again. Default 5 seconds."),
    "backup": Mod("gap:duration", "Saves the database this often, on a disk of its own."),
    "keep": Mod("count:int", "How many backups to keep. Default 7."),
    "age": Mod("length:duration", "The row was made this long ago."),
    "where": Mod("", "Which rows, by the values of their fields.", "*"),
    "refused": Mod("", "The server must say no."),
    "count": Mod("rows:int", "Exactly this many."),
    "none": Mod("", "There is no such row."),
}

_WHO = ("by",)
_K = [
    Keyword("people", "sign-up", "who:anyone|invited|nobody", "Who can make an account. nobody means that the app has no accounts.", "sign-up(anyone)"),
    Keyword("people", "role", "name:name", "A kind of person who can do more than others.", "role(admin)"),
    Keyword("rules", "add", "data:data", "Who can add rows.", "add(Invoice).by(signed-in)", _WHO),
    Keyword("rules", "see", "data:data field:name?", "Who can see rows, or one field of them.", "see(Invoice).by(owner, admin)", _WHO),
    Keyword("rules", "change", "data:data field:name?", "Who can change rows, or one field of them.", "change(Invoice, status).by(admin)", _WHO),
    Keyword("rules", "delete", "data:data", "Who can delete rows.", "delete(Invoice).by(nobody)", _WHO),
    Keyword("rules", "freeze", "data:data", "From this moment nobody can change or delete the row.", "freeze(Invoice).when(status: paid)", ("when",)),
    Keyword("rules", "range", "data:data field:name", "The smallest and largest value that is accepted.", "range(Invoice, amount).from(0)", ("from", "to")),
    Keyword("rules", "must", "what:str", "Something else that must be true. The agent writes a test for it. V++ does not check it.", 'must("each invoice number is used once")'),
    Keyword("rules", "decided", "what:str", "A choice you made, so that nobody has to guess it or ask again.", 'decided("When two people change the same invoice, the last one wins")'),
    Keyword("pages", "page", "name:str path:str?", "A page of the app, and what people can do there.", 'page("Invoices", "/").shows("my invoices, newest first").lets("add one", "mark one as paid")', ("shows", "lets")),
    Keyword("backend", "postgres", "", "Uses a PostgreSQL database. Added for you when something needs it.",
            "postgres().pool(20)", ("pool",)),
    Keyword("backend", "rabbitmq", "", "Uses RabbitMQ. Added for you when something needs it.", "rabbitmq()"),
    Keyword("backend", "port", "number:int", "Port the server listens on. Default 8080.", "port(3000)"),
    Keyword("backend", "login", "users:data", "Accounts, sign-in and sessions, stored in the data you name.",
            "login(User).limit(5 per minute).session(7 days)", ("limit", "session", "closed", "admins", "google")),
    Keyword("backend", "crud", "data:data", "An API to list, create, update and delete rows.",
            "crud(Task).owned().search(title).sort(-created)",
            ("owned", "public", "only", "search", "sort", "page", "write", "admins", "follows", "unique")),
    Keyword("backend", "route", "path:str", "An API route of your own.",
            'route("/api/stats").returns(open: int).does("count the tasks that are not done")',
            ("method", "takes", "returns", "does", "public")),
    Keyword("backend", "compute", "path:str",
            "An API route that only calculates. The AI writes it in C, C++ and Rust, and the fastest correct version wins.",
            'compute("/api/median").takes(values: numbers).returns(median: number).does("the median of the values")',
            ("takes", "returns", "does", "public")),
    Keyword("backend", "publish", "queue:str", "Sends a message to a queue when a row changes.",
            'publish("tasks.created").on(create, Task)', ("on",)),
    Keyword("backend", "consume", "queue:str", "Handles every message in a queue.",
            'consume("tasks.created").log()', ("log", "does")),
    Keyword("backend", "every", "gap:duration", "Runs a job on a timer, once even when many copies run.",
            'every(1 hour).does("delete tasks that were done more than 30 days ago")', ("does",)),
    Keyword("backend", "mail", "from:str", "Sends email from this address. People can then ask for a new password, and your own code can send mail.",
            'mail("Tasks <hello@example.com>")', ("confirm",)),
    Keyword("backend", "cors", "*origins:str", "Lets pages on other sites call the API.",
            'cors("https://example.com")'),

    Keyword("web-ui", "page", "title:str path:str", "A page at its own address. Pages fill the menu.",
            'page("Tasks", "/tasks").private():', ("private", "group", "hidden", "does"), "required"),
    Keyword("web-ui", "hero", "title:str text:str?", "A large opening with room for buttons.",
            'hero("Get it done", "A task list for small teams"):', ("picture",) + STYLED, "optional"),
    Keyword("web-ui", "section", "title:str?", "A part of the page with an optional title.", 'section("Open tasks"):',
            STYLED, "required"),
    Keyword("web-ui", "card", "title:str?", "A box. With .to() the whole box is a link.", 'card("New task"):', ("to",) + STYLED,
            "required"),
    Keyword("web-ui", "row", "", "Side by side. Wraps on small screens.", "row:", STYLED, "required"),
    Keyword("web-ui", "column", "", "One under the other.", "column:", STYLED, "required"),
    Keyword("web-ui", "grid", "columns:int", "Equal columns. Becomes one column on phones.", "grid(3):", STYLED,
            "required"),
    Keyword("web-ui", "tabs", "", "Shows one tab at a time.", "tabs:", STYLED, "required"),
    Keyword("web-ui", "tab", "title:str", "One tab. Only inside tabs.", 'tab("Board"):', (), "required"),
    Keyword("web-ui", "details", "title:str", "Hidden until someone opens it.", 'details("More options"):', STYLED,
            "required"),
    Keyword("web-ui", "show", "who:signed-in|signed-out|admin", "Shows its content only to these visitors.",
            "show(signed-out):", (), "required"),
    Keyword("web-ui", "heading", "text:str", "A heading.", 'heading("Your tasks")', STYLED),
    Keyword("web-ui", "subheading", "text:str", "A smaller heading.", 'subheading("Done")', STYLED),
    Keyword("web-ui", "text", "text:str", "A paragraph. Bold, code and links work inside, written as in Markdown.",
            'text("Add a task and get going.")', STYLED),
    Keyword("web-ui", "list", "*items:str", "A bulleted list.", 'list("Fast", "Simple")', STYLED),
    Keyword("web-ui", "steps", "*items:str", "A numbered list.", 'steps("Install it", "Run it")', STYLED),
    Keyword("web-ui", "code", "code:str", "A block of code with a copy button.", 'code("vpp build app.vpp").lang(shell)',
            ("lang", "title") + STYLED),
    Keyword("web-ui", "note", "text:str", "A highlighted note.", 'note("Save your work").kind(warning)',
            ("kind",) + STYLED),
    Keyword("web-ui", "quote", "text:str", "A quotation.", 'quote("It just works").by("A user")', ("by",) + STYLED),
    Keyword("web-ui", "badge", "text:str", "A small label.", 'badge("New")', STYLED),
    Keyword("web-ui", "image", "src:str alt:str", "A picture from the web or from a file next to the script, with words for people who cannot see it.",
            'image("images/cat.png", "A cat").size(300)', ("size",) + STYLED),
    Keyword("web-ui", "link", "text:str", "A link.", 'link("Read more").to("/about")', ("to",) + STYLED),
    Keyword("web-ui", "divider", "", "A line.", "divider()"),
    Keyword("web-ui", "static-table", "*titles:str", "A table you fill in yourself.", 'static-table("Plan", "Price"):',
            STYLED, "required"),
    Keyword("web-ui", "line", "*cells:str", "One line of a static-table.", 'line("Basic", "Free")'),
    Keyword("web-ui", "button", "what:any", "A button. button(login) and button(logout) know what to do. Without .to() or .calls() it does nothing yet.",
            'button("Start").to("/tasks")', ("to", "calls") + STYLED),
    Keyword("web-ui", "icon-button", "icon:icon label:str",
            "A button that is only an icon. The label shows when you point at it, and screen readers say it.",
            'icon-button(settings, "Settings").to("/settings")', ("to", "calls") + STYLED),
    Keyword("web-ui", "form", "what:any",
            "A complete form: form(login), form(register), form(Task) or a form for a route.",
            'form(login).style("apple")', STYLED),
    Keyword("web-ui", "table", "data:data", "A table of rows from the backend.",
            "table(Task).columns(title, done).edit().delete()", ROWS),
    Keyword("web-ui", "cards", "data:data", "The same rows as cards.", "cards(Task).edit()", ROWS),
    Keyword("web-ui", "board", "data:data", "Columns you move rows between, one for each choice.",
            "board(Task, by: status)", ("filter", "live") + STYLED, kwargs="by"),
    Keyword("web-ui", "ranking", "data:data",
            "Leaderboards: one for each linked row, with places, a podium, and plus and minus buttons for people who can change it.",
            "ranking(Score, by: points, of: table).live()", ("live",) + STYLED, kwargs="by of"),
    Keyword("web-ui", "people", "", "Every account, with a switch that makes it an admin. Only admins see it.", "people()", STYLED),
    Keyword("web-ui", "stat", "label:str of:any value:name?", "One big number: a count of rows, or a value from a route.",
            'stat("Open", Task).filter(done: false)', ("filter", "live") + STYLED),
    Keyword("web-ui", "chart", "data:data", "A bar chart that counts rows for each choice.",
            "chart(Task, by: priority)", ("live",) + STYLED, kwargs="by"),
    Keyword("web-ui", "progress", "label:str data:data", "A bar that shows how much of the total matches the filter.",
            'progress("Done", Task).filter(done: true)', ("filter", "live") + STYLED),
    Keyword("web-ui", "calendar", "data:data", "A month with rows on their days. The field holds a date or a time.",
            "calendar(Task, by: due)", ("filter", "live") + STYLED, kwargs="by"),
    Keyword("web-ui", "widget", "what:str", "A part of your own, described in plain words and written by the AI.",
            'widget("a tip calculator with a slider")', STYLED),

    Keyword("helm", "chart", "name:str", "Names the chart.", 'chart("tasks").version("1.0.0")',
            ("version", "description")),
    Keyword("helm", "service", "name:any image:str",
            "A program that keeps running. service(app, ...) is the app in this script.",
            'service(app, "ghcr.io/me/tasks:1.0.0").replicas(2).ingress("tasks.example.com", tls: yes)',
            ("port", "replicas", "autoscale", "ingress", "health") + WORKLOAD),
    Keyword("helm", "cronjob", "name:str image:str", "A program that runs on a schedule.",
            'cronjob("tidy", "ghcr.io/me/tidy:1.0.0").schedule("0 3 * * *")', ("schedule",) + WORKLOAD),
    Keyword("helm", "postgres", "", "Runs PostgreSQL in the cluster.", "postgres().storage(20gb).backup(1 day).keep(14)", ("storage", "backup", "keep")),
    Keyword("helm", "rabbitmq", "", "Runs RabbitMQ in the cluster.", "rabbitmq().storage(5gb)", ("storage",)),

    Keyword("host", "domain", "name:str", "Where people open the app. It gets HTTPS by itself.", 'domain("tasks.example.com")'),
    Keyword("host", "backup", "gap:duration", "Saves the database this often. Uploaded files are in it too.", "backup(1 day).keep(14)", ("keep",)),

    Keyword("tui", "server", "address:str", "Keeps the rows on the server of this script, so the website and the terminal show the same. People sign in with their account.",
            'server("https://tasks.example.com")'),
    Keyword("tui", "screen", "title:str", "A screen. Screens become tabs.", 'screen("Tasks"):', ("does",), "required"),
    Keyword("tui", "hero", "title:str text:str?", "A large opening with room for buttons.", 'hero("Todo", "Get it done"):', TUI, "optional"),
    Keyword("tui", "card", "title:str?", "A box with a border.", 'card("Today"):', LAYOUT, "required"),
    Keyword("tui", "row", "", "Side by side.", "row:", LAYOUT, "required"),
    Keyword("tui", "column", "", "One under the other.", "column:", LAYOUT, "required"),
    Keyword("tui", "grid", "columns:int", "Equal columns.", "grid(3):", LAYOUT, "required"),
    Keyword("tui", "tabs", "", "Shows one tab at a time. Left and right change it.", "tabs:", LAYOUT, "required"),
    Keyword("tui", "tab", "title:str", "One tab. Only inside tabs.", 'tab("Board"):', (), "required"),
    Keyword("tui", "details", "title:str", "Hidden until someone opens it with Enter.", 'details("More options"):', LAYOUT, "required"),
    Keyword("tui", "heading", "text:str", "A bold line.", 'heading("Today")', TUI),
    Keyword("tui", "subheading", "text:str", "A smaller heading.", 'subheading("Done")', TUI),
    Keyword("tui", "text", "text:str", "Text. Bold, code and links work inside, written as in Markdown.", 'text("Press **a** to add a task")', TUI),
    Keyword("tui", "list", "*items:str", "A bulleted list.", 'list("Fast", "Simple")', TUI),
    Keyword("tui", "steps", "*items:str", "A numbered list.", 'steps("Install it", "Run it")', TUI),
    Keyword("tui", "code", "code:str", "A block of code.", 'code("cargo test").title("Try it")', ("title",) + TUI),
    Keyword("tui", "note", "text:str", "A highlighted note.", 'note("Save your work").kind(warning)', ("kind",) + TUI),
    Keyword("tui", "quote", "text:str", "A quotation.", 'quote("It just works").by("A user")', ("by",) + TUI),
    Keyword("tui", "badge", "text:str", "A small label.", 'badge("New")', TUI),
    Keyword("tui", "divider", "", "A line.", "divider()"),
    Keyword("tui", "static-table", "*titles:str", "A table you fill in yourself.", 'static-table("Key", "What it does"):', TUI, "required"),
    Keyword("tui", "line", "*cells:str", "One line of a static-table.", 'line("a", "Adds a task")'),
    Keyword("tui", "button", "text:str", "A button. Tab goes to it, and Enter presses it. It opens a screen or an address, or runs a command. Without .to() or .runs() it does nothing yet.",
            'button("Run the tests").runs("cargo test")', ("to", "runs") + TUI),
    Keyword("tui", "link", "text:str", "A link to a screen or to an address, which opens in the browser.", 'link("Read more").to("https://example.com")', ("to",) + TUI),
    Keyword("tui", "form", "data:data", "A form that adds a row, right on the screen.", "form(Task)", TUI),
    Keyword("tui", "table", "data:data",
            "Rows you can add, edit, delete and search. They are saved in a file on the computer.",
            "table(Task).columns(title, done).sort(-created)", ("columns", "sort", "filter") + TUI),
    Keyword("tui", "cards", "data:data", "The same rows as cards.", "cards(Task).columns(title, due)", ("columns", "sort", "filter") + TUI),
    Keyword("tui", "board", "data:data", "Columns you move rows between with < and >, one for each choice.", "board(Task, by: status)", ("filter",) + TUI, kwargs="by"),
    Keyword("tui", "ranking", "data:data", "Leaderboards: one for each linked row. + and - change the points.",
            "ranking(Score, by: points, of: table)", TUI, kwargs="by of"),
    Keyword("tui", "stat", "label:str data:data", "A count of rows.", 'stat("Open", Task).filter(done: false)',
            ("filter",) + TUI),
    Keyword("tui", "gauge", "label:str data:data", "How much of the total matches the filter.",
            'gauge("Done", Task).filter(done: true)', ("filter",) + TUI),
    Keyword("tui", "chart", "data:data", "A bar chart that counts rows for each choice.",
            "chart(Task, by: priority)", TUI, kwargs="by"),
    Keyword("tui", "command", "command:str", "Runs a command again and again and shows its output.",
            'command("uptime").every(5 seconds)', ("every", "title") + TUI),
    Keyword("tui", "widget", "what:str", "Something of your own, described in words. The AI writes it, and it can answer keys.",
            'widget("a pomodoro timer of 25 minutes")', STYLED),

    Keyword("tests", "test", "name:str", "Something that must be true of the app. Write the steps under it, or leave them out and the AI writes them from the name. Every build runs it on the real server, with an empty database of its own.",
            'test("people only see their own tasks"):', (), "optional"),
    Keyword("tests", "as", "name:str", "What follows is done by this person. The account is made for you, and the first one is the admin.", 'as("Dana")'),
    Keyword("tests", "sign-out", "", "What follows is done by a visitor.", "sign-out()"),
    Keyword("tests", "add", "data:data", "Adds a row through the server. Fields you leave out get a fitting value.",
            'add(Task, title: "Milk").age(31 days)', ("age", "refused"), kwargs="*"),
    Keyword("tests", "change", "data:data", "Changes rows.", 'change(Task, done: true).where(title: "Milk")', ("where", "refused"), kwargs="*"),
    Keyword("tests", "remove", "data:data", "Deletes rows.", 'remove(Task, title: "Milk").refused()', ("refused",), kwargs="*"),
    Keyword("tests", "call", "path:str", "Calls a route of the script, and checks its answer.", 'call("/api/stats").returns(open: 1)', ("returns", "refused"), kwargs="*"),
    Keyword("tests", "jobs", "", "Runs every timed job once, now.", "jobs()"),
    Keyword("tests", "expect-mail", "to:str", "This person got an email since the test began.", 'expect-mail("Dana").says("is done")', ("says", "none")),
    Keyword("tests", "wait", "length:duration", "Waits. Messages in a queue are waited for by themselves, so this is rarely needed.", "wait(1 second)"),
    Keyword("tests", "expect", "data:data", "This person must see such a row.", 'expect(Task, title: "Milk").count(1)', ("count", "none"), kwargs="*"),
]
for _k in _K:  # everything on a page that has a look also takes a wish
    if _k.target == "web-ui" and "style" in _k.mods and _k.name != "widget":
        _k.mods = (*_k.mods, "does", *(("edit",) if "edit" not in _k.mods else ()))
KEYWORDS = {(k.target, k.name): k for k in _K}

UI_RULES = {
    "palette": Mod("word:str", "Colors for the whole app, by name. Add dark: or light: for a second palette and a switch.", "dark light"),
    "logo": Mod("file:str", "A picture beside the app's name, and the icon in the browser tab."),
    "source": Mod("address:str", "Where the code lives. Adds an icon to the menu that opens it."),
    "style": Mod("word:str", "A look for the whole app, by name."),
    "layout": Mod("where:top|side|docs", "Where the menu goes. Default top. docs adds search, a page outline and next links."),
    "direction": Mod("way:ltr|rtl", "Reading direction. Use rtl for Hebrew or Arabic."),
}
TYPES = {
    "text": "One line of text. This is the default.",
    "long": "Text with many lines.",
    "int": "A whole number.",
    "number": "A number with decimals.",
    "bool": "True or false.",
    "date": "A day.",
    "time": "A day and a time.",
    "email": "An email address. A field called email gets this by itself.",
    "url": "A web address.",
    "file": "A file that people upload, up to 10 MB. Others download it.",
    "image": "The same for a picture: PNG, JPEG, GIF or WebP. Tables and cards show it.",
    "password": "A password, stored only as a hash. Only for login data.",
}

LIST_TYPES = {"ints": "Many whole numbers. Only for compute, where list(int) means the same.", "numbers": "Many numbers. Only for compute, where list(number) means the same."}


def mod(target, name):
    """What an extra means. The same word can mean something else in a plan."""
    return MODS.get(f"{target}/{name}") or MODS[name]


def suggest(word, options):
    m = difflib.get_close_matches(str(word), [str(o) for o in options], 1)
    return f"did you mean {m[0]!r}?" if m else None


def _fits(v, t, prog):
    if t == "any" or t == "who" and isinstance(v, Name):
        return True
    if t == "amount":
        return type(v) in (int, float)
    if t == "str":
        return isinstance(v, str)
    if t == "int":
        return isinstance(v, int) and not isinstance(v, bool) and v > 0
    if t == "name":
        return isinstance(v, Name)
    if t == "icon":
        return isinstance(v, Name) and v.text in ICONS
    if t == "data":
        return isinstance(v, Name) and v.text in prog.data
    if t in ("rate", "duration", "range", "size", "percent"):
        return isinstance(v, Quantity) and v.kind == t and v.value >= 0
    return isinstance(v, Name) and v.text in t.split("|")


WANT = {"who": "who may do it, such as owner or signed-in", "amount": "a number", "str": "text in quotes", "int": "a whole number", "name": "a field name", "icon": "the name of an icon, such as trash", "rate": "a rate such as 5 per minute",
        "duration": "a length of time such as 7 days", "range": "a range such as 2 to 10", "size": "a size such as 5gb"}


def check_args(what, sig, kwargs, call, loc, prog):
    parts, i = sig.split(), 0
    for p in parts:
        name, t = p.split(":", 1)
        if name[0] == "*":
            rest = call.args[i:]
            if not rest and what != ".search":
                raise VppError(f"{what} needs at least one value", loc)
            vals, i = rest, len(call.args)
        else:
            opt = t.endswith("?")
            t = t.rstrip("?")
            if i >= len(call.args):
                if opt:
                    continue
                want = WANT.get(t) or ("the name of your data" if t == "data" else t.replace("|", " or "))
                raise VppError(f"{what} needs {want}", loc)
            vals, i = [call.args[i]], i + 1
        for v in vals:
            if not _fits(v, t, prog):
                if t == "data":
                    raise VppError(f"{what}: there is no data called {str(v)!r}", loc, suggest(v, prog.data))
                if t == "icon" and isinstance(v, Name):
                    raise VppError(f"there is no icon called {v.text!r}", loc, suggest(v.text, ICONS))
                want = WANT.get(t, t.replace("|", " or "))
                raise VppError(f"{what} needs {want}, not {str(v)!r}", loc,
                               None if t != "int" else "the number must be above zero")
    if i < len(call.args):
        raise VppError(f"{what} has too many values", loc)
    if kwargs != "*":
        for k in call.kwargs:
            if k not in kwargs.split():
                raise VppError(f"{what} does not take {k!r}", loc, suggest(k, kwargs.split()))


def check_stmt(s, target, prog):
    if s.head == "UI":
        if target not in ("web-ui", "tui", None):
            raise VppError("UI rules belong in web-ui, tui or the top level", s.loc)
        if not s.mods or s.args or s.has_block:
            raise VppError('write a rule such as UI.palette("sunset")', s.loc)
        for m in s.mods:
            if m.name == "pallate":
                raise VppError("unknown rule UI.pallate", m.loc, "did you mean 'palette'?")
            r = UI_RULES.get(m.name)
            if not r:
                raise VppError(f"unknown rule UI.{m.name}", m.loc, suggest(m.name, UI_RULES))
            if target == "tui" and (m.name not in ("palette", "style", "layout") or m.args and str(m.args[0]) == "docs"):
                raise VppError(f"UI.{m.name} only works on the web" if m.name != "layout" else "UI.layout(docs) only works on the web", m.loc, "use top or side" if m.name == "layout" else None)
            check_args(f"UI.{m.name}", r.sig, r.kwargs, m, m.loc, prog)
        return
    k = KEYWORDS.get((target, s.head))
    if not k:
        here = [n for t, n in KEYWORDS if t == target]
        other = [t for t, n in KEYWORDS if n == s.head]
        raise VppError(f"unknown keyword {s.head!r} in {target}", s.loc,
                       suggest(s.head, here) or (f"it belongs in {other[0]}" if other else None))
    check_args(s.head, k.sig, k.kwargs, s, s.loc, prog)
    if s.has_block and k.block == "no":
        raise VppError(f"{s.head} cannot have lines under it", s.loc)
    if k.block == "required" and not s.has_block:
        raise VppError(f"{s.head} needs lines under it", s.loc, "end the line with ':'")
    seen = set()
    for m in s.mods:
        if m.name == "edit" and m.name not in k.mods and "does" in k.mods:
            raise VppError(f"{s.head} has no code of its own to edit", m.loc, "use .edit() on a part inside it, or .does() to add something around it")
        if m.name not in k.mods:
            raise VppError(f"{s.head} has no .{m.name}", m.loc,
                           suggest(m.name, k.mods) or (f"it has {', '.join('.' + x for x in k.mods)}" if k.mods else None))
        key = (m.name, m.name == "edit" and not m.args)
        if key in seen:
            raise VppError(f".{m.name} is used twice", m.loc)
        if key[1] and s.head not in ("table", "cards"):
            raise VppError(".edit needs a sentence that says what to change", m.loc, '.edit("put the button on the right")')
        seen.add(key)
        spec = mod(target, m.name)
        check_args(f".{m.name}", spec.sig, spec.kwargs, m, m.loc, prog)
    for c in s.block:
        check_stmt(c, target, prog)
