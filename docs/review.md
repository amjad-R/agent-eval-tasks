# Review

## What the reviewer answers

Five questions, each with a yes or no and the evidence for it:

1. Is the instruction clear enough that the agent knows what is being asked?
2. Is the reference solution correct?
3. Is the answer out of the agent's reach?
4. Do the tests reject wrong work and accept right work?
5. Does the task give the same verdict on every run?

## Confirm by running

An opinion is not a finding. If the reviewer believes a wrong solution would pass, they write that solution, run it and attach the result. If it does pass, it becomes a new file in `controls/mutations/` once the tests are fixed, so the gap stays closed.

## Severity

| Level | Meaning | Effect |
|---|---|---|
| Blocker | breaks a blocking criterion in [task-standard.md](task-standard.md) | one is enough to send the task back |
| Note | weakens a judged criterion | collected, fixed together |

## How a finding is written

Every finding has four parts:

- **Evidence**: the input or situation that exposes the problem
- **What got through**: the wrong solution that passed, or the right one that failed
- **Where**: file and line
- **Fix**: what to change

A finding without evidence is a suggestion, and is marked as one.

## The loop

```
submit -> automated checks -> review findings -> fix -> automated checks again, from the start
       -> ... -> human sign-off
```

A fix never skips ahead. Changing a test to close one gap can open another, so the whole sequence runs again and the task version is bumped. The last step is always a person reading the task end to end.
