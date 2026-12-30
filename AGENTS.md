# Working on V++

This file is for anyone who changes V++ itself, person or agent. To *use* V++, read the [docs](https://master3716.github.io/VPP/).

## What V++ is

A declarative language, simpler than Python, whose compiler has an AI model inside. One script becomes a Rust server with PostgreSQL, a React site, a Helm chart or a terminal app. The bet: V++ is to vibecoding what C was to assembly.

These ideas come from the owner and decide every design question:

1. **Same script, same program.** On any computer, byte for byte. The AI is asked once for each open word, and the lockfile keeps the answer.
2. **Nothing ships until agents agree.** Three reviewers approve all AI-written code, and four compiles must match. No option skips this.
3. **Best performance, whatever the language.** The compiler picks the language, not the user.
4. **The user never reads generated code.** Every error names a line of the script, and says what to write instead.
5. **Few words, plain words.** `button(login).style("apple")`, not configuration.

## Start

```sh
python -m vpp run examples/todo-tui.vpp     # use the compiler from this folder
python tools/check.py --fast                # tests and lint, about a minute
python tools/check.py                       # everything, with the real compilers
python tools/check.py --fix                 # also rewrite the reference pages and docs/index.html
```

Python 3.10 or newer, **standard library only**. `vpp` must start without `pip install`. Node.js, Rust and PostgreSQL are downloaded when missing (`vpp/deps.py`).

## How a script becomes a program

`parser.py` → `app.py` (checks it all, collects the open words) → `resolve.py` (asks the AI, checks the answer, locks it) → `web.py`, `backend.py`, `helm.py`, `tui.py` (write the code) → `review.py` (the gate) → `compiler.py` (runs the real compilers).

| File | What it does |
| --- | --- |
| `vpp/keywords.py` | **Every word of the language.** The checker, the docs and the editors all read this table |
| `vpp/parser.py` | Lines to `Stmt`. `s.mod("x")` finds `.x()`, and `s.said("edit")` finds `.edit("...")` with a sentence |
| `vpp/app.py` | Rules between lines, and which questions the AI gets |
| `vpp/resolve.py` | Questions for the web and server, checks on answers, the lockfile, suggestions |
| `vpp/terminal.py` | The same for terminal apps |
| `vpp/parts.py` | Cuts the source of one ready-made part out of the runtime, for `.edit()` |
| `vpp/web.py`, `backend.py`, `tui.py`, `helm.py`, `host.py`, `deploy.py` | Code generators |
| `vpp/emit.py` | Output files. Every line knows which script line caused it |
| `vpp/runtime/` | Fixed code copied into apps: `web/src/lib.tsx`, `web/src/base.css`, `backend/`, `tui/src/engine.rs` (keys, layout), `tui/src/parts.rs` (drawing) |
| `vpp/review.py` | The gate, reviewers, and errors V001 to V006 |
| `vpp/testing.py`, `pgwire.py` | `with tests:`: the steps, the temporary database, and a tiny PostgreSQL client |
| `vpp/broker.py` | A small message queue for `vpp run` and tests, in place of RabbitMQ |
| `vpp/race.py` | `compute`: C, C++ and Rust versions race |
| `vpp/agree.py` | Compares compiles by several agents |
| `vpp/agents.py` | Claude Code, Codex, Pi, OpenCode, Antigravity, the APIs, and sign-in |
| `vpp/deps.py`, `pg.py`, `run.py` | Missing tools, the private PostgreSQL, `vpp run` |
| `vpp/project.py`, `cli.py`, `update.py` | `vpp init`, commands, updates |
| `vpp/lsp.py`, `editor.py`, `editors/` | Language server, Neovim and VS Code |
| `docs/` | The website, **written in V++**. `pages/reference/` and `index.html` are made by tools |
| `tests/everything/` | Scripts that use every terminal word and `.edit()`, compiled for real by `tools/check.py` |
| `tests/live.py` | Starts generated servers for real: data changes, the tests in `server.vpp`, a terminal app on a server, and attacks on accounts and uploads |
| `tests/online.py` | Puts an app online with Docker and in Kubernetes, and restores a backup. Runs on GitHub |
| `tests/evaluate/`, `tools/evaluate.py` | 54 sentences that measure how well an agent does the AI's part |
| `tools/holes.py` | Looks up the libraries in apps in a database of security holes, every week on GitHub |
| `tests/stable/` | Scripts and lockfiles of released versions. **Never change them.** They must never ask the AI again |

## Rules that are easy to break

- **Deterministic output.** No time, randomness, set order or absolute paths in generated code. Sort. Two compiles must give the same bytes.
- **The id of a question** is a hash of its kind, sentence and `context`. Put in `context` only what the answer may depend on. A change there asks every user's AI again and voids their approvals, which we promise never to do. A better prompt text alone does not. `schema_sql` in `backend.py` is part of it: the real tables come from `tables()` and `migrate.rs`.
- **Every generated line needs a script line** (`f.w(text, loc)`). The compiler refuses code that no line asked for.
- **AI code is hostile until checked.** Check it with code first (`extra_problems`, `edit_problems`, `terminal.common`), then the reviewers. A new kind of question needs both, a dummy answer in `lsp.DUMMY`, and `"code"` in its answer so that the gate reviews it.
- **The AI must be able to say no.** `CANNOT: why. TRY: a sentence that works.` Never let it do half of a wish silently.
- **Data is never deleted by itself.** `migrate.rs` changes tables. What cannot be kept stops the server, with the line to fix.
- **Never weaken the gate**, a checksum in `deps.py` or a server rule to make something pass.
- Secrets never go into a script, the repo or a log.

## Recipes

**Add a word.** `keywords.py` (with `summary` and `example`) → its generator → runtime code if it draws something → a group in `docs/make_reference.py` → a test. For a terminal word, add it to `tests/everything/terminal.vpp` too. For web parts, add it to `parts.WEB`.

**Change a ready-made part.** Edit `lib.tsx` or `parts.rs`. Users who changed that part with `.edit()` keep their copy, so never remove what a copy imports from `../lib`, or calls on the server.

**Answer questions as the AI**, to try something without an agent:

```sh
python -m vpp ask app.vpp                          # the open questions, as JSON
python -m vpp answer app.vpp answers.json --by me  # {"id": {"code": "...", "notes": ""}}
python -m vpp compile app.vpp                      # writes the code without the gate
python -m vpp review app.vpp --prepare reviews     # one folder for each reviewer. Then --check reviews
```

**Test a real server.** `python tests/live.py`. As root, set `VPP_TEST_DATABASE` to a PostgreSQL where it may make databases.

**Look at the result.** Tests do not see a broken layout. Open web pages in a browser at 390 px and on a desktop, and run terminal apps at 60 and 100 columns. For a server, set `DATABASE_URL` or use `vpp run`.

## Docs

- Every change that a user can see goes into `docs/pages/`, in the same commit. Then `python tools/check.py --fix`.
- Never edit `docs/pages/reference/`, `docs/index.html` or `*.lock` by hand.
- Short sentences and simple words. Show the code first. Say what does not work.
- What `.does()`, `.edit()` and `widget()` can do is explained once, in `docs/pages/guides/your-own-words.vpp`. Link to it instead of repeating it.
- `README.md` sells, `docs/` teaches, `SPEC.md` says why, and this file says how. Keep the brand: dark purple, and Vee the monkey.

## Releases

1. Change the version in `vpp/__init__.py` and `pyproject.toml`.
2. Push to `main`, and wait for the checks. `Check` runs `tools/check.py`, `Same program everywhere` compares systems, and `Bare computer` starts on machines with no tools.
3. **The owner publishes the release on GitHub.** `release.yml` then builds the programs, and `vpp update` finds them.
4. Copy the released scripts of `examples/` and `tests/everything/`, with their lockfiles, to `tests/stable/<version>/`.

## Known gaps

- Claude is the agent we support. The others are best effort: real sign-ins were not tested for each of them.
