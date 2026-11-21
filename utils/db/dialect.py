"""SQL dialect differences between the MySQL and SQLite backends.

Everything that is genuinely business logic (which rows to touch, when a
Compare-And-Swap update should apply, how to combine search memberships into
a store-global status) lives once in
:class:`utils.db.relational_backend.RelationalPersistenceBackend`. The three
things that cannot be written identically for both engines — the
parameter-placeholder syntax, the "insert or update on conflict" clause, and
the two-argument "largest of" function name — are isolated here.
"""

from __future__ import annotations

from typing import Protocol, Sequence


class SqlDialect(Protocol):
    """The minimal set of SQL differences a relational backend needs to supply."""

    placeholder: str

    def placeholders(self, count: int) -> str:
        """Return ``count`` comma-separated placeholders, e.g. for an ``IN (...)`` list."""
        ...

    def upsert_tail(self, conflict_columns: Sequence[str], set_columns: Sequence[str]) -> str:
        """Return the "insert or update on conflict" clause for an ``INSERT`` statement.

        ``conflict_columns`` must name a single unique constraint or primary
        key that the insert can violate; this only works for tables with
        exactly one such constraint (see ``searches``, which has two, and so
        keeps its own backend-specific upsert logic instead of using this).
        """
        ...

    def greatest(self, column: str, value_sql: str) -> str:
        """Return a SQL expression for the larger of ``column`` and ``value_sql``."""
        ...


class _PlaceholderMixin:
    """Shared ``placeholders()`` default: repeat ``self.placeholder``, comma-joined.

    Not dialect-specific, unlike ``upsert_tail``/``greatest`` below, so both
    concrete dialects get it from here instead of duplicating it.
    """

    placeholder: str

    def placeholders(self, count: int) -> str:
        return ", ".join([self.placeholder] * count)


class MySQLDialect(_PlaceholderMixin):
    """Dialect for MySQL / MariaDB via PyMySQL."""

    placeholder = "%s"

    def upsert_tail(self, conflict_columns: Sequence[str], set_columns: Sequence[str]) -> str:
        assignments = ", ".join(f"{column} = VALUES({column})" for column in set_columns)
        return f"ON DUPLICATE KEY UPDATE {assignments}"

    def greatest(self, column: str, value_sql: str) -> str:
        return f"GREATEST({column}, {value_sql})"


class SQLiteDialect(_PlaceholderMixin):
    """Dialect for SQLite."""

    placeholder = "?"

    def upsert_tail(self, conflict_columns: Sequence[str], set_columns: Sequence[str]) -> str:
        target = ", ".join(conflict_columns)
        assignments = ", ".join(f"{column} = excluded.{column}" for column in set_columns)
        return f"ON CONFLICT({target}) DO UPDATE SET {assignments}"

    def greatest(self, column: str, value_sql: str) -> str:
        return f"MAX({column}, {value_sql})"
