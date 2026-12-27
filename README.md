<div align="center">

<img src="brand/banner.png" alt="V++. Say what you want. Get code built for speed. With Vee, the purple monkey." width="820">

# V++

A small language that is simpler than Python, with an AI model inside its compiler.<br>
One script becomes a web app, a website, a Helm chart or a terminal app.

[![Same program everywhere](https://github.com/master3716/VPP/actions/workflows/same.yml/badge.svg)](https://github.com/master3716/VPP/actions/workflows/same.yml)

[Quick start](#quick-start) · [What it can build](#what-it-can-build) · [How it stays the same](#same-script-same-program) · [The gate](#code-that-agents-disagree-on-doesnt-ship) · [Docs](docs/docs.vpp) · [Spec](SPEC.md)

</div>

![A task board made with V++](docs/images/board.png)

This board comes from [one script](examples/tasks.vpp) of about 75 lines. It includes accounts, a PostgreSQL database, a RabbitMQ queue, a timed job and a Helm chart. Its core looks like this:

```python
data Task:
    title: text
    status: todo | doing | done = todo
    priority: low | normal | high = normal
    due: date?

with backend:
    login(User).limit(5 per minute)
    crud(Task).owned().search(title).sort(-priority)
    publish("tasks.created").on(create, Task)
    every(1 hour).does("delete tasks that are done and were made more than 90 days ago")

with web-ui:
    UI.palette("northern lights")
    page("Board", "/board").private():
        board(Task, by: status)
        button("Finish everything").calls("/api/finish-all").style("90s arcade")
```

You write `Task` once. The database, the server and the pages all follow it. Words the language doesn't know, like `"northern lights"` or `"90s arcade"`, are worked out by the AI.

## What it can build

| | You write | You get |
| --- | --- | --- |
| **Web apps** | `with backend:` and `with web-ui:` | A compiled server, a web frontend, PostgreSQL, RabbitMQ, accounts, a Dockerfile and a compose file |
| **Websites** | `with web-ui:` | Plain files for any web host |
| **Kubernetes** | `with helm:` | A Helm chart with services, scheduled jobs, autoscaling, ingress, databases and queues |
| **Terminal apps** | `with tui:` | One fast native program with tables, forms, charts and live command output |

<table>
<tr>
<td width="50%"><img src="docs/images/terminal.png" alt="A to-do app in the terminal"><br><sub>A terminal app from <a href="examples/todo-tui.vpp">25 lines</a></sub></td>
<td width="50%"><img src="docs/images/tasks.png" alt="A table of tasks with a pixel-style button and a chart"><br><sub>The arcade button is <code>.style("90s arcade")</code></sub></td>
</tr>
</table>

## Same script, same program

AI models can answer the same question in two ways. V++ asks each question once, then locks the answer in a file next to your script.

```mermaid
flowchart LR
    A[app.vpp] --> B[Parser]
    B --> C{Known word?}
    C -- yes --> E[Generator]
    C -- no --> D[Claude Opus 5.6]
    D --> L[(app.vpp.lock)]
    L --> E
    E --> F[Fast generated code]
    F --> G[Real compilers check it]
```

### Test it on your own app

`vpp agree` has several agents compile your script, each in its own folder with its own time zone and language. Then it compares every file they made.

```console
$ vpp agree app.vpp
4 agents, the same lockfile

  agent-1                    24 files  36fab92d68b22960
  agent 2 with spaces        24 files  36fab92d68b22960
  Agent_3_UPPER              24 files  36fab92d68b22960
  agent-4/deeper/folder      24 files  36fab92d68b22960

PASSED: all 4 agents made the same program, byte for byte.
```

Add `--fresh` to see how AI agents answer *without* your lockfile. It lists each open word and where they split, which shows you what your script leaves unclear.

| Agents | How |
| --- | --- |
| Separate processes, free and fast | `vpp agree app.vpp` |
| The agent you chose | `vpp agree app.vpp --fresh` |
| Real subagents in a coding agent such as Claude Code | Say "Follow [agents/agree.md](agents/agree.md) for app.vpp" |
| Any command line agent | `vpp agree app.vpp --fresh --with "my-agent --print"` |

What we saw with real AI subagents on a new app:

| Test | Result |
| --- | --- |
| 4 agents with the same lockfile | **Byte-identical programs** |
| 4 agents with no lockfile | 3 different programs. They split on 3 of 15 look and color values, and on whether "today" means the database's date or UTC |

So keep the lockfile in git. It is what makes the guarantee hold.

Every push also [compiles all five scripts](.github/workflows/same.yml) on Linux, Windows and Mac, and fails unless the generated code is the same on all of them.

## Code that agents disagree on doesn't ship

<img src="brand/vee-guard.svg" alt="Vee the monkey holding the V++ shield" width="170" align="right">

Rust doesn't let unsafe memory through. V++ doesn't let through code that agents disagree about. Every `vpp build` needs both of these, and no option skips them:

1. **Three independent agents approve every piece of AI-written code.** All three must agree that it is correct and that your sentence has only one meaning.
2. **Four separate compiles give the same program**, byte for byte.

```console
$ vpp build trial.vpp
error[V003]: this sentence can mean more than one thing
  --> trial.vpp:15
   |
15 | every(1 day).does("delete old tasks")
   |
   = agent 1: "Old" could mean created more than some number of days ago, or past the due date...
   = help: reword the line so that it can only mean one thing

error: not shipped because of 1 error above. Nothing was built.
```

We planted three problems to test it: a delete that wiped other users' rows, a division by zero, and the vague sentence above. All three reviewers caught all three, and passed the correct code next to them.

Approvals are kept in the lockfile, so each piece of code is reviewed once. The `Dockerfile` and the Helm install script refuse a build that hasn't passed.

## No mystery code

Every generated line is tied to the script line that asked for it. If one isn't, the build stops.

```console
$ vpp trace examples/tasks.vpp backend/src/api.rs:60
backend/src/api.rs:60  q: Option<String>,
exists because of tasks.vpp:21
  tasks.vpp:21  crud(Task).owned().search(title).sort(-priority).page(10)
```

`vpp explain` lists every decision the compiler made for you, such as how long a sign-in lasts. Mistakes come with help:

```console
error: app.vpp:4: unknown keyword 'buton' in web-ui
    hint: did you mean 'button'?
```

## Quick start

You need [Python](https://www.python.org) 3.10+, [Node.js](https://nodejs.org) 22+ and [Rust](https://rustup.rs).

```sh
git clone https://github.com/master3716/VPP
cd VPP
pip install .

vpp new notes.vpp    # writes a small app with accounts and private notes
vpp run notes.vpp    # builds it and starts it on http://localhost:8080
```

The first build takes a few minutes. `vpp run` uses Docker to start the database. If you have your own PostgreSQL, set `DATABASE_URL` and you don't need Docker.

## Choose your agent

The starter app uses only built-in words, so it needs no AI. For your own words, pick the agent that does the AI's part:

```console
$ vpp compiler agent
Which agent should compile your scripts?
  Search: _
> claude      Claude Code
  codex       Codex
  pi          Pi
  opencode    OpenCode
  gemini      Gemini CLI
  claude-api  Claude API
```

It helps you sign in, lets you pick a model, and checks that it works before saving. `vpp compiler model` changes the model later. Any other command line agent works too: `vpp compiler agent custom --command "my-agent --print"`.

## Examples

| Script | What it makes |
| --- | --- |
| [login.vpp](examples/login.vpp) | Sign in, register and a private page |
| [tasks.vpp](examples/tasks.vpp) | The full web app above, with a Helm chart |
| [shop.vpp](examples/shop.vpp) | A Helm chart for three services and a nightly job |
| [todo-tui.vpp](examples/todo-tui.vpp) | The terminal app above |
| [docs.vpp](docs/docs.vpp) | The V++ documentation website, written in V++ |

## Docs

[![The V++ docs website](docs/images/docs.png)](docs/index.html)

The docs have a tutorial, a cheat sheet, recipes and a reference that shows the real code each word becomes. The site is [written in V++](docs/docs.vpp), and its search, page outline and dark mode come from two rules: `UI.layout(docs)` and a palette with `dark:`. To read it, download [docs/index.html](docs/index.html) and open it in a browser.

## Which language does it generate?

V++ is not tied to one. You say what you want, and what comes out should be whatever runs best for the job, whether that is C, C++, Rust or something else. You never have to read it.

In version 0.1 the compiler makes that choice in advance: Rust for servers and terminal apps, and React for pages. Letting the agent choose for each program is planned.

## Status

V++ 0.1 is an early prototype. The main gaps:

- Changing a field does not update a database table that already exists.
- There is no password reset, file upload or sign-in with other services.
- Reviewers read AI-written code but do not run it, so test what matters to you.
- Fixed words are generated by templates in the compiler. The AI handles open words, `.does()` and `widget()`.

Run the tests with `python -m unittest discover tests`.

## Meet Vee

<img src="brand/vee.svg" alt="Vee, the purple V++ monkey, waving" width="150" align="left">

Vee is the V++ mascot. She is a vervet, a small and clever monkey whose name starts with V, and her brow makes a V too. She guards the gate.

The logo, Vee and the colors are in [brand](brand). `python brand/make_brand.py` draws them all from one set of shapes.

<br clear="left">
