# 4. Send parts through the API

Date: 2026-12-31. Status: accepted.

## Context

A large file must arrive in pieces, so that an interruption costs one piece and not the whole file. The object store already defines how pieces become one object: S3 multipart upload. The open question is who sends the pieces to it.

## Options

1. **Browser to API to object store.** The API sees every byte. It can check the hash and the state before accepting a part. It also carries all the traffic.
2. **Browser directly to the object store, with presigned URLs.** The API signs a short-lived address for each part and never touches the bytes. This is the usual choice at scale. It needs an object store that browsers can reach, CORS rules, a public host name that matches the signature, and a separate step to learn which parts arrived.
3. **One long request.** The simplest client. An interruption after 1.9 of 2 GiB loses everything.
4. **The tus protocol.** An open standard for resumable uploads with ready clients. It adds a server component and a second vocabulary next to S3 multipart.

## Decision

Option 1, with parts of 8 MiB. The object store stays on an internal network, and no part is accepted without a matching SHA-256.

Why 8 MiB: S3 allows no less than 5 MiB for any part but the last. With five parts in memory at once, 8 MiB costs the API 40 MiB. A 2 GiB file is 256 parts, far below the limit of 10,000.

## Consequences

- Upload capacity is the API's capacity. On one laptop that is enough.
- The API holds a part in memory, so the number of parallel parts is limited. A sender that stays silent for 60 seconds, or that averages less than 16 KiB per second, loses its place.

The best argument against this choice: the API pays for bytes twice, in and out. Revisit when one API process cannot carry the traffic, or when the object store becomes reachable by browsers. The routes for starting and completing would stay the same.
