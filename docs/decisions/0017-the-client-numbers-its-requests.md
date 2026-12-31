# 17. The client numbers its requests

Date: 2026-12-31. Status: accepted.

## Context

A device sends a file and the line breaks. It cannot know whether the request arrived. Sending again creates another version. Not sending again may lose the file.

## Options

1. **Compare contents** and ignore an upload that equals the current version. Fails when somebody has changed the file in between, and forbids saving an older text on purpose.
2. **An id that the client chooses.** The server remembers which version the id has made.

## Decision

Option 2. `POST /api/files` accepts an `Idempotency-Key`. The id and the new version are written in one transaction. The same id again returns the first result, also after newer versions have followed. `GET /api/operations/{id}` answers whether a request was done. Large uploads need no such id, because the id of the upload already does this.

The device writes the id into `state.db` **before** it sends.

![A lost answer](../images/lost-answer.svg)

## Consequences

- One upload becomes at most one version, also when both copies of a request arrive at the same time.
- The bytes of a repeated request are stored and then removed again. The id is checked after the upload, under the owner's lock.
- The server does not compare the content of a repeated request. A client that reuses an id for other content gets the old answer. The device never does that.
- Ids are forgotten after 30 days, or earlier when their version is removed. A device that repeats a request later than that creates another version.
- Renaming and deleting need no id. Doing them twice has the same result.
- The web page does not send an id yet. After a lost answer there, look at the list before uploading again.
