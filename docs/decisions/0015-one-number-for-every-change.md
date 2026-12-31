# 15. Every change of an owner gets the next number, and later ones wait

Date: 2026-12-31. Status: accepted.

## Context

A device wants to ask "what is new since last time?". The answer must never skip anything, because a device that misses one change stays different forever and nobody notices.

## Options

1. **Compare times** (`changed_at > last time`). Two transactions do not commit in the order of their clocks. A slow one appears later with an older time.
2. **A PostgreSQL sequence.** Fast, with the same hole: number 8 can be visible while number 7 is still being written. A device that saw 8 never asks for 7.
3. **One counter row per owner.** Its row stays locked until the commit, so numbers become visible in their order.
4. **Read the write-ahead log** (logical decoding). Complete and ordered. Needs another process, a replication slot to look after, and more rights.

## Decision

Option 3. Triggers on `files` and `folders` take the next numbers from `change_heads` and write them to `changes` in the same transaction as the change itself. They work per statement, so deleting a folder with 1,000 files takes one step, not 1,000.

Triggers and not Python code, because a forgotten call would be exactly the silent gap described above. The application's role may read `changes` and cannot write it.

![Change order](../images/change-order.svg)

## Consequences

- Writes of one owner happen one after another. Each is short, because the bytes are stored before. Different owners do not wait for each other.
- Every code path that changes files or folders takes the owner's lock first. Without that order, two of them could wait for each other.
- The cost was not visible in a measurement: 15.3 ms for a small upload with the triggers and 14.9 ms without them.
- **What would change this:** one owner with hundreds of writes per second, for example a shared company folder. Then the counter belongs to a smaller unit, such as a shared folder.
