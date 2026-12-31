"""Compare the two stores: python -m app.check [--older-than SECONDS] [--read] [--remove-orphans]"""

import argparse
import hashlib
import logging
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from .config import load_settings
from .errors import ObjectMissing, VaultoraError
from .metadata import MetadataStore
from .objects import ObjectStore
from .observability import configure_logging
from .services import build_services

log = logging.getLogger("vaultora")

MOST_LISTED = 20  # Lines per problem. The counts above them are always complete.


@dataclass
class Report:
    files: int = 0
    objects: int = 0
    missing: list[str] = field(default_factory=list)
    wrong_size: list[str] = field(default_factory=list)
    damaged: list[str] = field(default_factory=list)
    orphans: list[str] = field(default_factory=list)
    recent: int = 0

    @property
    def healthy(self) -> bool:
        return not (self.missing or self.wrong_size or self.damaged or self.orphans)


def compare(
    before: dict[str, int | None],
    stored: Iterable[tuple[str, int, datetime]],
    after: dict[str, int | None],
    orphans_before: datetime,
) -> Report:
    """Compare a listing of the store with the rows read before it and after it.

    Bytes are written before their row. So a file known *before* the listing must
    appear in it, and an object whose row is still absent *after* it has none.
    Both stores keep working during the check, and neither rule needs them to stop.
    """
    report = Report(files=sum(size is not None for size in after.values()))
    seen = set()
    for key, size, changed_at in stored:
        report.objects += 1
        seen.add(key)
        if key not in after:
            if changed_at < orphans_before:
                report.orphans.append(key)
            else:
                report.recent += 1  # Its row may be on the way.
        elif after[key] not in (None, size):
            report.wrong_size.append(key)
    # An unfinished upload (size None) has no object yet, and that is normal.
    report.missing = [
        key for key, size in before.items() if size is not None and key not in seen and key in after
    ]
    return report


def check(metadata: MetadataStore, objects: ObjectStore, older_than: int) -> Report:
    limit = datetime.now(UTC) - timedelta(seconds=older_than)
    before = metadata.references()
    stored = list(objects.stored())
    return compare(before, stored, metadata.references(), limit)


def find_damaged(metadata: MetadataStore, objects: ObjectStore) -> list[str]:
    """Read every byte and compare it with its hash. Slow on purpose: size alone proves little."""
    damaged = []
    for key, expected in metadata.hashes().items():
        digest = hashlib.sha256()
        try:
            for chunk in objects.open(key):
                digest.update(chunk)
        except ObjectMissing:
            continue  # Reported as missing, or retention removed it a moment ago.
        if digest.hexdigest() != expected:
            damaged.append(key)
    return damaged


def remove_orphans(metadata: MetadataStore, objects: ObjectStore, keys: list[str]) -> int:
    """Ask the database once more about each key, directly before deleting it."""
    removed = 0
    for key in keys:
        if not metadata.is_referenced(key):
            objects.delete(key)
            log.info("orphan_removed", extra={"result": key})
            removed += 1
    return removed


def main() -> int:
    """Exit code 0: consistent. 1: problems found. 2: the check itself could not run."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--older-than", type=int, default=3600, metavar="SECONDS")
    parser.add_argument("--read", action="store_true", help="also compare every SHA-256")
    parser.add_argument("--remove-orphans", action="store_true")
    options = parser.parse_args()
    configure_logging()
    services = build_services(load_settings())
    services.database.open()
    try:
        report = check(services.metadata, services.objects, options.older_than)
        if options.read:
            report.damaged = find_damaged(services.metadata, services.objects)
        print(f"contents in the database {report.files}")
        print(f"objects in the store    {report.objects}")
        print(f"missing objects         {len(report.missing)}")
        print(f"wrong size              {len(report.wrong_size)}")
        if options.read:
            print(f"damaged bytes           {len(report.damaged)}")
        print(f"orphaned objects        {len(report.orphans)}")
        print(f"too recent to judge     {report.recent}")
        for problem in ("missing", "wrong_size", "damaged", "orphans"):
            keys = getattr(report, problem)
            for key in keys[:MOST_LISTED]:
                print(f"  {problem}: {key}")
            if len(keys) > MOST_LISTED:
                print(f"  {problem}: … and {len(keys) - MOST_LISTED} more")
        if options.remove_orphans:
            removed = remove_orphans(services.metadata, services.objects, report.orphans)
            print(f"orphans removed         {removed}")
            report.orphans = []
        return 0 if report.healthy else 1
    except VaultoraError as exc:
        print(f"The check could not finish: {exc.message}")
        return 2
    finally:
        services.database.close()


if __name__ == "__main__":
    sys.exit(main())
