# 16. The feed tells the latest state of each item, not its story

Date: 2026-12-31. Status: accepted.

## Context

`changes` could hold one row per event or one row per file.

## Options

1. **A log of events.** Tells everything that happened. Grows forever, or old entries are removed and devices that were away too long must start again. A device repeats every step, also those that no longer matter.
2. **One row per item with the number of its latest change.** A new change moves the item to the end.

## Decision

Option 2. The answer contains the item as it is now, or nothing if it is gone. The row of a deleted item stays, because it is how a device learns about the deletion.

![Change feed](../images/change-feed.svg)

A cursor also contains an `epoch`. Restoring a backup changes it, because the restored vault would give the same numbers to different changes. The old cursor is then answered with `410 cursor_expired`, and the device reads everything again.

## Consequences

- Reading from the beginning gives the whole vault. A new device needs no second route, and a device that was away for a year needs no special case.
- Applying the same answer twice changes nothing, so a lost answer is simply asked for again.
- The feed cannot say who changed something, or what an item was called in between. The history of versions covers the content.
- An item may appear on a later page a second time if it changes while a device is reading.
- Rows of deleted items are never removed. They are small: 200,100 rows took 30 MB with their indexes.
- After a restore, a device cannot tell "deleted since the backup" from "new here". It keeps the file and sends it again. An extra file is easier to repair than a missing one.
