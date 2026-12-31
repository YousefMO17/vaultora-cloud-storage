# 1. Use RustFS as the object store

Date: 2026-12-31. Status: accepted.

## Context

Files need an S3-compatible store that runs on one laptop, can be installed reproducibly and is still maintained. MinIO was the first candidate. Its repository is [archived](https://github.com/minio/minio), its last release is from October 2025, and its images are no longer on Docker Hub.

## Options

The first version of this project used SeaweedFS 4.59. The full test suite failed after the object store restarted: the store reported healthy while files were still unreadable. Its single master waits for a leader election after a restart.

Seconds until each operation first succeeded, one run per option on the same laptop, all measured at the same time:

| Setup | First write, empty store | First read after restart | First write after restart | Memory |
|---|---|---|---|---|
| SeaweedFS 4.59 `mini` | 5.8 | 4.2 | 15.4 | 152 MiB |
| RustFS 1.1.0 | 0.6 | 0.1 | 0.2 | 47 MiB |

One run is enough to separate 15 seconds from 0.2. It is not a benchmark of either product.

Plain files on a Docker volume would be simpler still. They were rejected because later milestones need multipart uploads and versioning, which an S3 API already defines.

## Decision

RustFS 1.1.0, Apache-2.0, pinned by digest. Multipart upload and object versioning were checked against this version before choosing it.

## Consequences

- RustFS is young: 1.0 was released in 2026. On this date its published security advisories were all fixed in 1.1.0 or earlier, and new ones are likely. It is reachable only from the API's internal network.
- It runs with one drive and therefore no parity. It logs this itself at startup.
- The API uses only standard S3 calls through boto3, so changing the store means changing the Compose service and its credentials, then copying the data.

Revisit if an unpatched advisory affects this setup, if releases stop, or when milestone 09 needs a second storage target.
