# 20. A late edit becomes a second file, and a row says why

Date: 2026-12-31. Status: accepted.

## Context

The server has noticed a conflict. The bytes of the later edit are already stored. What happens to them?

## Options

1. **Refuse the upload.** The work then exists on one disk only, on a device that may be offline again soon.
2. **Make it a version** and mark the file. Only one of the two is visible in a folder, and a program that opens the file sees one of them without a hint.
3. **Merge automatically.** Possible for some text, wrong for a spreadsheet, a photo or a contract. A merge that looks right and is not is worse than a question.
4. **Store it as a file beside the original**, and remember that the two belong together.

## Decision

Option 4. `notes.txt` stays as the first device left it. The later edit becomes `notes (conflict from desktop).txt`. The ending stays, so the same program opens it. A row in `conflicts` connects the two files and keeps the version that both came from.

![A conflict](../images/conflict.svg)

Both halves are ordinary files. Sync, versions, the trash, backups and the page needed no special case for them.

## Consequences

- Both texts are on every device, also on one that is offline again. Editing can continue in both.
- The name is a hint for people. The program relies on the row, so renaming the copy changes nothing.
- The device chooses the name it is known by. Only letters, digits, spaces, `_` and `-` of it get into a file name.
- A conflict is open while both files are in use. Deleting either one answers the question. Bringing it back from the trash asks again.
- Several devices may be late. Each gets its own copy and its own row.
- If nobody ever decides, both files simply stay. Nothing expires.
