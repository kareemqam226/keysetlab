"""Measure what arrives while someone pages through a list.

One table, 50,000 orders, page size 50, 40 pages. Between pages, rows are
inserted, deleted, or both, exactly as another user's tab would do it.

For each strategy the script reports:
  shown      distinct rows the user saw
  duplicates rows shown more than once
  misses     rows that were in the first 2,000 at the start and never appeared
  ms         wall time for the 40 pages
"""
from __future__ import annotations

import json
import random
import sqlite3
import time

from keysetlab import keyset_page, make_db, offset_page

ROWS = 50_000
PAGE = 50
PAGES = 40
SEED = 20261230
MODE_OFFSET = {"none": 0, "insert": 1, "delete": 2, "mixed": 3}


def build(rows: int = ROWS, seed: int = SEED):
    rng = random.Random(seed)
    data = []
    created = 1_700_000_000
    for i in range(1, rows + 1):
        created += rng.randint(0, 3)
        data.append((i, created, f"customer-{rng.randint(1, 4000):04d}"))
    return make_db(data)


def expected_ids(conn: sqlite3.Connection, n: int) -> set[int]:
    cur = conn.execute("SELECT id FROM orders ORDER BY created_at, id LIMIT ?", (n,))
    return {row[0] for row in cur.fetchall()}


def next_id(conn: sqlite3.Connection) -> int:
    cur = conn.execute("SELECT MAX(id) FROM orders")
    return int(cur.fetchone()[0]) + 1


def make_writer(conn: sqlite3.Connection, mode: str, per_page: int, seed: int):
    """Return a function that changes the table between pages."""
    rng = random.Random(seed)
    state = {"nid": next_id(conn), "deleted": set()}

    def change(page: int) -> None:
        if mode == "insert":
            for _ in range(per_page):
                # a new order lands somewhere inside the list, not at the end
                created = 1_700_000_000 + rng.randint(0, 150_000)
                conn.execute(
                    "INSERT INTO orders (id, created_at, customer) VALUES (?, ?, ?)",
                    (state["nid"], created, "new"),
                )
                state["nid"] += 1
        elif mode == "delete":
            rows = conn.execute(
                "SELECT id FROM orders ORDER BY created_at, id LIMIT ? OFFSET ?",
                (per_page, rng.randint(0, 200)),
            ).fetchall()
            conn.executemany("DELETE FROM orders WHERE id = ?", rows)
            state["deleted"].update(r[0] for r in rows)
        elif mode == "mixed":
            for _ in range(per_page // 2):
                created = 1_700_000_000 + rng.randint(0, 150_000)
                conn.execute(
                    "INSERT INTO orders (id, created_at, customer) VALUES (?, ?, ?)",
                    (state["nid"], created, "new"),
                )
                state["nid"] += 1
            rows = conn.execute(
                "SELECT id FROM orders ORDER BY created_at, id LIMIT ? OFFSET ?",
                (per_page // 2, rng.randint(0, 200)),
            ).fetchall()
            conn.executemany("DELETE FROM orders WHERE id = ?", rows)
            state["deleted"].update(r[0] for r in rows)
        conn.commit()

    change.deleted = state["deleted"]  # type: ignore[attr-defined]
    return change


def run(strategy: str, mode: str, per_page: int) -> dict:
    conn = build()
    expected = expected_ids(conn, PAGE * PAGES)
    change = make_writer(conn, mode, per_page, SEED + MODE_OFFSET[mode])

    seen = []
    started = time.perf_counter()
    if strategy == "offset":
        for page in range(PAGES):
            change(page)
            seen.extend(offset_page(conn, PAGE, page * PAGE))
    else:
        cursor = None
        for page in range(PAGES):
            change(page)
            batch = keyset_page(conn, PAGE, cursor)
            if not batch:
                break
            seen.extend(batch)
            cursor = batch[-1]
    elapsed_ms = (time.perf_counter() - started) * 1000

    ids = [row[0] for row in seen]
    gone = getattr(change, "deleted", set())
    # a row deleted while the user was paging was never available to show
    reachable = expected - gone
    return {
        "strategy": strategy,
        "changes": mode,
        "per_page": per_page,
        "rows_returned": len(ids),
        "shown": len(set(ids)),
        "duplicates": len(ids) - len(set(ids)),
        "misses": len(reachable - set(ids)),
        "expected": len(expected),
        "deleted_during": len(gone),
        "ms": round(elapsed_ms, 1),
    }


def main() -> None:
    out = []
    out.append(run("offset", "none", 0))
    out.append(run("keyset", "none", 0))
    for mode, per_page in (("insert", 5), ("delete", 5), ("mixed", 10)):
        out.append(run("offset", mode, per_page))
        out.append(run("keyset", mode, per_page))
    with open("results.json", "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2)
        fh.write("\n")
    for row in out:
        print(
            f"{row['strategy']:7} {row['changes']:6} per_page={row['per_page']:<3} "
            f"shown={row['shown']:<5} duplicates={row['duplicates']:<5} "
            f"misses={row['misses']:<5} ms={row['ms']}"
        )


if __name__ == "__main__":
    main()
