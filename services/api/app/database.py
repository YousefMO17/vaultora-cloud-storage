"""The PostgreSQL connection pool, shared by every store."""

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg_pool import ConnectionPool, PoolTimeout

from .errors import DependencyUnavailable


class Database:
    def __init__(self, database_url: str) -> None:
        self._pool = ConnectionPool(
            database_url,
            min_size=1,
            max_size=5,
            timeout=3,
            # Give up on a dead server quickly. The next request starts a fresh
            # attempt, instead of waiting for an exponentially growing backoff.
            reconnect_timeout=5,
            kwargs={"connect_timeout": 3},
            check=ConnectionPool.check_connection,
            open=False,
        )

    def open(self) -> None:
        self._pool.open()

    def close(self) -> None:
        self._pool.close()

    @contextmanager
    def transaction(self) -> Iterator[psycopg.Connection]:
        """Commit when the block ends normally. Roll back when it raises."""
        try:
            with self._pool.connection() as conn:
                yield conn
        except (psycopg.OperationalError, PoolTimeout) as exc:
            raise DependencyUnavailable("The metadata database is unavailable.") from exc
