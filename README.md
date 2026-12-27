# V++

A declarative programming language that is simpler to write than Python, with an AI model as its compiler.

You write short, code-like keywords. V++ compiles them into the kind of program an experienced developer would write by hand, such as a Rust backend and a React TSX frontend.

> **Status:** early design. There is no working compiler yet, and the syntax may change.

## Example

```
data User: email, password

with backend:
    login(User).limit(5 per minute)

with web-ui:
    UI.palette("sunset")
    form(login).style("apple")
```

This script describes a login app: its data, its backend, and a UI that follows one palette and one style.

## Goals

- **Simple:** you describe what you want, and the compiler works out how to build it.
- **Consistent:** the same script, compiled by the same model, always gives the same program. The generated code may differ, but the behavior and the look may not.
- **Fast:** the output should perform like a program written directly in the target languages.
- **Traceable:** every part of the generated code links back to the script line that justifies it.

## Read more

See [SPEC.md](SPEC.md) for the draft design, the first milestone and the open questions.
