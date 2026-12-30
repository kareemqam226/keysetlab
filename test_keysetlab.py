"""Tests for keysetlab: the paging arithmetic, not the measurement."""
import unittest

from keysetlab import (
    duplicates_and_misses,
    keyset_page,
    make_db,
    offset_page,
    walk_keyset,
    walk_offset,
)

ROWS = [(i, 1000 + i // 3, f"c{i:03d}") for i in range(1, 21)]


class PagingTest(unittest.TestCase):
    def setUp(self):
        self.conn = make_db(ROWS)
        self.all_ids = [r[0] for r in ROWS]

    def test_offset_pages_tile_the_table(self):
        first = offset_page(self.conn, 5, 0)
        second = offset_page(self.conn, 5, 5)
        self.assertEqual(len(first), 5)
        self.assertEqual(len(second), 5)
        self.assertEqual(set(r[0] for r in first) & set(r[0] for r in second), set())

    def test_offset_past_the_end_is_empty(self):
        self.assertEqual(offset_page(self.conn, 5, 500), [])

    def test_keyset_matches_offset_on_static_data(self):
        offset_rows = walk_offset(self.conn, 4, 5)
        keyset_rows = walk_keyset(self.conn, 4, 5)
        self.assertEqual([r[0] for r in offset_rows], [r[0] for r in keyset_rows])

    def test_keyset_orders_ties_by_id(self):
        # created_at repeats every 3 rows, so ordering must fall through to id.
        first = keyset_page(self.conn, 3, None)
        self.assertEqual([r[0] for r in first], [1, 2, 3])
        second = keyset_page(self.conn, 3, first[-1])
        self.assertEqual([r[0] for r in second], [4, 5, 6])

    def test_keyset_ignores_rows_inserted_before_the_cursor(self):
        first = keyset_page(self.conn, 5, None)
        self.conn.execute("INSERT INTO orders VALUES (100, 500, 'early')")
        self.conn.commit()
        second = keyset_page(self.conn, 5, first[-1])
        self.assertNotIn(100, [r[0] for r in second])
        self.assertEqual([r[0] for r in second], [6, 7, 8, 9, 10])

    def test_offset_repeats_a_row_when_one_is_inserted_before_the_window(self):
        seen = walk_offset(self.conn, 5, 3, before_page=self._insert_early_once)
        ids = [r[0] for r in seen]
        self.assertEqual(len(ids), 15)
        self.assertEqual(len(set(ids)), 14)  # one row shown twice, one slot lost
        self.assertNotIn(900, ids)           # and the new row is never shown

    def test_keyset_repeats_nothing_when_a_row_is_inserted_early(self):
        seen = walk_keyset(self.conn, 5, 4, before_page=self._insert_early_once)
        duplicates, _ = duplicates_and_misses(seen, set(self.all_ids))
        self.assertEqual(duplicates, 0)

    def test_offset_skips_a_row_when_one_is_deleted_before_the_window(self):
        seen = walk_offset(self.conn, 5, 3, before_page=self._delete_early_once)
        ids = [r[0] for r in seen]
        self.assertEqual(len(ids), len(set(ids)))  # nothing repeated
        self.assertNotIn(6, ids)                   # but row 6 is shifted past

    def test_keyset_skips_nothing_when_a_row_is_deleted_early(self):
        seen = walk_keyset(self.conn, 5, 4, before_page=self._delete_early_once)
        _, misses = duplicates_and_misses(seen, set(self.all_ids))
        self.assertEqual(misses, 0)

    def test_duplicate_counter_counts_the_same_row_twice(self):
        row = offset_page(self.conn, 1, 0)[0]
        duplicates, misses = duplicates_and_misses([row, row], {row[0], row[0] + 1})
        self.assertEqual(duplicates, 1)
        self.assertEqual(misses, 1)

    def _insert_early_once(self, page):
        if page == 1:
            self.conn.execute("INSERT INTO orders VALUES (900, 400, 'early')")
            self.conn.commit()

    def _delete_early_once(self, page):
        if page == 1:
            self.conn.execute("DELETE FROM orders WHERE id = 1")
            self.conn.commit()


if __name__ == "__main__":
    unittest.main(verbosity=2)
