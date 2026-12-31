"""Move the bytes of a whole vault: python -m app.transfer export|import

Only for scripts/backup.py. It speaks S3 and not the disk format of one product, so a
backup can be read by another version of the store, or by another store.
"""

import sys
import tarfile

from .config import load_settings
from .database import Database
from .objects import CHUNK_BYTES, ObjectStore
from .services import build_services


def export_objects(objects: ObjectStore, target) -> int:
    """Write every object into a tar stream, without holding one in memory."""
    count = 0
    with tarfile.open(fileobj=target, mode="w|") as archive:
        for key, size, changed_at in objects.stored():
            entry = tarfile.TarInfo(key)
            entry.size, entry.mtime = size, int(changed_at.timestamp())
            archive.addfile(entry, Chunks(objects.open(key)))
            count += 1
    return count


def import_objects(objects: ObjectStore, source) -> int:
    objects.ensure_bucket()
    count = 0
    with tarfile.open(fileobj=source, mode="r|") as archive:
        for entry in archive:
            body = archive.extractfile(entry)
            objects.put_stream(entry.name, Chunks(iter(lambda b=body: b.read(CHUNK_BYTES), b"")))
            count += 1
    return count


def close_unfinished_uploads(database: Database) -> int:
    """The backup holds no parts, so these uploads cannot continue. The worker clears them."""
    with database.transaction() as conn:
        return conn.execute(
            """
            UPDATE uploads SET status = 'expired', updated_at = now()
            WHERE status IN ('open', 'completing')
            """
        ).rowcount


def start_new_epoch(database: Database) -> None:
    """Clients have seen changes that this copy does not know. Make them read everything again."""
    with database.transaction() as conn:
        conn.execute("UPDATE change_heads SET epoch = gen_random_uuid()")


class Chunks:
    """Chunks with a read(size) and nothing else, so nobody tries to rewind the stream."""

    def __init__(self, chunks) -> None:
        self._chunks = chunks
        self._waiting = b""

    def read(self, size: int = -1) -> bytes:
        """At most `size` bytes. Without a size: everything that is left."""
        while size < 0 or len(self._waiting) < size:
            chunk = next(self._chunks, None)
            if chunk is None:
                break
            self._waiting += chunk
        end = size if size >= 0 else len(self._waiting)
        piece, self._waiting = self._waiting[:end], self._waiting[end:]
        return piece


def main() -> int:
    if sys.argv[1:] not in (["export"], ["import"]):
        print(__doc__, file=sys.stderr)
        return 2
    services = build_services(load_settings())
    # stdout carries the archive, so the numbers go to stderr.
    if sys.argv[1] == "export":
        saved = export_objects(services.objects, sys.stdout.buffer)
        print(f"objects saved       {saved}", file=sys.stderr)
        return 0
    services.database.open()
    try:
        restored = import_objects(services.objects, sys.stdin.buffer)
        closed = close_unfinished_uploads(services.database)
        start_new_epoch(services.database)
    finally:
        services.database.close()
    print(f"objects restored    {restored}", file=sys.stderr)
    print(f"uploads closed      {closed}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
