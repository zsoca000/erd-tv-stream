import unittest

from erdtv.playout.engine import Engine


def item(**changes):
    return {"id": 1, "start_at": "x", "duration_sec": 60, "video_id": 5, "label": "", **changes}


class KeyTest(unittest.TestCase):
    def test_new_length_of_the_same_file_does_not_reopen_it(self):
        self.assertTrue(Engine.same_file(Engine.item_key(item()), Engine.item_key(item(duration_sec=90))))

    def test_other_video_or_countdown_reopens(self):
        self.assertFalse(Engine.same_file(Engine.item_key(item()), Engine.item_key(item(video_id=6))))
        cd = item(video_id=None)
        self.assertFalse(Engine.same_file(Engine.item_key(cd), Engine.item_key(item(video_id=None, label="x"))))


if __name__ == "__main__":
    unittest.main()
