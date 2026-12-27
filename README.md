<div align="center">

# V++

**Say what you want. Get real Rust and React.**

A small language that is simpler than Python, with an AI model inside its compiler.<br>
One script becomes a web app, a website, a Helm chart or a terminal app.

[![Same program everywhere](https://github.com/master3716/VPP/actions/workflows/same.yml/badge.svg)](https://github.com/master3716/VPP/actions/workflows/same.yml)

[Quick start](#quick-start) · [What it can build](#what-it-can-build) · [How it stays the same](#same-script-same-program) · [Docs](docs/docs.vpp) · [Spec](SPEC.md)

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

You write `Task` once. The database, the Rust server and the React pages all follow it. Words the language doesn't know, like `"northern lights"` or `"90s arcade"`, are worked out by the AI.

## What it can build

| | You write | You get |
| --- | --- | --- |
| **Web apps** | `with backend:` and `with web-ui:` | A Rust server (axum), a React + TypeScript frontend, PostgreSQL, RabbitMQ, accounts, a Dockerfile and a compose file |
| **Websites** | `with web-ui:` | Plain files for any web host |
| **Kubernetes** | `with helm:` | A Helm chart with services, scheduled jobs, autoscaling, ingress, databases and queues |
| **Terminal apps** | `with tui:` | One fast Rust program with tables, forms, charts and live command output |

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
    E --> F[Rust, React, Helm]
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
| The Claude API | `vpp agree app.vpp --fresh` |
| Real subagents in a coding agent such as Claude Code | Say "Follow [agents/agree.md](agents/agree.md) for app.vpp" |
| Any command line agent | `vpp agree app.vpp --fresh --with "my-agent --print"` |

What we saw with real AI subagents on a new app:

| Test | Result |
| --- | --- |
| 4 agents with the same lockfile | **Byte-identical programs** |
| 4 agents with no lockfile | 3 different programs. They split on 3 of 15 look and color values, and on whether "today" means the database's date or UTC |

So keep the lockfile in git. It is what makes the guarantee hold.

Every push also [compiles all five scripts](.github/workflows/same.yml) on Linux, Windows and Mac, and fails unless the generated code is the same on all of them.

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

vpp new notes.vpp      # writes a small app with accounts and private notes
vpp build notes.vpp    # the first build takes a few minutes
```

Run it with Docker, which starts the database too:

```sh
cd build/notes
docker compose up --build   # then open http://localhost:8080
```

The starter app needs no API key, because it only uses built-in words. To use your own words, choose one:

- **With the Claude API:** set `ANTHROPIC_API_KEY`, then build.
- **With a coding agent:** `vpp ask app.vpp` prints the questions and `vpp answer app.vpp answers.json` checks and locks the answers.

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

## Status

V++ 0.1 is an early prototype. The main gaps:

- Changing a field does not update a database table that already exists.
- There is no password reset, file upload or sign-in with other services.
- Code from `.does()` and `widget()` is compiled and checked for risky calls, but you should read it before you rely on it.
- Fixed words are generated by templates in the compiler. The AI handles open words, `.does()` and `widget()`.

Run the tests with `python -m unittest discover tests`.
