# 19. An edit names the version it was made from

Date: 2026-12-31. Status: accepted.

## Context

Two devices edit version 1 of a file without a connection. Until milestone 05 the second upload simply became the current version. The server could not know that its author had never seen the first one, because the request did not say so.

## Options

1. **Compare times.** The clocks of two computers differ, and the later save is not the better one.
2. **Lock a file while somebody edits it.** Impossible without a connection, which is exactly the case we care about.
3. **Let the client decide.** It asks first and uploads afterwards. Between the two, somebody else can be faster.
4. **The upload names its base**: the id of the file and the version it was made from, or `new`. The server compares.

## Decision

Option 4. This is optimistic concurrency control: nobody waits, and a collision is noticed at the end. HTTP has the same idea in `If-Match`.

![The comparison](../images/base-check.svg)

The comparison and the write are one transaction under the owner's lock from [decision 15](0015-one-number-for-every-change.md), so nothing fits between them. A large upload stores its base at the start and is compared when it completes, because the file may change while the parts travel.

The base contains the **id**, not only the number. A file may be deleted and another one with the same name also starts at version 1. With the id, an edit also follows a file that was renamed in the meantime.

Deleting accepts a version as well, for the same reason. This closes a gap of milestone 05: a deletion could pass an edit that arrived in the moment between the device's question and its request.

## Consequences

- The base is optional. An older client sends none and gets the old behaviour: the next version of the name, without a warning.
- The web page says which version its list shows. If the name exists on a page of the list that was never opened, the page has not seen it, and the upload is kept beside the original. That is a question too many, not a loss.
- If both edits contain the same bytes there is nothing to ask, so there is no conflict.
- A name is not covered. Two devices that rename one file to different names end with the later name, and no content is touched.
