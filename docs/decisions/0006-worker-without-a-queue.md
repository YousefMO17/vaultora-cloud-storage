# 6. Clean up with a polling worker, not a queue

Date: 2026-12-31. Status: accepted.

## Context

Some work has no user waiting for it: removing parts that nobody came back for, and finishing a completion whose process died. Unfinished parts take real space and no file list shows them.

## Options

1. **A timer inside the API process.** No new container. With two API processes there are two timers, and a crash of the API stops the cleanup of its own crash.
2. **A separate process that asks the database once a minute.** The tables already say what is left to do.
3. **A message queue.** Immediate, and it spreads work over many workers. It adds a service, and a lost message still needs a periodic check like option 2.
4. **A lifecycle rule in the object store** that removes old multipart uploads. It cannot update our rows or finish a completion.

## Decision

Option 2: the same image with a different command.

## Consequences

- Cleanup may start up to a minute late. Nobody waits for it.
- Every step can be repeated. A round that dies half way is continued by the next one.
- The worker is healthy only if a round succeeded in the last three minutes, so a stopped database shows up as an unhealthy worker.
- Two workers at the same time would do some work twice, without harm. Nothing here needs more than one.

Revisit when a job must start immediately or when one worker falls behind.
