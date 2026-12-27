import unittest
from unittest import mock

from fastapi import HTTPException

from erdtv.web import app
from tests.helpers import at, make_db, rows


class ScheduleTest(unittest.TestCase):
    def setUp(self):
        self.conn = make_db(("a", 100.9, "Pertu"))
        self.video = self.conn.execute("SELECT id FROM videos").fetchone()["id"]

    def add(self, seconds, **kwargs):
        return app.create_schedule(app.ScheduleIn(start_at=at(seconds), **kwargs), self.conn)

    def test_video_takes_whole_seconds(self):
        self.assertEqual(self.add(0, video_id=self.video)["duration_sec"], 100)
        self.add(100, video_id=self.video)   # pontosan illeszkedik

    def test_missing_video_cannot_be_scheduled(self):
        self.conn.execute("UPDATE videos SET missing = 1")
        with self.assertRaises(HTTPException) as ctx:
            self.add(0, video_id=self.video)
        self.assertEqual(ctx.exception.status_code, 400)

    def test_overlap_is_refused(self):
        self.add(0, video_id=self.video)
        with self.assertRaises(HTTPException) as ctx:
            self.add(99, video_id=self.video)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_moving_a_block_is_all_or_nothing(self):
        first = self.add(0, video_id=self.video)["id"]
        self.add(150, video_id=self.video)
        with self.assertRaises(HTTPException):
            app.move_schedule(app.MoveIn(ids=[first], delta_sec=100), self.conn)
        self.assertEqual(rows(self.conn)[0]["start_at"], at(0))

    def test_bulk_delete(self):
        ids = [self.add(n * 100, video_id=self.video)["id"] for n in range(3)]
        self.assertEqual(app.delete_schedule(app.IdsIn(ids=ids[:2]), self.conn), {"deleted": 2})
        self.assertEqual([r["id"] for r in rows(self.conn)], ids[2:])


class VideoTest(unittest.TestCase):
    def test_burned_in_flag_can_be_toggled(self):
        conn = make_db(("a", 10, "Pertu"))
        self.assertFalse(app.list_videos(conn)[0]["burned_in"])   # új videóra kerül felirat
        app.patch_video(app.list_videos(conn)[0]["id"], app.VideoPatch(burned_in=True), conn)
        self.assertTrue(app.list_videos(conn)[0]["burned_in"])

    def test_bulk_flags_change_only_the_listed_videos(self):
        conn = make_db(("a", 10, "Pertu"), ("b", 10, "Pertu"))
        first = app.list_videos(conn)[0]["id"]
        result = app.set_video_flags(app.VideoFlags(ids=[first], burned_in=True), conn)
        self.assertEqual(result, {"updated": 1})
        self.assertEqual([(v["burned_in"], v["fill_allowed"]) for v in app.list_videos(conn)], [(1, 1), (0, 1)])


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.conn = make_db()
        for title, end in (("done", at(10)), ("running", None)):
            self.conn.execute("INSERT INTO history(title, started_at, ended_at) VALUES (?, ?, ?)", (title, at(0), end))
        self.conn.commit()
        self.ids = [r["id"] for r in rows(self.conn, "history")]

    def delete(self, allowed):
        with mock.patch.dict(app.CFG["web"], allow_history_delete=allowed):
            return app.delete_history(app.IdsIn(ids=self.ids), self.conn)

    def test_running_row_survives(self):
        self.assertEqual(self.delete(True), {"deleted": 1})
        self.assertEqual([r["title"] for r in rows(self.conn, "history")], ["running"])

    def test_can_be_switched_off(self):
        with self.assertRaises(HTTPException) as ctx:
            self.delete(False)
        self.assertEqual(ctx.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
