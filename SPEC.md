# V++: Draft Spec v0.5

Each section is marked with its status:

- **Core**: part of the original vision.
- **Proposed**: a suggested way to make the vision work, not yet agreed.
- **Open**: needs a decision.
- **Built**: works in the prototype. The [docs](docs/main.vpp) describe it in full.

## 0. The new direction (Core, Built in 0.5)

Everything below section 0 describes ready-made apps, the first idea of V++. In December 2026 the direction changed.

**The problem.** People will not read all the code that AI writes, and prompting has no structure. The result depends on what someone knew to ask, so the distance between a beginner and an expert is huge.

**The idea.** Keep the chat as the way in, but not as the place where decisions live. A short plan holds them. V++ finds what is missing and asks, an agent writes normal code, and V++ checks the running app.

**What was given up.** "The same script gives the same program" does not hold for code that an agent writes freely. For plans the promise is another one:

> The same decisions, always kept.

**What decides if it works.**

- **Open**: do beginners who use the questions get closer to an experienced developer? Three beginners and one developer build the same small app, with and without V++.
- **Open**: does the check find real holes in apps from other people, and do they want to keep it?

If both answers are no, the structure was not what was missing.

## 1. The first vision (Core, ready-made apps)

V++ is a declarative programming language that is simpler to write than Python, with an AI model as its compiler. The user writes short, code-like keywords. The compiler produces the kind of program an experienced developer would write by hand: in whichever language performs best for the job.

It aims to be for vibecoding what C was for assembly: the user works at a higher level and does not need to read what the compiler generates.

The compiler uses an existing model, such as Claude Opus 5.6. Training a new model is out of scope. The user picks the agent and model with `vpp compiler agent`.

## 2. The guarantee (Core)

> The same script, compiled by the same model, always gives the same program, on any PC and any number of times.

"The same program" means the same behavior and the same-looking UI. The generated source and machine code may differ.

### Why this needs a mechanism

Hosted models do not promise identical output for identical input, so the model alone cannot provide the guarantee. Section 5 describes how the compiler would.

## 3. Syntax (Core idea, Built)

The syntax is structured code, not free-form English. `vpp keywords` lists every word. In a web app, elements go inside a `page`, which the short examples below leave out.

```
UI.palette("sunset")

with web-ui:
    button(login).style("apple")
```

| Element | Meaning |
| --- | --- |
| `with <target>:` | Opens a block for one part of the program, such as `web-ui` or `backend` |
| `button(login)` | Declares an element and what it is for |
| `.style("apple")` | Modifies the element |
| `UI.palette("sunset")` | Sets a rule for the whole UI |

A fuller example:

```
data User: email, password

with backend:
    login(User).limit(5 per minute)

with web-ui:
    UI.palette("sunset")
    form(login).style("apple")
```

`User` is written once. The compiler generates the database table, the backend types, the frontend types and the connection between them.

## 4. Fixed words and open words (Built)

- **Fixed words** belong to the language: `with`, `data`, `button`, `form`, `.style`, `.limit`. A normal parser reads them, and their meaning never changes.
- **Open words** are interpreted by the AI: `"apple"`, `"sunset"`, `"90s arcade"`. The user can invent any open word.

Open words are what make the language more than a UI library. They are also the main place where two builds could drift apart.

## 5. How the guarantee is kept (Built, except the UI check)

1. **Parse.** A normal parser turns the script into a structure. No AI is involved.
2. **Resolve.** The first time an open word appears, the AI turns it into an exact definition.
3. **Lock.** The definition is saved in a lockfile that travels with the script. Later compiles read it instead of asking the AI again.
4. **Generate.** The compiler writes the program. Fixed words come from templates in the compiler. Code for `.does()`, `.edit()` and `widget()` is written by the AI and locked.
5. **Check.** The AI's answers are checked against a fixed shape and a list of risky calls, and are asked again if they fail. Rust and TypeScript then compile the result. Testing behavior and comparing the finished UI automatically is still to come.

A style is made of a few fields with a short list of allowed values, so there is little room for two answers to differ:

```
"radius": 12, "font": "system", "weight": 600, "density": "cozy", "border": 0,
"shadow": "soft", "fill": "solid", "case": "normal", "tracking": "tight"
```

A palette is a recipe of hues. The compiler turns it into exact colors that always have readable contrast.

The user never has to write this file, but can edit it.

### The gate (Core, Built)

Like Rust, the compiler refuses code that is not safe to ship. `vpp build` stops unless both checks pass, and no option skips them:

1. Three independent agents approve every piece of AI-written code. A vote is `pass`, `wrong` or `unclear`, and all three must pass it. Approval is a seal in the lockfile that covers one sentence and one exact piece of code.
2. Four separate compiles give the same program, byte for byte.

A build that passes gets `vpp-passed.json`. The `Dockerfile` and the Helm install script need it.

### Limits

- The guarantee depends on the lockfile. Without it, the AI may resolve an open word differently.
- Tests can catch differences in behavior, but cannot prove that two builds match in every case.
- The guarantee covers the generated source, and holds within one version of the compiler.

## 6. Decisions the user did not write (Built)

Short scripts leave a lot unsaid, such as how long a login lasts. Three layers handle this:

1. **Fixed defaults** for common needs, with secure choices for anything related to security.
2. **Optional detail** when the user cares, such as `.limit(5 per minute)`.
3. **An explain command** that lists every decision the compiler made.

When rules conflict, the order must be fixed. Suggested rule: the palette controls color, and the style controls shape.

## 7. Performance (Core goal)

The generated language is a detail, and Rust and React are only examples. The agent that compiles should pick what performs best for the job: C, C++, Rust or anything else. Best performance is the one fixed requirement.

**Partly built.** For `compute`, the AI writes C, C++ and Rust versions. They run on the same inputs, wrong and unsafe versions are thrown out, and the fastest one is kept in the lockfile. Servers and terminal apps are always Rust, and pages are always React. Code that uses the database stays in Rust, because the database does nearly all of that work.

Using Rust does not by itself make a program fast, since a poor query or algorithm is still slow. Performance claims should be backed by benchmarks.

## 8. Debugging (Core idea, first part Built)

While compiling, the AI marks each part of the generated code and links it to the script line that justifies its existence. Debugging then works through those links, so a problem in the generated code leads back to a line in the script.

What works now:

- `vpp trace` goes from a generated line to its script line, and back.
- Generated code with no matching script line stops the build.
- Errors from the Rust and TypeScript compilers name the script line.

Still to design: following a problem in a running app back to the script.

## 9. Milestones

**Step 1: test the guarantee. Done.** Anyone can repeat this on their own script with `vpp agree`. Four agents compiled five scripts with shared lockfiles. Every generated file was byte-identical, and so was the finished docs page. `.github/workflows/same.yml` repeats the test on Linux, Windows and Mac.

**Step 2: a full login app. Done.** `examples/login.vpp` compiles into a working Rust backend and React frontend.

**Also built:** tests that run on the real server, data changes that never lose rows, email, uploads, Google sign-in, one-server hosting with backups, a language server with VS Code and Neovim plugins, RabbitMQ, timed jobs, custom routes, Helm charts, terminal apps and static websites.

## 10. Choices made in the prototype

These were open questions. The prototype had to pick an answer, and each one can still change.

1. **Vague scripts:** the compiler uses a safe default and lists it in `vpp explain`. Open words are asked once and saved.
2. **What the lockfile holds:** definitions, and the code the AI wrote. Code from templates is not in it.
3. **Without the lockfile:** the guarantee does not hold for open words. Three agents that started without one made programs that behaved the same but were not identical.
4. **Custom logic:** `.does("...")` on the backend, and `widget("...")`, `.does("...")` and `.edit("...")` on the web and in the terminal. There, `.does()` can restyle a part, add things around it, and hide, mark or reword rows, and in the terminal it can also add keys. `.edit()` gives the AI the source of a ready-made part and keeps the changed copy for that line. Neither can change what the server sends or allows.
5. **File extension:** `.vpp`.

## 11. Open questions

1. What happens to locked definitions when the user changes to a newer model? Today they stay until their entry is deleted.
2. Should servers, terminal apps and pages race too? Fixed words come from templates, which are written in one language each.
3. How should a changed data field update an existing database?
4. Reviewers read AI-written code. Should the compiler also run it, for example against a test database?
