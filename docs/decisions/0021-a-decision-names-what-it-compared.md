# 21. A decision names the versions that were compared

Date: 2026-12-31. Status: accepted.

## Context

A person looks at both halves of a conflict and chooses one. That takes minutes. The other device may upload a new edit meanwhile.

## Options

1. **Apply the choice to whatever is current.** This is the silent overwrite again, one step later.
2. **Lock both files while somebody looks.** A closed laptop would hold the lock.
3. **The request names the two versions that were compared.** If either has changed, the answer is `409 version_changed`.

## Decision

Option 3.

![A late decision](../images/late-decision.svg)

There are three answers to a conflict, and none of them removes a content:

![The three answers](../images/conflict-decisions.svg)

`python -m device resolve` sends the versions that are in **this** folder, because those are the ones its user could open. The page sends the versions that its dialog has shown.

## Consequences

- After a `409` nothing has happened. The person looks again, now at the new version.
- "Keep the other one" copies no bytes. The new version uses the same object as the copy. The rule from [decision 13](0013-retention-in-the-worker.md), delete bytes only after their last row, already covered that.
- Every answer can be taken back: from the trash or from the history, for 30 days.
- The page marks lines that the other side does not have. It is a reading aid for small text files, not a merge tool.
