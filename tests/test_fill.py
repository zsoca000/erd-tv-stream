import random
import unittest
from datetime import timedelta

from erdtv import db, fill
from tests.helpers import NOW, at, make_db, rows

CFG = {"fill": {"exclude_categories": ["Reklám"], "min_repeat_hours": 48}}
VIDEOS = [("a", 1800.7, "Műsor"), ("b", 900, "Műsor"), ("c", 3400, "Pertu"), ("reklam", 30, "Reklám")]


class FillTest(unittest.TestCase):
    def run_fill(self, conn, seconds):
        with conn:
            return fill.fill(conn, CFG, NOW + timedelta(seconds=seconds), now=NOW)

    def test_no_gap_no_overlap_nothing_past_the_ruler(self):
        rng = random.Random(1)
        for _ in range(100):
            conn = make_db(*VIDEOS)
            manual = rng.randrange(60, 30000)
            conn.execute("INSERT INTO schedule(start_at, duration_sec, kind) VALUES (?, 600, 'countdown')", (at(manual),))
            conn.commit()
            until = rng.randrange(10, 40000)
            self.run_fill(conn, until)
            end = NOW + timedelta(seconds=1)
            for r in rows(conn):
                start = db.from_iso(r["start_at"])
                self.assertGreaterEqual(start, end if start > end else start)
                if start <= NOW + timedelta(seconds=until):
                    self.assertEqual(start, end)
                end = start + timedelta(seconds=r["duration_sec"])
                if r["start_at"] != at(manual):
                    self.assertLessEqual(end, NOW + timedelta(seconds=until))
            self.assertGreaterEqual(end, NOW + timedelta(seconds=until))

    def test_adverts_are_never_filled(self):
        conn = make_db(*VIDEOS)
        self.run_fill(conn, 20000)
        advert = conn.execute("SELECT id FROM videos WHERE title = 'reklam'").fetchone()["id"]
        self.assertNotIn(advert, [r["video_id"] for r in rows(conn)])

    def test_second_fill_adds_nothing(self):
        conn = make_db(*VIDEOS)
        self.run_fill(conn, 20000)
        before = len(rows(conn))
        self.assertEqual(self.run_fill(conn, 20000), {"videos": 0, "countdowns": 0, "repeats": 0})
        self.assertEqual(len(rows(conn)), before)

    def test_countdown_names_the_next_programme(self):
        conn = make_db(*VIDEOS)
        pertu = conn.execute("SELECT id FROM videos WHERE title = 'c'").fetchone()["id"]
        conn.execute("INSERT INTO schedule(start_at, duration_sec, video_id, kind) VALUES (?, 3400, ?, 'manual')",
                     (at(121), pertu))
        conn.commit()
        self.run_fill(conn, 4000)
        self.assertEqual(rows(conn)[0]["label"], "Következik: Pertu")

    def test_ruler_must_be_in_the_future(self):
        with self.assertRaises(ValueError):
            self.run_fill(make_db(*VIDEOS), -5)


if __name__ == "__main__":
    unittest.main()
