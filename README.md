<div align="center">

<img src="brand/banner.png" alt="V++. Say what you want. Decide what matters. Prove it. With Vee, the purple monkey." width="820">

# V++

AI can write your app. V++ makes sure that <b>you</b> made the decisions, and that the app keeps them.

[![Check](https://github.com/master3716/VPP/actions/workflows/check.yml/badge.svg)](https://github.com/master3716/VPP/actions/workflows/check.yml)

[Quick start](#quick-start) · [Why](#why) · [The plan](#the-plan) · [The questions](#it-asks-what-you-did-not-say) · [The check](#it-tries-to-break-your-app) · [Ready-made apps](#ready-made-apps) · [Docs](https://master3716.github.io/VPP/)

</div>

```console
$ vpp plan "my football team says who comes to training. Only coaches plan the sessions"
$ vpp build      # your coding agent writes the app, in any language
$ vpp check      # V++ signs in as different people and tries to break every rule

BROKEN see(User, phone).by(owner, coach)
         main.vpp:24: Ben, with an account, saw the phone of Ann's account
         request  GET /api/users
```

## Why

Ask an AI for an app and you get one. How good it is depends on what you knew to ask. Someone with experience says who may see what. Someone without never hears that there was a question. That gap is the problem, and better models hide it instead of closing it: they guess, and you never see the guess.

V++ puts one short file between what you say and the code. It asks about what is missing, and then it checks that the running app does what the file says.

```mermaid
flowchart LR
    A[Your words] --> B[The plan]
    B --> C{Something missing?}
    C -- V++ asks you --> B
    C -- no --> D[Your agent writes normal code]
    D --> E{V++ tries to break it}
    E -- broken --> D
    E -- holds --> F[Done]
```

## The plan

You can read it in a minute, and it says everything that matters:

```python
data Answer:
    session: Session
    player: User
    coming: yes | no
    note: text?

with people:
    sign-up(invited)
    role(coach)

with rules:
    add(Session).by(coach)
    freeze(Session).when(status: done)
    see(Answer).by(session)                # whoever can see the training
    see(Answer, note).by(owner, coach)     # but why I can't come is not for everyone
    change(Answer).by(owner)
```

The code belongs to you. It is normal code in any language, with nothing from V++ in it. The [whole example](examples/training) is a plan, a Node.js app and one more small file.

## It asks what you did not say

```console
It looks private, and more people can see the rest.
Who can see the phone of an account?
> Only the person themself and every coach
  Everyone who can see the rest
  I don't know yet
```

The questions come from fixed rules and not from an AI, so everybody gets the same ones, beginner or not. Your answers become lines in the plan. [All questions](https://master3716.github.io/VPP/#/questions)

## It tries to break your app

`vpp check` starts the app, makes accounts for Ann, Ben and one person for each role, and sends real requests: almost 200 for the example. It looks at what happened, and not at what the app says:

```console
BROKEN delete(Project).by(owner)
         main.vpp:35: Ben, with an account, deleted Ann's project
         request  DELETE /projects/360635944
         answer   403 {"error": "not yours"}
```

This app said no, and deleted the project anyway. And when a request is refused for *everyone*, V++ calls that unproven and not safe, because the address may just be wrong.

We put 27 mistakes into three test apps, one at a time: a list that shows everyone's rows, a private message in an invisible part of a page, someone who makes themselves an admin. It found all 27, and reported nothing on the apps without mistakes. These were our own test apps, so [read what it cannot see](https://master3716.github.io/VPP/#/check). A check that passes is not a proof that an app is safe.

It also works on [an app that you have already](https://master3716.github.io/VPP/#/existing).

## Quick start

Linux and Mac:

```sh
curl -fsSL https://master3716.github.io/VPP/install.sh | sh
```

Windows, in PowerShell:

```powershell
irm https://master3716.github.io/VPP/install.ps1 | iex
```

This puts one program, `vpp`, on your PATH. It needs no admin rights and no Python. `vpp update` gets newer versions later. Then:

```sh
vpp compiler agent         # once: choose Claude Code, Codex, Gemini or another agent
vpp init my-app
cd my-app
vpp plan "what you want"
vpp build
```

Already in Claude Code or another agent? `vpp init` also makes a `VPP.md` that tells it how to work: ask the open questions, never answer for you, and be done only when `vpp check` says so.

# Ready-made apps

V++ can also write an app itself, from a script with fixed words. This is how V++ started, and scripts from before 0.5 work as they did. One script becomes a web app, a website, a Helm chart or a terminal app.

[What it can build](#what-it-can-build) · [How it stays the same](#same-script-same-program) · [The gate](#code-that-agents-disagree-on-doesnt-ship) · [The race](#the-fastest-language-wins) · [Editors](#your-editor-knows-it-too) · [Spec](SPEC.md)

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
| **Web apps** | `with backend:` and `with web-ui:` | A compiled server, a web frontend, PostgreSQL, RabbitMQ, accounts, email, uploads and a Dockerfile |
| **Tests** | `with tests:` | Steps that run on the real server at every build |
| **Going online** | `with host:` | HTTPS, a database and backups on one server |
| **Websites** | `with web-ui:` | Plain files for any web host |
| **Kubernetes** | `with helm:` | A Helm chart with services, scheduled jobs, autoscaling, ingress, databases and queues |
| **Terminal apps** | `with tui:` | One fast native program with tables, boards, leaderboards, forms, charts, buttons and live command output |

<table>
<tr>
<td width="50%"><img src="docs/images/terminal-board.png" alt="A terminal app with a board, a leaderboard and buttons"><br><sub>A terminal app. <a href="https://master3716.github.io/VPP/#/terminal">How to make one</a></sub></td>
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

Every push also [compiles all seven scripts](.github/workflows/same.yml) on Linux, Windows and Mac, and fails unless the generated code is the same on all of them.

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
   = suggestion:
   |
15 | every(1 day).does("delete tasks that were made more than 30 days ago")

error: not shipped because of 1 error above. Nothing was built.
```

We planted three problems to test it: a delete that wiped other users' rows, a division by zero, and the vague sentence above. All three reviewers caught all three, and passed the correct code next to them.

Approvals are kept in the lockfile, so each piece of code is reviewed once. The `Dockerfile` and the Helm install script refuse a build that hasn't passed.

## The fastest language wins

Which language is fastest for a calculation? V++ doesn't guess. For every `compute`, the AI writes it in **C, C++ and Rust**, and they race:

```python
compute("/api/primes")
    .takes(limit: int)
    .returns(count: int)
    .does("how many prime numbers are smaller than or equal to the limit")
```

1. All three answer the same 366 inputs. A version that is outvoted, crashes or touches memory it shouldn't is thrown out.
2. The rest are timed, and the fastest one wins. Rust wins ties, because it checks its own memory use.
3. Three agents review the winner, and the lockfile keeps it, so every computer builds the same code.

One race on a Linux server, with code written by an AI agent for [calculator.vpp](examples/calculator.vpp):

| Calculation | C | C++ | Rust |
| --- | --- | --- | --- |
| Median of 20,000 numbers | **20.5 µs** | 20.4 µs | 21.6 µs |
| Best streak in 20,000 days | **8.9 µs** | 8.9 µs | 10.8 µs |
| Primes up to 50,000–100,000 | **0.56 µs** | 0.57 µs | 2.96 µs |

C and C++ tied each time, and C comes first in a tie between them. Servers and terminal apps are always Rust, and pages are React.

## Your editor knows it too

![A V++ script in VS Code, with a misspelled word underlined and a one-click fix](docs/images/vscode.png)

```sh
vpp editor vscode    # also cursor, codium and windsurf
vpp editor nvim
```

The Neovim plugin works with LazyVim too. The command adds the file that LazyVim needs, and `.vpp` files get their own icon.

Errors as you type, one-click fixes, completion, docs on hover, go to definition and an outline. Other editors can use the language server: `vpp lsp`.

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

## Start one

```sh
vpp init my-app --kind app    # or --kind site, or --kind tui
cd my-app
vpp run                       # builds it and starts it on http://localhost:8080
```

You don't have to install anything else. If Node.js, Rust, a C compiler or PostgreSQL is missing, `vpp` downloads it into its own folder and leaves the rest of your computer alone.

The first build takes a few minutes. To use a PostgreSQL of your own, set `DATABASE_URL`. Queues and email work without installing anything too.

## Choose your agent

This agent writes your plans and builds your apps. In ready-made apps it writes the code for your own words:

```console
$ vpp compiler agent
Which agent should compile your scripts?
  Search: _
> claude      Claude Code
  codex       Codex
  pi          Pi
  opencode    OpenCode
  antigravity Antigravity CLI
  gemini      Gemini CLI, for companies
  claude-api  Claude API
  gemini-api  Gemini API
```

It helps you sign in, lets you pick a model, and checks that it works before saving. `vpp compiler model` changes the model later. Any other command line agent works too: `vpp compiler agent custom --command "my-agent --print"`.

## Examples

| Script | What it makes |
| --- | --- |
| [training](examples/training) | **A plan** with its app: who comes to training? |
| [login.vpp](examples/login.vpp) | Sign in, register and a private page |
| [tasks.vpp](examples/tasks.vpp) | The full web app above, with a Helm chart |
| [game-night](examples/game-night) | Leaderboards for board games, with admins for the app and for each table |
| [calculator.vpp](examples/calculator.vpp) | Three calculations in the language that won, with no database |
| [shop.vpp](examples/shop.vpp) | A Helm chart for three services and a nightly job |
| [todo-tui.vpp](examples/todo-tui.vpp) | The terminal app above |
| [docs](docs/main.vpp) | The V++ documentation website, written in V++ |

## Docs

[![The V++ docs website](docs/images/docs.png)](https://master3716.github.io/VPP/)

**[Read the docs](https://master3716.github.io/VPP/)**

They have a tutorial, the [language of plans](https://master3716.github.io/VPP/#/plan), a cheat sheet, recipes, guides to [testing](https://master3716.github.io/VPP/#/testing), [going online](https://master3716.github.io/VPP/#/online), [plain-word changes](https://master3716.github.io/VPP/#/words) and [terminal apps](https://master3716.github.io/VPP/#/terminal), and a reference that shows the real code each word becomes. The site is [written in V++](docs/main.vpp), with one file for each page, and its search, page outline and dark mode come from two rules: `UI.layout(docs)` and a palette with `dark:`. To read it offline, download [docs/index.html](docs/index.html) and open it in a browser.

## Status

V++ 0.5 is an early prototype. The main gaps:

- Plans are new. The check was tried on one app from other people, an open-source blog, where it first reported mistakes that were not there. That is repaired, but one app says little about the next one. We tried the whole way from a sentence to an app only twice, with Claude Code and two small apps.
- `vpp check` tries the rules of your plan. It does not look for other kinds of holes.
- Claude is the agent that is tested and supported. The others are best effort.
- Tests cover servers, not pages or terminal apps.
- Files are kept in the database, up to 10 MB each, and backups stay on your server until you copy them.
- Nobody outside the project has checked the security of the generated server.
- Fixed words are generated by templates in the compiler. The AI handles open words, `.does()`, `.edit()` and `widget()`. On the web and in the terminal, `.does()` adds around a part and `.edit()` changes a copy of it. What the server allows stays the same.

To work on V++ itself, start with [AGENTS.md](AGENTS.md). It is for people and for coding agents, and `python tools/check.py` runs every check.

Run the tests with `python -m unittest discover tests`. To make a release, change the version in `vpp/__init__.py` and `pyproject.toml`, then push a tag such as `v0.5.0`, or make the release on GitHub. GitHub builds the programs for every system and tests the installers.

## Meet Vee

<img src="brand/vee.svg" alt="Vee, the purple V++ monkey, waving" width="150" align="left">

Vee is the V++ mascot. She is a vervet, a small and clever monkey whose name starts with V, and her brow makes a V too. She guards the gate.

The logo, Vee and the colors are in [brand](brand). `python brand/make_brand.py` draws them all from one set of shapes.

<br clear="left">

## License

[MIT](LICENSE). The programs you make with V++ are yours.
