import unittest
from datetime import datetime
from pathlib import Path

from erdtv.playout.engine import Engine, Slot
from erdtv.playout.overlay import for_item
from erdtv.playout.sources import Source


def item(**changes):
    return {"id": 1, "start_at": "x", "duration_sec": 60, "video_id": 5, "label": "", **changes}


class KeyTest(unittest.TestCase):
    def test_new_length_of_the_same_file_does_not_reopen_it(self):
        self.assertTrue(Engine.same_file(Engine.item_key(item()), Engine.item_key(item(duration_sec=90))))

    def test_other_video_or_countdown_reopens(self):
        self.assertFalse(Engine.same_file(Engine.item_key(item()), Engine.item_key(item(video_id=6))))
        cd = item(video_id=None)
        self.assertFalse(Engine.same_file(Engine.item_key(cd), Engine.item_key(item(video_id=None, label="x"))))


class LateSource(Source):
    """Az első `late` hívásra nem ad kockát, utána sorszámozott kockákat."""

    def __init__(self, late: int):
        self.late, self.pos = late, 0

    def next_frame(self):
        if self.late:
            self.late -= 1
            return None
        self.pos += 1
        return self.pos, b""

    def skip(self):
        self.pos += 1
        return True


class CatchUpTest(unittest.TestCase):
    def test_late_source_skips_the_missed_frames(self):
        engine = Engine.__new__(Engine)
        engine.stats, engine.last_video = {"stall_frames": 0}, b""
        engine.slot = Slot(("item",), LateSource(3), "", None, 0)
        engine.standby = None
        for _ in range(3):
            engine.next_frame()
        self.assertEqual(engine.next_frame()[0], 4)   # a 4. ütemben a 4. kocka
        self.assertEqual(engine.next_frame()[0], 5)

    def test_slow_start_is_not_treated_as_a_broken_file(self):
        engine = Engine.__new__(Engine)
        engine.stats, engine.last_video = {"stall_frames": 0}, b""
        engine.slot = Slot(("item",), LateSource(20 * 25), "", None, 0)
        for _ in range(20 * 25 + 1):
            engine.next_frame()
        self.assertFalse(engine.slot.failed)


class OverlayTest(unittest.TestCase):
    slots = [{"weekday": 1, "start": "20:00", "duration_min": 60}]

    def cfg(self):
        png = Path(__file__).resolve().parent.parent / "assets" / "ismetles.png"
        return {"paths": {"logo": png, "repeat_logo": png}, "fixed_slot": self.slots,
                "overlay": {"logo_corner": "bottom-left", "repeat_corner": "top-left",
                            "exclude_categories": ["Reklám"]}}

    def at(self, hour, minute=0):
        return datetime(2030, 1, 7, hour, minute).timestamp()   # hétfő, helyi idő

    def test_repeat_badge_only_outside_fixed_slots(self):
        self.assertEqual(len(for_item(self.cfg(), "Műsor", self.at(12))), 2)
        self.assertEqual(len(for_item(self.cfg(), "Műsor", self.at(20, 30))), 1)
        self.assertEqual(len(for_item(self.cfg(), "Műsor", self.at(19, 55))), 1)
        self.assertEqual(len(for_item(self.cfg(), "Műsor", self.at(21))), 2)

    def test_adverts_get_nothing(self):
        self.assertEqual(for_item(self.cfg(), "Reklám", self.at(12)), [])


if __name__ == "__main__":
    unittest.main()
