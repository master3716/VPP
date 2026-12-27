# Review a script's AI-written code with subagents

Instructions for a coding agent that can start subagents. A person asks for it like this:

> Follow agents/review.md for app.vpp

V++ does not build a script until three independent agents approve every piece of code that the AI wrote for it.

1. Pick a new folder outside this repository. From the root of this repository, run
   `python3 -m vpp review SCRIPT --prepare FOLDER`. If it says that there is nothing to review, stop here.
2. Start one subagent for each folder it lists, all at once. Give each one only this, with its own folder:
   "Follow the instructions in FOLDER/reviewer-N/TASK.md exactly. Work only in that folder."
   Do not tell a reviewer who wrote the code, what you think of it, or how the others voted.
3. When all of them are done, run `python3 -m vpp review SCRIPT --check FOLDER`.
4. Report what that command printed.
   - V002 means that the code was wrong and has been thrown away. Run `python3 -m vpp ask SCRIPT`, write new code that answers the reviewers' reasons, lock it with `vpp answer`, and start again at step 1 with new reviewers.
   - V003 means that the sentence is unclear. Only the person can say what they meant, so show them the reasons and ask.

Never write or change a vote yourself, and never edit a seal in the lockfile.
