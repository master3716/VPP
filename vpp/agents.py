"""Which agent does the AI's part of compiling: choosing it, signing in, picking its model, and asking it."""
import getpass
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from . import deps, pick, resolve
from .parser import VppError

OTHER_LOGIN, OTHER_MODEL = "+ Sign in to another provider", "+ Type a model name"


def config_dir():
    base = os.environ.get("VPP_CONFIG") or os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "vpp"


def read(name):
    try:
        return json.loads((config_dir() / name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError:
        raise VppError(f"{config_dir() / name} is damaged", hint="delete it and choose again with 'vpp compiler agent'")


def write(name, data, secret=False):
    d = config_dir()
    d.mkdir(parents=True, exist_ok=True)
    p, tmp = d / name, d / (name + ".new")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600 if secret else 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=2) + "\n")
    os.replace(tmp, p)


class Agent:
    """A command line agent. It gets one question at a time, no tools, and an empty folder to work in."""
    name = title = exe = install = ""
    known = []  # models to offer when the agent cannot list its own

    def path(self):
        p = shutil.which(self.exe)
        if p:
            return p
        if pick.interactive() and not os.environ.get("VPP_NO_INSTALL"):
            print(f"{self.title} is not installed. This installs it: {self.install}")
            if pick.choose("Install it now?", ["Yes", "No"]).startswith("Yes"):
                deps.agent(self.install)
                p = shutil.which(self.exe)
                if p:
                    return p
                raise VppError(f"{self.title} is not on your PATH yet", hint="open a new terminal, then try again")
        raise VppError(f"{self.title} is not installed", hint=f"install it with: {self.install}")

    def out(self, *args, timeout=60):
        return subprocess.run([self.path(), *args], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)

    def command(self, model):
        raise NotImplementedError

    def work(self, say, model):
        """The command that opens this agent in the project's folder, where people see and allow what it does. None when it has no such window."""
        return None

    def models(self):
        return self.known

    def signed_in(self, model=None):
        """True, False, or None when only a question can tell."""
        return None

    def login(self, provider=None):
        raise NotImplementedError

    def logout(self, provider=None):
        raise VppError(f"sign out inside {self.title}")

    def interactive(self, *args):
        if subprocess.run([self.path(), *args]).returncode:
            raise VppError(f"signing in to {self.title} did not finish")

    def ask(self, prompt, schema, model):
        text = prompt + "\n\nAnswer with one JSON object and nothing else. It must fit this JSON schema:\n" + json.dumps(schema)
        with tempfile.TemporaryDirectory(prefix="vpp-agent-") as empty:
            try:
                r = subprocess.run(self.command(model), input=self.question(text), cwd=empty, capture_output=True, text=True,
                                   encoding="utf-8", errors="replace", timeout=900)
            except subprocess.TimeoutExpired:
                raise VppError(f"{self.title} did not answer in 15 minutes")
        if r.returncode:
            raise VppError(f"{self.title} failed: {reason(r.stderr) or reason(r.stdout) or f'it stopped with code {r.returncode}'}",
                           hint="try 'vpp compiler login', or 'vpp compiler agent' to choose again")
        return self.answer(r.stdout)

    def question(self, text):
        return text

    def answer(self, out):
        return parse(out)


def reason(text):
    """What an agent says went wrong, without the lines that only its makers can use."""
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln and not re.match(r"at .*[:(]|node:|file:///|\^+$|Node\.js v|[{}\]]+,?$", ln)]
    first = next((i for i, ln in enumerate(lines) if re.search(r"error|fail|denied|not |cannot|no longer", ln, re.I)), 0)
    return " ".join(lines[first:first + 4])[:500]


def parse(text):
    a, b = text.find("{"), text.rfind("}")
    try:
        return json.loads(text[a:b + 1])
    except ValueError:
        return None


class ClaudeCode(Agent):
    name, title, exe = "claude", "Claude Code", "claude"
    install = "npm install -g @anthropic-ai/claude-code"
    known = ["claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5", "claude-fable-5-2"]

    def work(self, say, model):
        return [self.path(), "--model", model, say]

    def command(self, model):
        return [self.path(), "-p", "--model", model, "--tools", "", "--safe-mode", "--no-session-persistence", "--output-format", "text"]

    def signed_in(self, model=None):
        return bool((parse(self.out("auth", "status").stdout) or {}).get("loggedIn"))

    def login(self, provider=None):
        self.interactive("auth", "login")

    def logout(self, provider=None):
        self.interactive("auth", "logout")


class Codex(Agent):
    name, title, exe = "codex", "Codex", "codex"
    install = "npm install -g @openai/codex"

    def work(self, say, model):
        return [self.path(), "--model", model, say]

    def command(self, model):
        return [self.path(), "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--ephemeral", "--ignore-user-config",
                "--ignore-rules", "--color", "never", "--model", model, "-"]

    def models(self):
        for extra in ([], ["--bundled"]):
            r = parse(self.out("debug", "models", *extra).stdout) or {}
            found = [m["slug"] for m in r.get("models", []) if m.get("visibility") == "list"]
            if found:
                return found
        return []

    def signed_in(self, model=None):
        return self.out("login", "status").returncode == 0

    def login(self, provider=None):
        self.interactive("login")

    def logout(self, provider=None):
        self.interactive("logout")


class Pi(Agent):
    name, title, exe = "pi", "Pi", "pi"
    install = "npm install -g --ignore-scripts @earendil-works/pi-coding-agent"
    providers = ["anthropic", "openai-codex", "openai", "github-copilot", "google", "openrouter", "groq", "mistral", "xai"]

    def work(self, say, model):
        return [self.path(), "--model", model, say]

    def command(self, model):
        return [self.path(), "--print", "--no-tools", "--no-session", "--no-skills", "--no-context-files", "--no-mcp",
                "--no-prompt-templates", "--model", model]

    def models(self):
        rows = [ln.split() for ln in self.out("--list-models").stdout.splitlines()]
        return [f"{r[0]}/{r[1]}" for r in rows[1:] if len(r) >= 2] if rows and rows[0][:2] == ["provider", "model"] else []

    def signed_in(self, model=None):
        if not model:
            return None
        return self.out("auth", "check", "--provider", model.split("/")[0]).returncode == 0

    def login(self, provider=None):
        provider = provider or pick.choose("Sign in to which provider?", self.providers + [OTHER_MODEL.replace("model", "provider")])
        if provider.startswith("+"):
            provider = pick.line("Provider")
        self.interactive("auth", "login", provider)

    def logout(self, provider=None):
        self.interactive("auth", "logout", provider or pick.line("Provider"))


class OpenCode(Agent):
    name, title, exe = "opencode", "OpenCode", "opencode"
    install = "npm install -g opencode-ai"

    def command(self, model):
        return [self.path(), "run", "--pure", "--agent", "plan", "--model", model]  # "plan" may read, not change

    def models(self):
        return [ln.strip() for ln in self.out("models").stdout.splitlines() if "/" in ln and " " not in ln.strip()]

    def login(self, provider=None):
        self.interactive("auth", "login")

    def logout(self, provider=None):
        self.interactive("auth", "logout")


class Antigravity(Agent):
    """Google's agent. It took over from Gemini CLI for personal accounts in June 2026."""
    name, title, exe = "antigravity", "Antigravity CLI", "agy"
    install = "winget install Google.AntigravityCLI" if os.name == "nt" else "curl -fsSL https://antigravity.google/cli/install.sh | bash"

    def command(self, model):
        return [self.path(), "--input-format", "stream-json", "--output-format", "stream-json", "--sandbox", "--model", model]

    def question(self, text):  # through standard input, because a question can be longer than Windows allows on a command line
        return json.dumps({"event": "user", "message": {"content": text}}) + "\n"

    def answer(self, out):
        for ln in reversed(out.splitlines()):
            try:
                o = json.loads(ln)
            except ValueError:
                continue
            o = o.get("result") if isinstance(o, dict) and isinstance(o.get("result"), dict) else o
            if isinstance(o, dict) and ("response" in o or o.get("error")):
                if o.get("status") not in (None, "SUCCESS"):
                    raise VppError(f"{self.title} failed: {o.get('error') or o.get('response') or o['status']}")
                return parse(str(o.get("response")))
        return None

    def models(self):
        return re.findall(r"^\s*([a-z][a-z0-9.]*(?:-[a-z0-9.]+)+)(?=\s|$)", self.out("models").stdout, re.M)

    def login(self, provider=None):
        print("Antigravity opens now. Sign in with your Google account, then type /quit to come back here.")
        self.interactive()


class Closed(VppError):
    """Signing in again cannot help."""


class Gemini(Agent):
    name, title, exe = "gemini", "Gemini CLI, for companies", "gemini"
    install = "npm install -g @google/gemini-cli"
    known = ["auto"]

    def work(self, say, model):
        return [self.path(), "--model", model, "--prompt-interactive", say]

    def command(self, model):
        return [self.path(), "--model", model, "--approval-mode", "plan", "--skip-trust", "--output-format", "text",
                "--prompt", "Answer the question above."]

    def models(self):
        found = re.findall(r"^(\S+) \(", self.out("--list-models").stdout, re.M)
        return found or self.known

    def ask(self, prompt, schema, model):
        try:
            return super().ask(prompt, schema, model)
        except VppError as e:
            if re.search("antigravity|IneligibleTier", str(e), re.I):
                raise Closed("Google no longer lets personal accounts use Gemini CLI",
                             hint="use 'vpp compiler agent antigravity' with the same Google account, or 'vpp compiler agent gemini-api' with a key")
            raise

    def login(self, provider=None):
        print("Gemini CLI opens now. Sign in, then type /quit to come back here.")
        self.interactive()


class Api(Agent):
    """A model asked directly over the internet, with a key and nothing to install."""
    variables = ()
    page = ""

    def path(self):
        return ""

    def key(self):
        return next((os.environ[v] for v in self.variables if os.environ.get(v)), None) or read("credentials.json").get(self.name)

    def signed_in(self, model=None):
        return bool(self.key())

    def try_key(self, key):
        raise NotImplementedError

    def send(self, prompt, schema, model):
        raise NotImplementedError

    def login(self, provider=None):
        print(f"Make a key at {self.page}")
        key = getpass.getpass("Paste it here (it stays hidden): ").strip()
        if not key:
            raise VppError("no key was given")
        self.try_key(key)  # a wrong key stops here
        write("credentials.json", {**read("credentials.json"), self.name: key}, secret=True)
        print(f"Saved in {config_dir() / 'credentials.json'}, which only you can read.")

    def logout(self, provider=None):
        write("credentials.json", {k: v for k, v in read("credentials.json").items() if k != self.name}, secret=True)

    def ask(self, prompt, schema, model):
        if not self.key():
            raise VppError(f"{self.title} has no key", hint=f"run 'vpp compiler login {self.name}'")
        return self.send(prompt, schema, model)


class ClaudeApi(Api):
    name, title, known = "claude-api", "Claude API", ClaudeCode.known
    variables, page = ("ANTHROPIC_API_KEY",), "https://platform.claude.com, under API keys."

    def try_key(self, key):
        resolve.call_claude("/v1/models?limit=1", key)

    def models(self):
        try:
            return [m["id"] for m in resolve.call_claude("/v1/models?limit=100", self.key())["data"]] or self.known
        except (VppError, KeyError):
            return self.known

    def send(self, prompt, schema, model):
        return resolve.ask_claude(prompt, schema, model, self.key())


class GeminiApi(Api):
    name, title, known = "gemini-api", "Gemini API", ["gemini-3.8-flash"]
    variables, page = ("GEMINI_API_KEY", "GOOGLE_API_KEY"), "https://aistudio.google.com/apikey"

    def call(self, path, key, body=None):
        base = os.environ.get("GOOGLE_GEMINI_BASE_URL", "https://generativelanguage.googleapis.com").rstrip("/")
        r = urllib.request.Request(f"{base}/v1beta/{path}", json.dumps(body).encode() if body else None,
                                   {"content-type": "application/json", "x-goog-api-key": key})
        try:
            with urllib.request.urlopen(r, timeout=600) as f:
                return json.load(f)
        except urllib.error.HTTPError as e:
            said = e.read().decode(errors="replace")
            said = ((parse(said) or {}).get("error") or {}).get("message") or said[:400]
            raise VppError(f"the Gemini API answered {e.code}: {said}",
                           hint="run 'vpp compiler login gemini-api' to use another key" if "api key" in said.lower() or e.code in (401, 403) else None)
        except (urllib.error.URLError, TimeoutError) as e:
            raise VppError(f"could not reach the Gemini API: {getattr(e, 'reason', e)}")

    def try_key(self, key):
        self.call("models?pageSize=1", key)

    def models(self):
        try:
            found = [m["name"].removeprefix("models/") for m in self.call("models?pageSize=1000", self.key())["models"]
                     if "generateContent" in m.get("supportedGenerationMethods", [])]
        except (VppError, KeyError):
            return self.known
        return [m for m in found if m.startswith("gemini") and not re.search("image|tts|audio|live|embedding|robotics|computer", m)] or self.known

    def send(self, prompt, schema, model):
        text = prompt + "\n\nAnswer with one JSON object and nothing else. It must fit this JSON schema:\n" + json.dumps(schema)
        body = {"contents": [{"role": "user", "parts": [{"text": text}]}], "generationConfig": {"responseMimeType": "application/json"}}
        top = (self.call(f"models/{model}:generateContent", self.key(), body).get("candidates") or [{}])[0]
        if top.get("finishReason") != "STOP":
            raise VppError(f"the AI stopped early ({top.get('finishReason') or 'no answer'})")
        return parse("".join(p.get("text", "") for p in top.get("content", {}).get("parts", []) if not p.get("thought")))


class Custom(Agent):
    """Any command that reads a question from standard input and prints an answer."""
    name, title = "custom", "Your own command"

    def __init__(self, line=None):
        self.line = line

    def path(self):
        return ""

    def ask(self, prompt, schema, model):
        line, self.command = self.line, lambda _model: self.line
        text = prompt + "\n\nAnswer with one JSON object and nothing else. It must fit this JSON schema:\n" + json.dumps(schema)
        env = {**os.environ, "VPP_MODEL": model or ""}
        r = subprocess.run(line, shell=True, input=text, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
        if r.returncode:
            raise VppError(f"the agent command failed: {(r.stderr or r.stdout).strip()[-400:]}")
        return parse(r.stdout)


AGENTS = {a.name: a for a in (ClaudeCode(), Codex(), Pi(), OpenCode(), Antigravity(), Gemini(), ClaudeApi(), GeminiApi())}


class Asker:
    """The chosen agent and model, ready to answer. Calling it answers one request."""

    def __init__(self, agent, model):
        self.agent, self.model = agent, model
        self.label = f"{agent.name}/{model}" if model and agent.name != "claude-api" else model or agent.name

    def __call__(self, req, problems=None):
        prompt = req.prompt
        if problems:
            prompt += "\n\nYour last answer was rejected:\n- " + "\n- ".join(problems)
        try:
            return self.agent.ask(prompt, req.schema, self.model)
        except VppError as e:
            e.loc = e.loc or req.loc
            raise


def current(command=None, model=None):
    """What to use now, or None: --with, then the choice from 'vpp compiler agent', then an API key in the environment."""
    if command:
        return Asker(Custom(command), model)
    c = read("compiler.json")
    if c:
        if c["agent"] == "custom":
            return Asker(Custom(c["command"]), model or c.get("model"))
        if c["agent"] not in AGENTS:
            raise VppError(f"unknown agent {c['agent']!r} in {config_dir() / 'compiler.json'}", hint="choose again with 'vpp compiler agent'")
        return Asker(AGENTS[c["agent"]], model or c["model"])
    if os.environ.get("ANTHROPIC_API_KEY"):
        return Asker(AGENTS["claude-api"], model or resolve.DEFAULT_MODEL)
    return None


CHECK = {"type": "object", "additionalProperties": False, "required": ["answer"], "properties": {"answer": {"type": "integer"}}}


def test(asker):
    print(f"Asking {asker.agent.title} a test question…", flush=True)
    a = asker.agent.ask("What is 6 times 7?", CHECK, asker.model)
    if a != {"answer": 42}:
        raise VppError(f"{asker.agent.title} answered, but not the way the compiler needs: {json.dumps(a)[:200]}", hint="try another model")
    print("It works.")


def pick_model(agent):
    while True:
        models = agent.models()
        extra = [OTHER_LOGIN] if isinstance(agent, (Pi, OpenCode)) else []
        m = pick.choose(f"Which model should {agent.title} use?", models + extra + [OTHER_MODEL])
        if m == OTHER_LOGIN:
            agent.login()
        elif m == OTHER_MODEL:
            return pick.line("Model")
        else:
            return m


def setup(name=None, model=None, command=None):
    """vpp compiler agent: choose, sign in, pick a model, try it, and only then save."""
    if name is None:
        rows = [f"{a.name:<11} {a.title}" + ("" if not a.exe or shutil.which(a.exe) else "  (not installed)") for a in AGENTS.values()]
        name = pick.choose("Which agent should compile your scripts?", rows).split()[0]
    if name == "custom":
        if not command:
            raise VppError("a custom agent needs its command", hint='vpp compiler agent custom --command "my-agent --print"')
        agent = Custom(command)
    elif name in AGENTS:
        agent = AGENTS[name]
        agent.path()
        if agent.signed_in(model) is False:
            if not pick.interactive():
                raise VppError(f"{agent.title} is not signed in", hint=f"run 'vpp compiler agent {name}' in a terminal")
            print(f"{agent.title} is not signed in yet.")
            agent.login(model.split("/")[0] if model and isinstance(agent, Pi) else None)
        if not model:
            model = pick_model(agent)
            if agent.signed_in(model) is False:
                agent.login(model.split("/")[0])
    else:
        from .keywords import suggest
        raise VppError(f"there is no agent called {name!r}", hint=suggest(name, AGENTS) or "agents are " + ", ".join([*AGENTS, "custom"]))
    asker = Asker(agent, model)
    try:
        test(asker)
    except Closed:
        raise
    except VppError as e:  # an agent that cannot tell whether you are signed in
        if name == "custom" or agent.signed_in(model) is not None or not pick.interactive():
            raise
        print(f"{e}\n")
        if not pick.choose("Do you want to sign in and try again?", ["Yes", "No"]).startswith("Yes"):
            raise
        agent.login()
        test(asker)
    write("compiler.json", {"agent": name, "model": model, **({"command": command} if command else {})})
    print(f"{agent.title}{f' with {model}' if model else ''} now compiles your scripts.")


def show():
    a = current()
    if not a:
        print("No agent is set. Choose one with: vpp compiler agent")
        return
    print(f"Agent  {a.agent.title}\nModel  {a.model or '-'}")
    if not read("compiler.json"):
        print("From   ANTHROPIC_API_KEY, because no agent is set")
    print("\nChange them with 'vpp compiler agent' or 'vpp compiler model'.")


def main(a):
    if a.action == "show":
        return show()
    if a.action == "agent":
        return setup(a.name, a.model, a.command)
    now = current()
    if a.action in ("login", "logout") and a.name in AGENTS:  # also before an agent is set
        agent = AGENTS[a.name]
        agent.path()
        getattr(agent, a.action)()
        return print(f"Next: vpp compiler agent {a.name}" if a.action == "login" and not (now and now.agent is agent) else "Done.")
    if a.action == "login" and not now:
        print("No agent is set yet, so choose one first.")
        return setup()
    if not now:
        raise VppError("no agent is set", hint="choose one with 'vpp compiler agent'")
    if a.action == "model":
        c = read("compiler.json") or {"agent": now.agent.name}
        return setup(c["agent"], a.name or a.model or pick_model(now.agent), c.get("command"))
    if a.action == "login":
        now.agent.login(a.name or (now.model.split("/")[0] if isinstance(now.agent, Pi) else None))
        return test(now)
    if a.action == "logout":
        now.agent.logout(a.name or (now.model.split("/")[0] if isinstance(now.agent, Pi) else None))
        return print("Signed out.")
    test(now)
