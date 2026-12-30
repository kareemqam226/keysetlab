"""keysetlab: what LIMIT/OFFSET paging does when rows arrive while you page.

Standard library only. Two paging strategies over one SQLite table:

  offset_page  - ORDER BY created_at, id LIMIT ? OFFSET ?
  keyset_page  - ORDER BY created_at, id WHERE (created_at, id) > (?, ?) LIMIT ?

The second one has no notion of a page number. It asks for "the next N rows
after this one", which is a property of the row, not of its position.
"""
from __future__ import annotations

import sqlite3
from typing import Iterable, List, Tuple

SCHEMA = """
CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    created_at INTEGER NOT NULL,
    customer TEXT NOT NULL
);
CREATE INDEX idx_orders_created ON orders (created_at, id);
"""

Row = Tuple[int, int, str]


def make_db(rows: Iterable[Row]) -> sqlite3.Connection:
    """Build an in-memory database from (id, created_at, customer) rows."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA)
    conn.executemany("INSERT INTO orders (id, created_at, customer) VALUES (?, ?, ?)", rows)
    conn.commit()
    return conn


def offset_page(conn: sqlite3.Connection, limit: int, offset: int) -> List[Row]:
    """The page a UI gets when it sends a page number."""
    cur = conn.execute(
        "SELECT id, created_at, customer FROM orders ORDER BY created_at, id LIMIT ? OFFSET ?",
        (limit, offset),
    )
    return cur.fetchall()


def keyset_page(conn: sqlite3.Connection, limit: int, after: Row | None) -> List[Row]:
    """The page a UI gets when it sends the last row it already showed."""
    if after is None:
        cur = conn.execute(
            "SELECT id, created_at, customer FROM orders ORDER BY created_at, id LIMIT ?",
            (limit,),
        )
    else:
        cur = conn.execute(
            """SELECT id, created_at, customer FROM orders
               WHERE created_at > ? OR (created_at = ? AND id > ?)
               ORDER BY created_at, id LIMIT ?""",
            (after[1], after[1], after[0], limit),
        )
    return cur.fetchall()


def walk_offset(conn: sqlite3.Connection, limit: int, pages: int, before_page=None) -> List[Row]:
    """Walk `pages` pages with OFFSET, calling before_page(n) before page n.

    before_page is where a test or a measurement slips a write in, exactly as
    another user's browser tab would.
    """
    seen: List[Row] = []
    for page in range(pages):
        if before_page is not None:
            before_page(page)
        seen.extend(offset_page(conn, limit, page * limit))
    return seen


def walk_keyset(conn: sqlite3.Connection, limit: int, pages: int, before_page=None) -> List[Row]:
    seen: List[Row] = []
    cursor: Row | None = None
    for page in range(pages):
        if before_page is not None:
            before_page(page)
        batch = keyset_page(conn, limit, cursor)
        if not batch:
            break
        seen.extend(batch)
        cursor = batch[-1]
    return seen


def duplicates_and_misses(seen: List[Row], expected_ids: set[int]) -> Tuple[int, int]:
    """How many rows came back twice, and how many were never shown at all."""
    ids = [row[0] for row in seen]
    duplicates = len(ids) - len(set(ids))
    misses = len(expected_ids - set(ids))
    return duplicates, misses
