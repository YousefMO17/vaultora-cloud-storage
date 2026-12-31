# 9. Separate the data by owner before there is a sign-in

Date: 2026-12-31. Status: accepted.

## Context

Accounts and sharing come in milestone 08. If the tables knew no owner until then, every query and every old row would have to change at that moment, and one forgotten query would show somebody else's file.

## Decision

Every folder, file and upload has an `owner_id` today. A cookie names one of two fixed test owners, `local` and `guest`. Every query asks for the owner as well as the id.

**This is separation, not protection.** Anyone who can reach the page can write any name into the cookie. The page still listens on `127.0.0.1` only.

## Consequences

- An id of somebody else gets the same `404` as an id that never existed, so an answer does not reveal that the item exists.
- The foreign key of a folder covers the pair `(folder_id, owner_id)`. Even a mistake in our code cannot put a file into a stranger's folder.
- The API's database role may rename and move a file. It has no right to change its owner, size, hash or key.
- Milestone 08 replaces one function, the one that reads the cookie.

## Not chosen

- **Row-level security in PostgreSQL.** It would catch a forgotten condition too. It needs the owner set on each pooled connection, and a mistake there leaks across requests. It is worth a second look together with real accounts.
