"""여러 칸짜리 시세 아이템 알아보기(tracker/multicell.py, 사용자 결정 2026-12-25). 그림은 모두 코드로 그린다."""
import json
import math
import os
import random
import tempfile
import unittest
from unittest import mock

from tracker import analysis, gamedata, inventory, large, multicell
from tracker.gamedata import GameData
from tracker.grid import Grid
from tracker.png import encode_png, write_png
from tracker.store import judged_kinds

import large_fixture as F
from made_glyphs import MADE
from test_edits import EditBase
from test_large import NoIcons, RED_ORB, Reader

UNIT = 64
COUNT = {"cell": 53, "checked": [53], "area": [0, 0, 46, 23], "ink_height": 11}
PARAMS = {"count": COUNT}


def icon(cols, rows, seed):
    """지어낸 아이콘: 투명한 바탕 위의 얼룩진 덩어리. seed마다 색과 무늬가 다르다."""
    rnd = random.Random(seed)
    w, h = cols * UNIT, rows * UNIT
    base = [rnd.randrange(60, 200) for _ in range(3)]
    waves = [(rnd.uniform(.03, .12), rnd.uniform(.03, .12), rnd.uniform(0, 6)) for _ in range(3)]
    out = []
    for y in range(h):
        line = bytearray()
        for x in range(w):
            inside = ((x - w / 2) / (w * .46)) ** 2 + ((y - h / 2) / (h * .46)) ** 2 < 1
            line += bytes([min(255, max(0, int(base[i] + 50 * math.sin(x * a + y * b + c)))) for i, (a, b, c) in enumerate(waves)]
                          + [255 if inside else 0])
        out.append(bytes(line))
    return w, h, out


ICONS = {"egg": icon(2, 2, 1), "drum": icon(2, 2, 2), "ore": icon(2, 3, 3), "crown": icon(3, 2, 4)}
SIZES = {k: multicell.cells_of_icon(v[:2]) for k, v in ICONS.items()}


def paste(rows, grid, name, row, col, scale=1.0, slip=(0, 0), bg=F.BLUE):
    """rows 위에 아이콘 name을 칸 (row, col)부터 그린다(게임처럼 칸 크기에 맞춰 줄여서)."""
    w, h, px = ICONS[name]
    cols, nrows = SIZES[name]
    (x0, y0), (x1, y1) = grid.origin(col, row), grid.origin(col + cols, row + nrows)
    out = [bytearray(r) for r in rows]
    for y in range(y0 + 1, y1):
        for x in range(x0 + 1, x1):
            out[y][4 * x:4 * x + 3] = bytes(bg)
    width, height = round((x1 - x0) * scale), round((y1 - y0) * scale)
    left, top = x0 + (x1 - x0 - width) // 2 + slip[0], y0 + (y1 - y0 - height) // 2 + slip[1]
    for y in range(height):
        for x in range(width):
            i = 4 * (x * w // width)
            p = px[y * h // height][i:i + 4]
            if p[3]:
                out[top + y][4 * (left + x):4 * (left + x) + 3] = p[:3]
    return [bytes(r) for r in out]


def number(rows, grid, row, col):
    out = [bytearray(r) for r in rows]
    x0, y0 = grid.origin(col, row)
    for y, line in enumerate(MADE.glyphs["4"]):
        for x, ch in enumerate(line):
            if ch in "#.":
                out[y0 + 4 + y][4 * (x0 + 4 + x):4 * (x0 + 4 + x) + 3] = bytes((240, 240, 238) if ch == "#" else (0, 0, 0))
    return [bytes(r) for r in out]


def matcher(names=ICONS):
    return multicell.MultiMatcher({k: SIZES[k] for k in names}, lambda k: ICONS[k])


def pick(rows, grid, names=ICONS, known=(), named=()):
    boxes = large.find(rows, grid, PARAMS, known, named)
    cells = {(r, c) for r in range(grid.rows) for c in range(grid.cols)}
    gear, items = multicell.pick(rows, grid, boxes, matcher(names), cells - set(known), known, named)
    return sorted(map(tuple, gear)), sorted((tuple(b), m.key) for b, m in items)


class Matching(unittest.TestCase):
    def test_size_comes_from_the_icon(self):
        for size, cells in (((64, 64), None), ((128, 128), (2, 2)), ((192, 128), (3, 2)), ((128, 256), (2, 4)), ((64, 128), (1, 2)),
                            ((94, 94), None), ((104, 104), None), ((48, 48), None), ((128, 100), None), ((0, 0), None)):
            self.assertEqual(multicell.cells_of_icon(size), cells, size)

    def test_found_at_other_cell_sizes_places_and_backgrounds(self):
        for pitch in (39.4, 52.64, 70.2, 105.2):
            for bg in (F.BLUE, F.RED):
                grid = Grid(8.3, 8.6, pitch, 6, 5)
                rows = F.picture(grid, [(0, 0, "orb", bg, RED_ORB)])
                step = max(1, round(pitch / 53))
                rows = paste(rows, grid, "egg", 0, 2, .99, (step, -step), bg)
                rows = paste(rows, grid, "ore", 2, 4, 1.01, (0, step), bg)
                with self.subTest(pitch=pitch, bg=bg):
                    self.assertEqual(pick(rows, grid), ([], [((0, 2, 2, 2), "egg"), ((2, 4, 3, 2), "ore")]))

    def test_equipment_of_the_same_size_stays_equipment(self):
        grid = Grid(8.3, 8.6, 52.57, 6, 5)
        for name in ("helmet", "armour", "shield", "staff"):
            for bg in (F.BLUE, F.RED):
                rows = F.picture(grid, [(0, 2, name, bg, None)])
                gear, items = pick(rows, grid)
                with self.subTest(name=name, bg=bg):
                    self.assertEqual((len(gear), items), (1, []))

    def test_another_item_of_the_same_size_is_not_taken(self):
        """받아 둔 아이콘에 없는 같은 크기의 그림은 장비로 남는다."""
        grid = Grid(8.3, 8.6, 52.57, 6, 5)
        rows = paste(F.picture(grid, []), grid, "drum", 1, 1)
        self.assertEqual(pick(rows, grid, ["egg", "ore"]), ([(1, 1, 2, 2)], []))
        self.assertEqual(pick(rows, grid), ([], [((1, 1, 2, 2), "drum")]))

    def test_items_wider_than_equipment(self):
        """3x2는 장비로는 찾지 않는 크기다. 아이콘과 맞을 때만 그 크기로 본다."""
        grid = Grid(8.3, 8.6, 52.57, 6, 5)
        rows = paste(F.picture(grid, [(0, 0, "orb", F.BLUE, RED_ORB)]), grid, "crown", 1, 2)
        self.assertEqual(pick(rows, grid), ([], [((1, 2, 2, 3), "crown")]))
        self.assertEqual(pick(rows, grid, ["egg"])[1], [])

    def test_item_the_box_search_misses_is_still_found(self):
        """그림 안에서 색이 크게 바뀌어 덩어리로 묶이지 않아도 아이콘과 맞으면 찾는다."""
        grid = Grid(8.3, 8.6, 70.2, 6, 5)
        rows = paste(F.picture(grid, []), grid, "ore", 1, 2)
        self.assertEqual(large.find(rows, grid, PARAMS), [])
        self.assertEqual(pick(rows, grid), ([], [((1, 2, 3, 2), "ore")]))

    def test_mostly_clear_icon_does_not_match_an_empty_place(self):
        """거의 투명한 아이콘은 빈 바탕과도 점수가 낮다. 빈 칸이나 다른 물건 자리에 있다고 하지 않는다."""
        w, h = 3 * UNIT, 2 * UNIT
        thin = (w, h, [b"".join(bytes((90, 70, 60, 255)) if (x - 96) ** 2 + (y - 64) ** 2 < 900 else bytes(4) for x in range(w))
                       for y in range(h)])
        grid = Grid(8.3, 8.6, 52.57, 6, 5)
        cells = {(r, c) for r in range(5) for c in range(6)}
        find = lambda rows: [(tuple(b), m.key) for b, m in multicell.pick(
            rows, grid, [], multicell.MultiMatcher({"thin": (3, 2)}, lambda k: thin), cells)[1]]
        ICONS["thin"], SIZES["thin"] = thin, (3, 2)
        self.addCleanup(lambda: (ICONS.pop("thin"), SIZES.pop("thin")))
        for bg in (F.BLUE, F.RED):
            empty = F.picture(grid, [(4, 0, "orb", bg, RED_ORB)])
            self.assertEqual(find(empty), [])
            self.assertEqual(find(paste(empty, grid, "thin", 1, 2, bg=bg)), [((1, 2, 2, 3), "thin")])

    def test_cell_the_user_named_or_a_known_item_keeps_it_away(self):
        grid = Grid(8.3, 8.6, 52.57, 6, 5)
        rows = paste(F.picture(grid, []), grid, "egg", 1, 1)
        self.assertEqual(pick(rows, grid, named={(1, 2)}), ([], []))
        self.assertEqual(pick(rows, grid, known={(1, 2)}), ([], []))
        self.assertEqual(multicell.pick(rows, grid, [], matcher()), ([], []))       # 모르는 칸이 없으면 보지 않는다

    def test_visible_number_leaves_the_count_unknown(self):
        grid = Grid(8.3, 8.6, 52.57, 6, 5)
        plain = paste(F.picture(grid, [(4, 0, "orb", F.BLUE, RED_ORB)]), grid, "egg", 1, 1)
        rows, box = number(plain, grid, 4, 0), large.Box(1, 1, 2, 2)
        self.assertEqual(multicell.count_of(rows, grid, box, COUNT), 1)
        self.assertIsNone(multicell.count_of(number(rows, grid, 1, 1), grid, box, COUNT))
        self.assertIsNone(multicell.count_of(plain, grid, box, COUNT))      # 숫자가 하나도 보이지 않는 그림: 없다는 것도 믿지 않는다

    def test_only_at_checked_cell_sizes(self):
        """실제 화면으로 확인하지 않은 칸 크기에서는 전처럼 장비로 뺀다."""
        for pitch, found in ((52.57, True), (39.4, False), (70.2, False)):
            grid = Grid(8.3, 8.6, pitch, 6, 5)
            rows = paste(F.picture(grid, []), grid, "egg", 1, 1)
            m = multicell.MultiMatcher(SIZES, lambda k: ICONS[k], {"checked": [53]})
            gear, items = multicell.pick(rows, grid, [large.Box(1, 1, 2, 2)], m)
            self.assertEqual((len(gear), len(items)), (0, 1) if found else (1, 0), pitch)

    def test_icon_shared_by_several_items_stays_equipment(self):
        grid = Grid(8.3, 8.6, 52.57, 6, 5)
        rows = paste(F.picture(grid, []), grid, "egg", 1, 1)
        m = multicell.MultiMatcher(SIZES, lambda k: ICONS[k], shared={"egg"})
        self.assertEqual(multicell.pick(rows, grid, [large.Box(1, 1, 2, 2)], m), ([large.Box(1, 1, 2, 2)], []))

    def test_icons_of_several_cells_come_from_the_downloaded_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = GameData(tmp)
            os.makedirs(data.icon_dir)
            for key in ("egg", "crown"):
                write_png(data.icon_path(key), *ICONS[key])
            write_png(data.icon_path("one"), 64, 64, [bytes(256)] * 64)
            write_png(data.icon_path("odd"), 94, 94, [bytes(376)] * 94)
            with open(data.items_path, "w", encoding="utf-8") as f:
                json.dump([{"id": k, "icon": k} for k in ("egg", "crown", "one", "odd", "not here")], f)
            self.assertEqual(data.multi_icons(), {"egg": (2, 2), "crown": (3, 2)})
            with mock.patch.object(gamedata, "png_size") as read:       # 다시 읽지 않는다
                self.assertEqual(GameData(tmp).multi_icons(), {"egg": (2, 2), "crown": (3, 2)})
                read.assert_not_called()
            write_png(data.icon_path("drum"), *ICONS["drum"])           # 아이콘을 새로 받았으면 다시 읽는다
            with open(data.items_path, "w", encoding="utf-8") as f:
                json.dump([{"id": "drum", "icon": "drum"}], f)
            os.utime(data.items_path, ns=(1, 1))
            self.assertEqual(GameData(tmp).multi_icons(), {"drum": (2, 2)})


class Stored(EditBase):
    NAMES = {k: [{"id": f"the-{k}", "category": "Fragments", "ko": f"지어낸 {k}", "en": k}] for k in ICONS}

    def setUp(self):
        super().setUp()
        self.cid, image = self.store.db.execute("SELECT id, image FROM captures WHERE run_id=?", (self.run1,)).fetchone()
        grid = Grid(8, 8, 53, 5, 3)
        rows = F.picture(grid, [(0, 0, "orb", F.BLUE, RED_ORB), (0, 3, "staff", F.BLUE, None)])
        rows = number(paste(rows, grid, "egg", 1, 1), grid, 0, 0)
        with open(os.path.join(self.world.image_dir, image), "wb") as f:
            f.write(encode_png(len(rows[0]) // 4, len(rows), rows))
        self.store.db.execute("UPDATE captures SET grid=?, analyzed_at=NULL WHERE id=?", (json.dumps(
            {"x": 8, "y": 8, "pitch": 53, "cols": 5, "rows": 3}), self.cid))
        self.store.db.execute("DELETE FROM rewards")
        self.store.db.commit()

    def analyze(self, multi=True):
        rec = inventory.Recognizer(NoIcons(), Reader(), self.NAMES, {}, 60, {}, PARAMS, matcher() if multi else None)
        todo = [c for c in self.store.captures(only_new=False) if c[0] == self.cid]
        analysis.analyze(self.store, todo, self.world.image_dir, lambda g: rec, "t", lambda *_: None)

    def recheck(self):
        return analysis.recheck_multi(self.store, self.world.image_dir, PARAMS, matcher(), self.NAMES, lambda *_: None)

    def state(self):
        rows = self.store.db.execute("SELECT row, col, item_id, count, rows, cols, source FROM rewards WHERE capture_id=? ORDER BY row, col",
                                     (self.cid,)).fetchall()
        excluded, unknown = self.store.db.execute("SELECT excluded, unknown FROM captures WHERE id=?", (self.cid,)).fetchone()
        return [tuple(r) for r in rows], [e[:2] for e in json.loads(excluded)], unknown

    ORB, EGG = (0, 0, None, 1, None, None, None), (1, 1, "the-egg", 1, 2, 2, None)

    def test_new_capture_counts_it_as_one_reward(self):
        self.analyze()
        self.assertEqual(self.state(), ([self.ORB, self.EGG], [[0, 3]], 1))
        run = self.build()["run"][str(self.run1)]
        self.assertEqual([i["count"] for i in run["items"]], [1])
        self.assertEqual(run["run"]["excluded_kinds"], {"large": 1})
        self.assertEqual(run["unknown"][0]["rows"], 1)

    def test_old_capture_is_compared_once(self):
        self.analyze(multi=False)
        self.assertEqual(self.state(), ([self.ORB], [[0, 3], [1, 1]], 1))
        self.assertEqual(self.recheck(), (1, 1))
        self.assertEqual(self.state(), ([self.ORB, self.EGG], [[0, 3]], 1))
        self.assertEqual(self.recheck(), (0, 0))
        judged = self.store.db.execute("SELECT judged, excluded FROM captures WHERE id=?", (self.cid,)).fetchone()
        self.assertIn(multicell.KIND, judged_kinds(*judged))

    def test_item_the_user_added_by_hand_is_not_counted_twice(self):
        self.analyze(multi=False)
        self.store.db.execute("INSERT INTO rewards (capture_id, row, col, item_id, category, name, count, source)"
                              " VALUES (?,-1,-1,'the-egg','Fragments','x',1,'manual')", (self.cid,))
        self.store.db.commit()
        self.assertEqual(self.recheck(), (1, 0))
        self.assertEqual(self.state()[1], [[0, 3], [1, 1]])

    def test_item_added_by_hand_is_not_counted_twice_by_a_full_analysis(self):
        """전부 다시 분석(stats --reanalyze)해도 다시 견주기와 결과가 같다."""
        self.analyze(multi=False)
        self.store.db.execute("INSERT INTO rewards (capture_id, row, col, item_id, category, name, count, source)"
                              " VALUES (?,-1,-1,'the-egg','Fragments','x',1,'manual')", (self.cid,))
        self.store.db.commit()
        self.analyze()
        rows, excluded, unknown = self.state()
        self.assertEqual((rows, sorted(excluded), unknown), ([(-1, -1, "the-egg", 1, None, None, "manual"), self.ORB], [[0, 3], [1, 1]], 1))
        self.assertEqual([i["count"] for i in self.build()["run"][str(self.run1)]["items"]], [1])

    def test_box_that_only_overlaps_the_item_goes_away(self):
        """아이템과 일부만 겹치는 덩어리는 장비로 남지 않는다. 아이템 밖에 남은 칸은 비어 있지 않으면 모름이다(새 분석과 같게)."""
        self.analyze(multi=False)
        self.store.db.execute("UPDATE captures SET excluded='[[0, 3, \"large\", 3, 2], [0, 0, \"large\", 3, 2]]' WHERE id=?", (self.cid,))
        self.store.db.execute("DELETE FROM rewards")
        self.store.db.commit()
        self.assertEqual(self.recheck(), (1, 1))
        rows, excluded, unknown = self.state()
        self.assertEqual(excluded, [[0, 3]])
        self.assertEqual([r[:4] for r in rows], [(0, 0, None, None), (1, 1, "the-egg", 1)])     # (0,1), (1,0), (2,0)은 빈 칸
        self.assertEqual(unknown, 1)

    def test_what_the_user_changed_stays_after_another_analysis(self):
        """고치거나 지운 여러 칸짜리는 차지한 칸 모두가 그대로다: 다시 분석해도 나머지 칸이 모름으로 올라오지 않는다."""
        self.analyze()
        wid = self.store.db.execute("SELECT id FROM rewards WHERE rows=2").fetchone()[0]
        self.ed.reward_count(wid, 3)
        want = ([self.ORB, (1, 1, "the-egg", 3, 2, 2, "edited")], [[0, 3]], 1)
        self.assertEqual(self.state(), want)
        self.analyze()
        self.assertEqual(self.state(), want)
        gone = self.ed.rewards_delete([wid])["edit"]
        self.analyze()
        self.assertEqual(self.state(), ([self.ORB], [[0, 3]], 1))
        self.ed.undo(gone)
        self.assertEqual(self.state(), want)


if __name__ == "__main__":
    unittest.main()
