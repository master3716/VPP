# V++: Draft Spec v0.1

Each section is marked with its status:

- **Core**: part of the original vision.
- **Proposed**: a suggested way to make the vision work, not yet agreed.
- **Open**: needs a decision.

## 1. Vision (Core)

V++ is a declarative programming language that is simpler to write than Python, with an AI model as its compiler. The user writes short, code-like keywords. The compiler produces the kind of program an experienced developer would write by hand: for example, a Rust backend and a React TSX frontend.

It aims to be for vibecoding what C was for assembly: the user works at a higher level and does not need to read what the compiler generates.

The compiler uses an existing model, such as Claude Opus 5.6. Training a new model is out of scope.

## 2. The guarantee (Core)

> The same script, compiled by the same model, always gives the same program, on any PC and any number of times.

"The same program" means the same behavior and the same-looking UI. The generated source and machine code may differ.

### Why this needs a mechanism

Hosted models do not promise identical output for identical input, so the model alone cannot provide the guarantee. Section 5 describes how the compiler would.

## 3. Syntax (Core idea, details Proposed)

The syntax is structured code, not free-form English. The examples below are illustrative, and the exact grammar is still open.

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

## 4. Fixed words and open words (Proposed)

- **Fixed words** belong to the language: `with`, `data`, `button`, `form`, `.style`, `.limit`. A normal parser reads them, and their meaning never changes.
- **Open words** are interpreted by the AI: `"apple"`, `"sunset"`, `"90s arcade"`. The user can invent any open word.

Open words are what make the language more than a UI library. They are also the main place where two builds could drift apart.

## 5. How the guarantee is kept (Proposed)

1. **Parse.** A normal parser turns the script into a structure. No AI is involved.
2. **Resolve.** The first time an open word appears, the AI turns it into an exact definition.
3. **Lock.** The definition is saved in a lockfile that travels with the script. Later compiles read it instead of asking the AI again.
4. **Generate.** The AI writes the implementation from the script and the locked definitions.
5. **Check.** The compiler tests behavior and compares the UI with the definitions. A failed build is retried, then rejected with an error.

Example of a locked definition:

```
style "apple":
    radius: 12px
    font: system-ui, 17px, semibold
    padding: 12px 22px
    background: palette.primary
```

The user never has to write this file, but can edit it.

### Limits

- The guarantee depends on the lockfile. Without it, the AI may resolve an open word differently.
- Tests can catch differences in behavior, but cannot prove that two builds match in every case.
- Saving the generated code as well would make repeat builds exact. See Open question 2.

## 6. Decisions the user did not write (Proposed)

Short scripts leave a lot unsaid, such as how long a login lasts. Three layers handle this:

1. **Fixed defaults** for common needs, with secure choices for anything related to security.
2. **Optional detail** when the user cares, such as `.limit(5 per minute)`.
3. **An explain command** that lists every decision the compiler made.

When rules conflict, the order must be fixed. Suggested rule: the palette controls color, and the style controls shape.

## 7. Performance (Core goal)

The output should perform like a program written directly in the target languages. The AI writes Rust and TSX, and the normal toolchains build them.

Using Rust does not by itself make a program fast, since a poor query or algorithm is still slow. Performance claims should be backed by benchmarks.

## 8. Debugging (Core idea, details for later)

While compiling, the AI marks each part of the generated code and links it to the script line that justifies its existence. Debugging then works through those links, so a problem in the generated code leads back to a line in the script.

Two possible benefits to explore:

- Generated code with no matching script line can be flagged as unjustified.
- Errors can be shown in terms of the script, so the user does not need to read Rust or TSX.

## 9. First milestone (Proposed)

**Step 1: test the guarantee.** Support only `palette`, `button`, `text`, `input` and `style`, compiled to a web page. Compile the same script 20 times with a shared lockfile. It passes if the page looks identical every time.

**Step 2: a full login app.** Compile the fuller example in section 3 into a working Rust backend and React frontend.

## 10. Open questions

1. When a script is vague, should the compiler pick a default, ask once and save the answer, or refuse to compile?
2. Should the lockfile hold only definitions, or the generated code too?
3. Must the guarantee hold without the lockfile? If so, a hosted model cannot provide it.
4. What happens to locked definitions when the user changes to a newer model?
5. How does a user write custom logic that no keyword covers?
6. Which targets come after web: mobile, desktop, command line?
7. What is the file extension? Suggested: `.vpp`, since `.v` is already used by Verilog and the V language.
