# 18. A device remembers what both sides last agreed on

Date: 2026-12-31. Status: accepted.

## Context

There is a file on the server and none on the disk. Is it new on the server, or was it deleted here? The two lists alone cannot tell.

## Options

1. **The newest time wins.** Clocks differ between computers, and a deleted file has no time.
2. **Watch the file system for events.** Knows what happened, but only while the program runs. Events can also be lost.
3. **Keep a third description**: the state in which both sides last agreed. Whoever differs from it is the one that changed.

## Decision

Option 3. `state.db` (SQLite) holds the server's list, the agreements and the cursor. A round compares all three. The same idea is behind a three-way merge in Git.

![Three descriptions](../images/three-states.svg)

The device is a small Python program without extra packages. It is a **simulation**: it runs on the same computer as the vault, one folder per device, and has no installer, no tray icon and no sign-in.

![One round](../images/sync-round.svg)

## Consequences

- The program may be stopped at any moment. Every step records its result, and the next round continues.
- A deletion is only sent for a version that this device has really held. If the file has changed on the server since, the edit wins and the file comes back.
- A changed file is recognised by its size and time, and then read. A program that changes a file and restores both would not be noticed.
- Names that some systems do not allow are not downloaded, and reported. The server's names are never trusted as paths.
- If both sides changed the same file, the last one that is sent becomes current and the other stays in the history. **Nobody is asked.** Changed in milestone 06, see [decision 19](0019-an-edit-names-its-base.md).
- Looking for changes means scanning the whole folder. With 500 files a quiet round took 0.17 seconds.
