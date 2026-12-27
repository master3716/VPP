# Test a script with several subagents

Instructions for a coding agent that can start subagents. A person asks for it like this:

> Follow agents/agree.md for app.vpp

They may add a number of agents (the default is 4) and the word "fresh". Fresh means that each agent answers the open words itself, without the lockfile.

1. Pick a new empty folder outside this repository, such as one from `mktemp -d`. From the root of this repository, run
   `python3 -m vpp agree SCRIPT --agents N --prepare FOLDER`, and add `--fresh` if asked.
2. Start one subagent for each folder it lists, all at once. Give each one only this, with its own folder:
   "Follow the instructions in FOLDER/TASK.md exactly. Work only in that folder. Do not look at the folders next to it."
   Do not tell an agent what the others answered.
3. When all of them are done, run `python3 -m vpp agree SCRIPT --check FOLDER`.
4. Report what that command printed. It reads the files itself, so go by its result and not by what the agents said. If it failed, say which files or open words differ.

Do not fix, edit or repeat an agent's work to make the test pass.
