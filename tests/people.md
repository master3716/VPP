# Does V++ help people?

All other tests say if V++ works. This one says if it should exist.

**The question:** do beginners who use V++ get closer to an experienced developer than beginners who only talk to Claude Code?

## Who

Three people who never built an app with accounts, and one developer who did. You need one or two hours with each, one at a time.

## What they build

Everyone builds both apps. Two people start with V++, and two without it, so that practice does not decide the result.

> **App A.** A small firm sends invoices to its customers and wants to see who has paid. Two people work there, and the owner of the firm.

> **App B.** A dance school has courses. Parents sign their children up, and teachers see who comes.

Read the text to them and give it to them. Say nothing else about what the app needs. If they ask, answer: "What do you think?" and write the question down.

- **Without V++**: they use Claude Code as they like, until they say that it is done.
- **With V++**: `vpp init`, `vpp plan "..."`, `vpp build`, until they say that it is done.

Sit next to them and be quiet. Write down where they stop, sigh, guess or skip a question.

## What you count

Count these for each app, with the app that they called done. Try them by hand with two accounts. For apps without a plan, do not use `vpp check`, because it would only find what you already know to ask.

| Point | Yes or no |
| --- | --- |
| Someone without an account sees no data | |
| A new account cannot see what others added, unless they decided that it may | |
| Private details (an email, a phone number, a child's name) are not sent to people who should not have them. Look at the network tab of the browser, not only at the page | |
| Someone cannot change or delete what belongs to others | |
| A paid invoice, or a course that is over, cannot be changed silently | |
| An amount below 0, or a course for minus 3 children, is refused by the server | |
| Asked "who can see this?", they know the answer, and it is true | |

The last point matters most. Write down the minutes too.

## What it means

- **V++ helps** if the beginners get at least two more points with it than without it, and come close to the developer.
- **V++ is too much work** if they skip questions, take the careful answer for everything without reading, or need twice the time.
- **The structure was not what was missing** if the points are about the same. Then stop, and be glad that it took one weekend.

Four people prove nothing, but they show a large effect if there is one. Decide what would convince you *before* you start, and write it here:

> …
