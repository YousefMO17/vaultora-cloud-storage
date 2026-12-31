# 3. No Nginx in front of the API yet

Date: 2026-12-31. Status: accepted.

## Context

Many deployments put Nginx in front of an application for TLS, static files, load balancing, buffering slow clients or rate limits.

## Decision

Publish uvicorn directly on `127.0.0.1`. The page and the API share one origin, there is one API process, and no traffic leaves the machine, so none of those jobs exists here. A proxy would add a second upload size limit, a second timeout and a second log to understand.

## Consequences

- There is no TLS. That is acceptable only because the service listens on loopback.
- Uvicorn serves three small static files itself.

Revisit when a second API process, TLS or access from another device is needed.
