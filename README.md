# keysetlab

What `LIMIT`/`OFFSET` paging does to a list while rows are being written.

Every admin table, every "load more" button, every export that walks pages has
this decision in it: does the next page come from a row number, or from the
last row you already showed? The two behave identically on a frozen table and
differently on a live one, and the difference is silent.

Standard library only: `sqlite3` and `unittest`. No network, no keys, no data
files.

## What it measures

50,000 orders in one SQLite table, page size 50, 40 pages (2,000 rows). Between
each page, rows are inserted, deleted, or both, exactly as another user's
browser tab would do it. The question is how many rows the user saw twice and
how many were never shown at all.

| strategy | change between pages | rows shown | shown twice | reachable rows never shown | ms |
|---|---|---|---|---|---|
| OFFSET   | none            | 2,000 | 0 | 0   | 1.9 |
| keyset   | none            | 2,000 | 0 | 0   | 3.2 |
| OFFSET   | 5 inserted      | 1,997 | 3 | 5   | 2.7 |
| keyset   | 5 inserted      | 2,000 | 0 | 2   | 3.9 |
| OFFSET   | 5 deleted       | 2,000 | 0 | 165 | 2.4 |
| keyset   | 5 deleted       | 2,000 | 0 | 0   | 3.5 |
| OFFSET   | 5 in, 5 deleted | 2,000 | 0 | 163 | 3.1 |
| keyset   | 5 in, 5 deleted | 2,000 | 0 | 0   | 4.1 |

Two findings worth keeping:

1. **Deletes are the expensive case, not inserts.** With five rows deleted
   between pages, OFFSET never repeats a row and never errors. It just skips
   165 of the 2,000 rows the user was paging through, 8.3% of the list, with
   nothing on screen to say so. Insertions shift the window and produce
   duplicates, which at least look wrong; deletions shift it and produce a list
   that reads as complete.
2. **Keyset paging costs about a millisecond more over 40 pages** and returns no
   duplicates and no skipped rows. That is the whole price of asking for "the
   next N rows after this one" instead of "rows 2,001 to 2,050".

The two rows keyset misses in the insert case are not paging errors: five new
rows landing ahead of the cursor on every page push two original rows past the
end of the 40th page. They were never skipped, the window just ended.

## Run it

```
python3 -m unittest test_keysetlab -v     # 10 tests
python3 measure_pages.py                  # writes results.json
```

The counts reproduce on every run. The wall times are one machine and move by a
few tenths of a millisecond, so they are here for scale, not as a benchmark.

## The two queries

```sql
-- page number: the window is a position, so a write before it moves every row
SELECT id, created_at, customer FROM orders
ORDER BY created_at, id LIMIT 50 OFFSET 2000;

-- keyset: the window is a row, so a write before it cannot move it
SELECT id, created_at, customer FROM orders
WHERE created_at > ? OR (created_at = ? AND id > ?)
ORDER BY created_at, id LIMIT 50;
```

The tiebreaker is not optional. Ordering on `created_at` alone makes the order
of equal timestamps undefined, and both strategies then skip and repeat rows
even on a frozen table. The pair `(created_at, id)` is unique, which is what
makes "after this row" mean exactly one place in the list.

## Limits, stated plainly

- SQLite in memory, one writer, no concurrent transactions competing for locks.
  A real server adds isolation behaviour this does not model.
- The change rates are synthetic: five writes between pages, spread inside the
  first 200 rows. A busier table shifts more rows per page.
- The index `(created_at, id)` is present for both strategies, so this measures
  the paging logic, not index tuning.
- Deletes are counted as unavailable, not as misses: a row deleted mid-walk was
  never there to show. 200 rows were deleted in the delete and mixed runs.

## Files

- `keysetlab.py` - the two paging functions and the walk helpers
- `test_keysetlab.py` - 10 tests: page tiling, tie ordering, insert and delete
  behaviour for both strategies
- `measure_pages.py` - the measurement above, writes `results.json`
- `results.json` - every number in the table, as written by the script
