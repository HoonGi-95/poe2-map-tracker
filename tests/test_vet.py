"""대조 결과 따지기(tracker/vet.py: 붉은 바탕, 빈칸 같은 맞음, 닮은 아이콘), 숫자를 픽셀 그대로 겹쳐 읽기, 숫자 모양을 알아서 새로 고치기.

그림은 모두 코드로 그린다. 게임 화면이나 사용자의 캡처에서 나온 것은 없다. 데이터 폴더는 임시 폴더다."""
import json
import os
import re
import unittest
from unittest import mock

import test_marks_learn as TL
import test_vision as TV
from made_glyphs import MADE
from test_edits import EditBase
from tracker import analysis, inventory, large, marks_files, marks_learn as ml, report, value_view, vet, vision
from tracker.marks import MarkReader
from tracker.png import encode_png

CELL, CRISP, CFG = TL.CELL, TL.CRISP, TL.CFG
RED, BLUE = (42, 2, 2), (2, 2, 29)
P = vet.params(CFG)


def learned(without=""):
    """0~9를 또렷한 칸에서 익힌 기준 모양. without의 숫자는 익히지 않은 것으로 한다."""
    pic = TL.paint(TL.FIRST)
    rows, lay = pic.rows_rgba(), ml.layouts(CFG, CELL)
    cuts, bad = ml.cut_all([(i, rows, *pic.origin(i % 5, i // 5), "count", c) for i, (c, _) in enumerate(TL.FIRST)], lay)
    assert not bad
    profile, _ = ml.build(CELL, cuts, lay, "t")
    for ch in without:
        del profile["count"]["glyphs"][ch]
        profile["count"]["exact"].pop(ch, None)
    return profile


class Exact(unittest.TestCase):
    """픽셀 그대로 겹쳐 읽기(marks._Line.placed_exact)."""

    def test_digit_touched_by_a_white_icon_is_read(self):
        pic = TL.Picture(2, 1).item(0, 0, "1").item(1, 0, "1")
        cx, cy = pic.origin(1, 0)
        for y in range(cy + 2, cy + 40):        # 숫자의 테두리 바로 밖까지 흰 아이콘. 테두리가 끊긴 곳에서는 획에 닿는다
            for x in range(cx + 1, cx + 45):
                if pic.px[y][x] == TL.NAVY:
                    pic.px[y][x] = TL.WHITE
        for x in range(cx + 1, cx + 5):
            pic.px[cy + 15][x] = TL.WHITE
        rows, reader = pic.rows_rgba(), MarkReader(learned(), CELL, CRISP)
        self.assertEqual([reader.count(rows, *pic.origin(c, 0)) for c in (0, 1)][0], 1)
        self.assertIn(reader.count(rows, cx, cy), (1, None))
        for x in range(cx + 1, cx + 5):         # 테두리가 온전하면 둘레가 온통 희어도 읽는다
            pic.px[cy + 15][x] = TL.BLACK if x == cx + 4 else TL.WHITE
        self.assertEqual(reader.count(pic.rows_rgba(), cx, cy), 1)

    def test_unlearned_digit_never_becomes_a_shorter_number(self):
        texts = [str(n) for n in range(1, 60)] + ["76", "117", "380", "1000", "808", "731"]
        busy = TL.IncompleteProfiles("test_missing_digits_are_never_misread").busy
        for seed, without in ((1, "7"), (2, "38"), (3, "0"), (4, "1"), (5, "469")):
            pic = busy(texts, seed)
            rows, reader = pic.rows_rgba(), MarkReader(learned(without), CELL, CRISP)
            right = 0
            for i, text in enumerate(texts):
                got = reader.count(rows, *pic.origin(i % 8, i // 8))
                with self.subTest(without=without, text=text):
                    self.assertIn(got, (None,) if set(text) & set(without) else (None, int(text)))
                right += got is not None
            self.assertGreater(right, 15)

    def test_not_used_where_the_screen_was_not_checked(self):
        pic = TL.Picture(1, 1).item(0, 0, "12")
        line = MarkReader(learned(), CELL).count_line
        self.assertIsNone(line.placed_exact(pic.rows_rgba(), *pic.origin(0, 0)))

    def test_grade_without_a_count_is_read_over_a_pale_picture(self):
        """미가공 젬에는 개수가 없다. 표시 자체가 또렷하면 밝은 그림 위에서도 읽고, 틀리게 읽지 않는다."""
        marks = ["", "I", "II", "III", "IV", "V", "VIII", "IX", "XIII", "XVI", "XVIII", "XX"]
        reader, right = MarkReader(learned(), CELL, CRISP), 0
        for seed in range(4):
            pic = TL.IncompleteProfiles("test_missing_digits_are_never_misread").busy([""] * len(marks), seed, marks=marks)
            rows = pic.rows_rgba()
            for i, mark in enumerate(marks):
                got = reader.mark(rows, *pic.origin(i % 8, i // 8))
                with self.subTest(seed=seed, mark=mark):
                    self.assertIn(got, (None, mark))
                right += bool(got)
        self.assertGreaterEqual(right, 30)


class Refresh(TL.TempData):
    """사용자가 아무것도 하지 않아도 숫자 모양을 새로 고친다(marks_learn.refresh)."""

    def setUp(self):
        super().setUp()
        self.images = os.path.join(self.tmp, "captures")
        os.makedirs(self.images)
        self.store = TL.make_db(os.path.join(self.tmp, "runs.sqlite"), [TL.paint(TL.FIRST), TL.paint(TL.SECOND)], self.images)
        self.addCleanup(self.store.db.close)

    def save(self, answers, **made):
        r = ml.make(self.store.db, self.images, CFG, CELL, answers, "2026-12-11 10:00:00", None, False)
        p = r["profile"]
        p["made"].update(made)
        ml.save(p, marks_files.data_file(CELL))
        return p

    def load(self):
        with open(marks_files.data_file(CELL), encoding="utf-8") as f:
            return json.load(f)

    def refresh(self, at="2026-12-12 10:00:00"):
        return ml.refresh(self.store.db, self.images, CFG, CELL, at)

    def edit(self, *cells):
        self.store.db.executemany("INSERT INTO rewards (capture_id, row, col, count, source) VALUES (?,?,?,?,?)", cells)
        self.store.db.commit()

    def old_file(self, answers):
        """앞 버전이 저장한 파일: 만든 방법도, 그대로 겹쳐 볼 모양도 없다."""
        p = self.save(answers)
        del p["made"]["method"], p["count"]["exact"]
        ml.save(p, marks_files.data_file(CELL))

    def test_old_file_is_made_again_once(self):
        self.old_file(TL.answers_for(1, TL.FIRST))
        self.assertTrue(self.refresh())
        new = self.load()
        self.assertEqual((new["made"]["at"], new["made"]["method"]), ("2026-12-12 10:00:00", ml.METHOD))
        self.assertEqual(sorted(new["count"]["exact"]), list("0123456789"))
        self.assertFalse(self.refresh("2026-12-13 10:00:00"))
        self.assertEqual(self.load(), new)

    def test_a_typo_in_the_saved_answers_does_not_stop_it(self, sure=False):
        answers = TL.answers_for(1, TL.FIRST) + TL.answers_for(2, TL.SECOND)
        self.old_file(answers)
        p = self.load()
        p["made"]["answers"][2]["count"] = "43"         # 34인 칸
        if sure:
            p["made"]["answers"][2]["sure"] = True
        ml.save(p, marks_files.data_file(CELL))
        self.assertTrue(self.refresh())
        new = self.load()
        self.assertEqual(sorted(new["count"]["glyphs"]), list("0123456789"))
        self.assertEqual(new["made"]["answers"], p["made"]["answers"])  # 화면에서 다시 볼 수 있게 남는다(확인했다는 표시도)
        pic, reader = TL.paint(TL.FIRST), MarkReader(new, CELL, CRISP)
        for i, (text, _) in enumerate(TL.FIRST):
            self.assertIn(reader.count(pic.rows_rgba(), *pic.origin(i % 5, i // 5)), (None, int(text)))

    def test_a_confirmed_typo_is_left_out_too(self):
        self.test_a_typo_in_the_saved_answers_does_not_stop_it(sure=True)

    def test_captures_gone_keeps_the_old_shapes(self):
        self.old_file(TL.answers_for(1, TL.FIRST))
        before = self.load()["count"]
        for name in os.listdir(self.images):
            os.remove(os.path.join(self.images, name))
        self.assertFalse(self.refresh())
        self.assertEqual((self.load()["count"], self.load()["made"]["at"]), (before, "2026-12-11 10:00:00"))
        self.assertFalse(self.refresh())

    def without_7(self):
        self.save([a for a in TL.answers_for(1, TL.FIRST) + TL.answers_for(2, TL.SECOND) if "7" not in a["count"]])
        self.assertNotIn("7", self.load()["count"]["glyphs"])

    def test_new_digit_is_learned_from_two_typed_cells(self):
        self.without_7()
        self.edit((1, 0, 4, 67, "edited"))
        self.assertFalse(self.refresh())                # 한 칸으로는 익히지 않는다
        self.edit((1, 1, 3, 7, "edited"))
        self.assertTrue(self.refresh())
        new = self.load()
        self.assertTrue("7" in new["count"]["glyphs"] and new["careful"])
        pic = TL.paint(TL.SECOND)
        self.assertEqual(MarkReader(new, CELL, CRISP).count(pic.rows_rgba(), *pic.origin(1, 1)), 77)
        self.assertFalse(self.refresh())

    def test_typed_mistakes_teach_nothing(self):
        for cells in ([(1, 0, 4, 67, "edited"), (1, 1, 4, 7, "edited")],        # 둘째는 3인 칸
                      [(1, 0, 4, 87, "edited"), (1, 1, 3, 7, "edited")],        # 6을 8로 적음
                      [(1, 0, 1, 27, "edited"), (2, 0, 2, 257, "edited")],      # 0을 두 번 7로 적음: 아는 0과 닮았다
                      [(1, 0, 4, 67, None), (1, 1, 3, 7, None)]):               # 사용자가 적은 것이 아님
            with self.subTest(cells=cells):
                self.without_7()
                self.store.db.execute("DELETE FROM rewards")
                self.edit(*cells)
                self.assertFalse(self.refresh())
                self.assertNotIn("7", self.load()["count"]["glyphs"])
                self.assertFalse(self.refresh())


def repaint(rows, at, color, size=CELL):
    """칸의 바탕(test_vision.BG)을 color로 바꾼다."""
    out = [bytearray(r) for r in rows]
    x0, y0 = at[1] * size, at[0] * size
    for y in range(y0 + 1, y0 + size):
        for x in range(x0 + 1, x0 + size):
            if tuple(out[y][4 * x:4 * x + 3]) == TV.BG:
                out[y][4 * x:4 * x + 3] = bytes(color)
    return [bytes(r) for r in out]


ICONS = {"speck": TV.icon(lambda x, y: (48, 44, 20) if (x - 32) ** 2 + (y - 32) ** 2 < 22 ** 2 else None),
         "odd": TV.icon(lambda x, y: (90, 200, 210) if abs(x - 32) + abs(y - 40) < 18 else None),
         # 왼쪽 위(개수 자리)에서 숫자 밖만 다른 두 아이콘
         "twin1": TV.icon(lambda x, y: (200, 60, 40) if 22 < x < 38 and 2 < y < 26 else (90, 120, 160) if 8 < x < 56 and 26 <= y < 60 else None),
         "twin2": TV.icon(lambda x, y: (40, 60, 220) if 22 < x < 38 and 2 < y < 26 else (90, 120, 160) if 8 < x < 56 and 26 <= y < 60 else None)}


class Judge(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(TV.ICONS, ICONS)
        patch.start()
        self.addCleanup(patch.stop)

    def read(self, cells, names, colors=None, category="Currency", count="", params=P):
        rows = TV.screen(cells)
        for at, color in (colors or {}).items():
            rows = repaint(rows, at, color)
        px = [bytearray(r) for r in rows]
        for (r, c) in cells if count else ():
            x = c * CELL + 4
            for ch in count:
                for dy, line in enumerate(MADE.glyphs[ch]):
                    for dx, v in enumerate(line):
                        if v != " ":
                            px[r * CELL + 4 + dy][4 * (x + dx):4 * (x + dx) + 3] = bytes(TL.WHITE if v == "#" else TL.BLACK)
                x += len(MADE.glyphs[ch][0]) - MADE.overlap
        items = {n: [{"id": n, "en": n, "ko": n, "category": category}] for n in names}
        got = inventory.read_inventory([bytes(r) for r in px], TV.GRID, TV.matcher(names=names), MarkReader(learned(), CELL, CRISP), items,
                                       CFG["item_marks"], vet_params=params)
        return {(c.row, c.col): c.excluded["kind"] if c.excluded else (c.item and c.item["id"], c.count) for c in got}

    def test_unknown_on_red_is_left_out_and_on_blue_is_asked(self):
        got = self.read({(0, 0): "odd", (0, 2): "odd", (1, 1): "green"}, ("red", "green"), {(0, 0): RED, (0, 2): BLUE})
        self.assertEqual(got, {(0, 0): "unusable", (0, 2): (None, 1), (1, 1): ("green", 1)})
        self.assertEqual(self.read({(0, 0): "odd"}, ("red",), {(0, 0): RED}, params=None), {(0, 0): (None, 1)})

    def test_shades_of_red(self):
        for color, red in (((42, 2, 2), 1), ((55, 6, 5), 1), ((33, 8, 8), 1), ((26, 7, 7), 0), ((40, 25, 20), 0), ((3, 3, 3), 0), ((2, 2, 29), 0)):
            with self.subTest(color=color):
                rows = repaint(TV.screen({(0, 0): "odd"}), (0, 0), color)
                self.assertEqual(vet.is_red(rows, 0, 0, CELL, P), bool(red))
        self.assertFalse(vet.is_red(repaint(TV.screen({(0, 0): "red"}), (0, 0), BLUE), 0, 0, CELL, P))      # 아이콘이 붉은 것은 아니다

    def test_price_item_seen_clearly_on_red_stays(self):
        self.assertEqual(self.read({(0, 0): "green"}, ("red", "green"), {(0, 0): RED}), {(0, 0): ("green", 1)})

    def test_red_cell_like_a_gem_or_with_a_stack_is_asked(self):
        for category in P["keep_categories"]:
            self.assertEqual(self.read({(0, 0): "odd"}, ("red",), {(0, 0): RED}, category), {(0, 0): (None, 1)})
        self.assertEqual(self.read({(0, 0): "odd"}, ("red",), {(0, 0): RED}, count="25"), {(0, 0): (None, 25)})

    def test_nearly_empty_cell_is_not_a_small_dark_icon(self):
        """작고 어두운 아이콘은 장비의 거의 빈 조각에도 낮은 점수로 맞는다. 그 아이콘이 정말 있으면 알아본다."""
        scrap = TV.icon(lambda x, y: (150, 140, 120) if x + y > 112 else None)
        with mock.patch.dict(TV.ICONS, scrap=scrap):
            cells, names = {(0, 0): "scrap", (1, 2): "speck"}, ("red", "green", "speck")
            plain = self.read(cells, names, params=None)
            self.assertEqual((plain[0, 0][0], plain[1, 2][0]), ("speck", "speck"))       # 따지지 않으면 틀린다
            got = self.read(cells, names)
        self.assertEqual((got[0, 0][0], got[1, 2][0]), (None, "speck"))

    def test_twins_are_told_apart_beside_the_digit(self):
        names = ("red", "twin1", "twin2")
        for name in ("twin1", "twin2"):
            self.assertEqual(self.read({(0, 0): name}, names, count="3", params=None)[0, 0][0], None)
            got = self.read({(0, 0): name}, names, count="3")[0, 0]
            self.assertIn(got, ((name, 3), (None, 3)))
            self.assertEqual(self.read({(0, 0): name}, names)[0, 0][0], None)       # 숫자 자리를 모르면 정하지 않는다
        self.assertIn("twin1", [self.read({(0, 0): "twin1"}, names, count=c)[0, 0][0] for c in "35"])

    def test_similar_rivals_stay_unknown(self):
        self.assertEqual(self.read({(0, 0): "split"}, ("red", "split", "split2"), count="3")[0, 0], (None, 3))


class OldCaptures(EditBase):
    """앞 버전이 분석한 캡처를 한 번 다시 본다."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(TV.ICONS, ICONS)
        patch.start()
        self.addCleanup(patch.stop)
        self.cid, image = self.store.db.execute("SELECT id, image FROM captures WHERE run_id=?", (self.run1,)).fetchone()
        rows = TV.screen({(0, 0): "odd", (0, 1): "odd", (0, 2): "odd", (1, 0): "green", (1, 1): "odd"})
        for at in ((0, 0), (0, 1), (1, 1)):
            rows = repaint(rows, at, RED)
        with open(os.path.join(self.world.image_dir, image), "wb") as f:
            f.write(encode_png(len(rows[0]) // 4, len(rows), rows))
        self.store.db.execute("UPDATE captures SET grid=?, taken_at='t0' WHERE id=?",
                              (json.dumps({"x": 0, "y": 0, "pitch": CELL, "cols": 4, "rows": 2}), self.cid))
        cells = [{"row": r, "col": c, "dx": 0, "dy": 0, "item_id": i, "category": i and "Currency", "name": i, "count": 1, "guess": None}
                 for r, c, i in ((0, 0, None), (0, 1, None), (0, 2, None), (1, 0, "green"), (1, 1, "speck"))]
        self.store.save_rewards(self.cid, cells, "t1", [], {"waystone", "tablet", large.KIND, large.PLAIN})
        self.names = {n: [{"id": n, "en": n, "ko": n, "category": "Currency"}] for n in ("green", "speck")}
        self.load = lambda grid: (TV.matcher(names=tuple(self.names)), {})

    def rows(self):
        return {(r, c): i for r, c, i in self.store.db.execute("SELECT row, col, item_id FROM rewards WHERE capture_id=?", (self.cid,))}

    def judged(self):
        return set(self.store.db.execute("SELECT judged FROM captures WHERE id=?", (self.cid,)).fetchone()[0].split(","))

    def doubt(self):
        return analysis.recheck_doubt(self.store, self.world.image_dir, self.load, self.names, P, lambda *_: None)[1]

    def red(self):
        return analysis.recheck_red(self.store, self.world.image_dir, self.load, self.names, P, lambda *_: None)[1]

    def test_wrong_scrap_goes_back_and_red_cells_leave_once(self):
        self.assertEqual(self.doubt(), 1)
        self.assertEqual(self.rows(), {(0, 0): None, (0, 1): None, (0, 2): None, (1, 0): "green", (1, 1): None})
        self.assertNotIn(large.PLAIN, self.judged())        # 장비 덩어리를 다시 찾게
        self.assertEqual(self.red(), 3)
        self.assertEqual(self.rows(), {(0, 2): None, (1, 0): "green"})
        self.assertTrue({vet.KIND, vet.DOUBT} <= self.judged())
        self.assertEqual((self.doubt(), self.red()), (0, 0))
        run = self.build()["run"][str(self.run1)]
        self.assertEqual(run["run"]["excluded_kinds"], {"unusable": 3})
        self.assertIn("뺀 것 3: 붉은 바탕 장비 3", report.text(report.collect(self.store.db, self.basis), self.basis))

    def test_cells_the_user_touched_stay(self):
        ids = {(r, c): i for i, r, c in self.store.db.execute("SELECT id, row, col FROM rewards WHERE capture_id=?", (self.cid,))}
        self.ed.reward_item(ids[1, 1], "Currency", "chaos", 1)
        self.ed.undo(self.ed.rewards_delete([ids[0, 0]])["edit"])
        self.assertEqual((self.doubt(), self.red()), (0, 1))
        self.assertEqual(self.rows(), {(0, 0): None, (0, 2): None, (1, 0): "green", (1, 1): "chaos"})


class Names(unittest.TestCase):
    def test_every_screen_calls_it_the_same(self):
        with open(os.path.join(TL.ROOT, "web", "app.js"), encoding="utf-8") as f:
            names = dict(re.findall(r'(\w+): "([^"]+)"', re.search(r"OUT_NAMES = \{(.*?)\}", f.read()).group(1)))
        self.assertEqual(names, report.KIND_LABELS)
        self.assertEqual({k: v for k, v in value_view.KINDS if k != "large"}, report.KIND_LABELS)


if __name__ == "__main__":
    unittest.main()
