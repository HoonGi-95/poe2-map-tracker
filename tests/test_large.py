"""여러 칸짜리 아이템(장비)을 한 덩어리로 찾아 보상과 모름 칸에서 빼기. 그림은 모두 코드로 그린 가짜다(large_fixture)."""
import json
import os
import random
import unittest
from unittest import mock

import large_fixture as F
from tracker import analysis, inventory, large, report, vision
from tracker.grid import Grid, count_occupied
from tracker.png import encode_png
from tracker.store import excluded_kinds, judged_kinds

from made_glyphs import MADE
from test_edits import EditBase
from test_rewards import cell

PITCH = 52.57
RED_ORB, GREEN_ORB = (200, 70, 60), (70, 190, 90)


def find(items, cols=6, rows=5, known=(), params=None, **kw):
    grid = Grid(8.3, 8.6, PITCH, cols, rows)
    return [tuple(b) for b in large.find(F.picture(grid, items, **kw), grid, params, known)]


def around(name, bg, row=0, col=2, cols=6, rows=5, seed=3):
    """장비 하나를 놓고 남은 칸을 모두 같은 바탕색의 한 칸짜리로 채운 배치."""
    rnd = random.Random(seed)
    w, h = F.size(name)
    mine = {(r, c) for r in range(row, row + h) for c in range(col, col + w)}
    return [(row, col, name, bg, None)] + [(r, c, rnd.choice(list(F.SMALL)), bg, rnd.choice((RED_ORB, GREEN_ORB)))
                                           for r in range(rows) for c in range(cols) if (r, c) not in mine]


class Find(unittest.TestCase):
    def test_each_shape_among_single_cells_of_the_same_background(self):
        """가장 어려운 경우: 같은 바탕색(파란, 붉은, 설정에 없는 색)의 한 칸짜리에 둘러싸인 장비."""
        for bg in (F.BLUE, F.RED, (5, 32, 8)):
            for name in set(F.LARGE) - set(F.LANCES):       # 가는 창은 아래에서(거의 빈 한 칸짜리와 섞이면 놓칠 수 있다)
                with self.subTest(name=name, bg=bg):
                    w, h = F.size(name)
                    self.assertEqual(find(around(name, bg)), [(0, 2, h, w)])

    def test_single_cells_are_never_joined(self):
        rnd = random.Random(5)
        for bg in (F.BLUE, F.RED):
            for shape in (*F.SMALL, F.EDGE_TO_EDGE):        # 같은 것 여럿, 가장자리에 닿는 것까지
                with self.subTest(shape=shape, bg=bg):
                    self.assertEqual(find([(r, c, shape, bg, RED_ORB) for r in range(5) for c in range(6)]), [])
        mixed = [(r, c, rnd.choice(list(F.SMALL)), rnd.choice((F.BLUE, F.RED)), rnd.choice((RED_ORB, GREEN_ORB)))
                 for r in range(5) for c in range(6)]
        self.assertEqual(find(mixed, noise=lambda: rnd.randint(-8, 8), slip=(2, -2)), [])

    def test_thin_slanted_lance(self):
        """칸마다 바탕색이 0.8~1.0인 가는 창. 이음이 기준보다 좁거나 색이 다르거나 비스듬해도 여덟 칸을 하나로."""
        rnd = random.Random(4)
        for name in F.LANCES:
            for slip in ((0, 0), (2, -2)):
                with self.subTest(name=name, slip=slip):
                    items = [(0, 1, name, F.BLUE, None)] + [(r, c, rnd.choice(("orb", "big", "square")), F.BLUE, RED_ORB)
                                                            for r in range(5) for c in range(6) if not (r < 4 and c in (1, 2))]
                    self.assertEqual(find(items, noise=lambda: rnd.randint(-6, 6), slip=slip), [(0, 1, 4, 2)])

    def test_almost_empty_single_cells_beside_a_blank_one_stay(self):
        """거의 빈 한 칸짜리(고리, 조각)끼리는, 장비의 빈 칸 옆이어도 묶지 않는다. 확실한 덩어리는 그 옆에서도 찾는다."""
        for name in ("ring", "shard"):
            with self.subTest(name=name):
                singles = [(r, c, name, F.BLUE, RED_ORB) for r in range(5) for c in range(6)]
                self.assertEqual(find(singles), [])
                blank = [(2, 2, lambda x, y: None, F.BLUE, None)] + [i for i in singles if i[:2] != (2, 2)]
                self.assertEqual(find(blank), [])

    def test_wrongly_known_cell_inside_a_sure_box(self):
        """활의 꽉 찬 칸을 시세 항목으로 잘못 알아봐도 버리지 않는다. 성긴 칸이 없는 장비와 사용자가 정한 칸은 버린다."""
        grid = Grid(8.3, 8.6, PITCH, 6, 5)
        bow = F.picture(grid, [(0, 2, "bow", F.BLUE, None)])
        self.assertEqual(large.find(bow, grid, None, {(0, 3)}), [(0, 2, 4, 2)])
        self.assertEqual(large.find(bow, grid, None, {(1, 2), (2, 2), (2, 3)}), [(0, 2, 4, 2)])     # 활시위 칸까지
        self.assertEqual(large.find(bow, grid, None, {(0, 3)}, {(0, 3)}), [])
        self.assertEqual(find([(0, 2, "armour", F.BLUE, None)], known={(1, 2)}), [])

    def test_detail_prints_each_border(self):
        import io
        import tempfile
        from contextlib import redirect_stdout
        grid = Grid(8, 8, 53, 4, 5)
        rows = F.picture(grid, [(0, 1, "lance", F.BLUE, None)])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.png")
            with open(path, "wb") as f:
                f.write(encode_png(len(rows[0]) // 4, len(rows), rows))
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(large.main([path, "8", "8", "53", "4", "5", "--detail"]), 0)
        self.assertIn("1행 2열부터 2x4칸", out.getvalue())
        self.assertIn("3-2 | 4-2: 폭", out.getvalue())
        self.assertIn("성긴 무리", out.getvalue())

    COUNT = {"count": {"cell": 53, "checked": [53], "area": [0, 0, 46, 23], "ink_height": 11}}

    @staticmethod
    def belt():
        """(1,1)과 (1,2)를 꽉 채운 두 칸짜리 하나(색이 왼쪽에서 오른쪽으로 이어지며 바뀐다)와, 떨어져 있는 한 칸짜리 하나."""
        def part(side):
            def shape(x, y):
                return abs(y - .5) < .33 and (x > .1 if side == 0 else x < .9) and (lambda along: tuple(
                    int(v * (.6 + .5 * along)) for v in (150, 110, 70)))((x + side) / 2)
            return shape
        return [(1, 1, part(0), F.BLUE, None), (1, 2, part(1), F.BLUE, None), (3, 3, "orb", F.BLUE, RED_ORB)]

    def with_counts(self, items, numbers, known=(), black=0):
        """items를 그리고 numbers의 칸에 지어낸 숫자를 찍어서 찾는다."""
        grid = Grid(8.3, 8.6, PITCH, 6, 5)
        rows = [bytearray(r) for r in F.picture(grid, items)]
        for r, c in numbers:
            x0, y0 = grid.origin(c, r)
            for y, line in enumerate(MADE.glyphs["4"]):
                for x, ch in enumerate(line):
                    if ch in "#.":
                        i = 4 * (x0 + 4 + x)
                        rows[y0 + 4 + y][i:i + 3] = bytes((240, 240, 238) if ch == "#" else (black,) * 3)
        return [tuple(b) for b in large.find([bytes(r) for r in rows], grid, self.COUNT, known)]

    def test_full_two_cell_item_without_a_number(self):
        """꽉 찬 두 칸(허리띠)은 다른 칸에 숫자가 또렷이 보이는 그림에서, 두 칸 모두 숫자가 없을 때만 하나로 본다."""
        items = self.belt()
        self.assertEqual(self.with_counts(items, [(3, 3)]), [(1, 1, 1, 2)])
        self.assertEqual(self.with_counts(items, []), [])                       # 숫자가 보이는 칸이 없으면 알 수 없다
        self.assertEqual(self.with_counts(items, [(3, 3)], black=40), [])       # 글자가 또렷하지 않은 화면
        self.assertEqual(self.with_counts(items, [(3, 3), (1, 1)]), [])         # 한 칸에 숫자가 있다
        self.assertEqual(self.with_counts(items, [(3, 3)], {(1, 2)}), [])       # 한 칸은 아는 아이템이다
        self.assertEqual(find(items), [])

    def test_neighbours_that_reach_the_edge_stay_single(self):
        """숫자 없는 한 칸짜리 둘의 그림이 칸 가장자리까지 닿아도, 색이 경계에서 바뀌거나 그림이 같으면 한 장비로 보지 않는다."""
        edge = F.EDGE_TO_EDGE
        for other in ((190, 110, 60), RED_ORB):
            items = [(1, 1, edge, F.BLUE, RED_ORB), (1, 2, edge, F.BLUE, other), (3, 3, "orb", F.BLUE, RED_ORB)]
            self.assertEqual(self.with_counts(items, [(3, 3)]), [])

    def test_unchecked_cell_size_does_not_look_for_numbers(self):
        """실제 화면으로 확인하지 않은 칸 크기에서는 숫자가 없다는 것을 근거로 쓰지 않는다."""
        items = self.belt()
        self.COUNT = {"count": {**Find.COUNT["count"], "checked": [71]}}
        self.assertEqual(self.with_counts(items, [(3, 3)]), [])

    def test_single_cells_without_numbers_stay_single(self):
        rnd = random.Random(4)
        for bg in (F.BLUE, F.RED):
            items = [(r, c, rnd.choice(("orb", "big", "square", "ring")), bg, rnd.choice((RED_ORB, GREEN_ORB))) for r in range(5) for c in range(6)]
            self.assertEqual(self.with_counts(items, [(0, 0), (4, 5)]), [])

    def test_known_cell_inside_drops_the_box(self):
        items = [(0, 2, "helmet", F.BLUE, None)]
        self.assertEqual(find(items), [(0, 2, 2, 2)])
        self.assertEqual(find(items, known={(0, 2)}), [])
        self.assertEqual(find(items, known={(0, 1)}), [(0, 2, 2, 2)])

    def test_almost_empty_cell_read_as_an_item_does_not_stop_the_box(self):
        """창의 가는 끝을 시세 항목으로 잘못 알아본 경우. 사용자가 정한 칸이면 그래도 지킨다."""
        items = [(0, 2, "spear", F.RED, None)]
        self.assertEqual(find(items, known={(3, 2)}), [(0, 2, 4, 2)])
        grid = Grid(8.3, 8.6, PITCH, 6, 5)
        self.assertEqual(large.find(F.picture(grid, items), grid, None, {(3, 2)}, {(3, 2)}), [])

    def test_bright_or_empty_screens(self):
        self.assertEqual(find([]), [])
        grid = Grid(8, 8, PITCH, 3, 3)
        self.assertEqual(large.find([bytes((130, 120, 90, 255)) * 200] * 200, grid), [])

    def test_quick_count_does_not_see_background_only_cells(self):
        """캡처 직후의 싼 세기(grid.count_occupied)는 바탕색뿐인 칸을 파랗든 붉든 빈 칸으로 센다."""
        grid = Grid(8.3, 8.6, PITCH, 2, 1)
        for bg in (F.BLUE, F.RED):
            self.assertEqual(count_occupied(F.picture(grid, [(0, 0, lambda x, y: None, bg, None)]), grid), 0)


class NoIcons:
    """아이콘을 하나도 모르는 대조 도구 대신: 모든 칸이 모름."""
    icons, excluded = [], frozenset()

    def rank(self, *_):
        return []


class Reader:
    mark_letters = ""

    def count(self, *_):
        return 1


class Stored(EditBase):
    """분석과 지난 캡처 다시 보기."""

    def setUp(self):
        super().setUp()
        self.cid, image = self.store.db.execute("SELECT id, image FROM captures WHERE run_id=?", (self.run1,)).fetchone()
        self.image = os.path.join(self.world.image_dir, image)
        self.draw([(0, 1, "staff", F.BLUE, None), (0, 0, "orb", F.BLUE, RED_ORB), (1, 3, "ring", F.BLUE, GREEN_ORB)], rows=3)

    def draw(self, items, rows):
        px = F.picture(Grid(8, 8, 53, 4, rows), items)
        with open(self.image, "wb") as f:
            f.write(encode_png(len(px[0]) // 4, len(px), px))
        self.store.db.execute("UPDATE captures SET grid=?, analyzed_at=NULL WHERE id=?", (json.dumps(
            {"x": 8, "y": 8, "pitch": 53, "cols": 4, "rows": rows}), self.cid))
        self.store.db.execute("DELETE FROM rewards")

    def state(self):
        cells = [tuple(r) for r in self.store.db.execute(
            "SELECT row, col FROM rewards WHERE capture_id=? ORDER BY row, col", (self.cid,))]
        excluded, unknown, judged = self.store.db.execute(
            "SELECT excluded, unknown, judged FROM captures WHERE id=?", (self.cid,)).fetchone()
        return cells, excluded and json.loads(excluded), unknown, judged

    def analyze(self, params, empty_below=60):
        rec = inventory.Recognizer(NoIcons(), Reader(), {}, {}, empty_below, {}, params)
        todo = [c for c in self.store.captures(only_new=False) if c[0] == self.cid]
        analysis.analyze(self.store, todo, self.world.image_dir, lambda g: rec, "t", lambda *_: None)

    def recheck(self):
        return analysis.recheck_large(self.store, self.world.image_dir, {}, lambda *_: None)

    STAFF = [0, 1, "large", 3, 2]

    def test_scan_command_reports_it(self):
        import io
        from contextlib import redirect_stdout
        import tracker.__main__ as M
        rec = inventory.Recognizer(NoIcons(), Reader(), {}, {}, 60, {}, {})
        out = io.StringIO()
        with mock.patch.object(inventory, "load_recognizer", lambda *_: rec), redirect_stdout(out):
            M.scan_image({"inventory_grid": {"x": 8, "y": 8, "pitch": 53, "cols": 4, "rows": 3}}, self.image, None, None)
        self.assertIn("1행  2열  장비(2x3칸)  (보상에서 뺌)", out.getvalue())
        self.assertIn("아이템 2칸 중 0칸 인식, 2칸 모름", out.getvalue())
        self.assertIn("뺀 것 1: 장비 1", out.getvalue())

    def test_new_capture(self):
        self.analyze({})
        self.assertEqual(self.state(), ([(0, 0), (1, 3)], [self.STAFF], 2, "large"))
        run = self.build()["run"][str(self.run1)]
        self.assertEqual((run["run"]["excluded_cells"], run["run"]["excluded_kinds"]), (0, {"large": 1}))
        self.assertEqual(run["excluded"], [{"capture_id": self.cid, "row": 0, "col": 1, "kind": "large", "rows": 3, "cols": 2}])
        self.assertIn("뺀 것 1: 장비 1", report.text(report.collect(self.store.db, self.basis), self.basis))
        self.assertEqual({t["id"] for t in self.store.unjudged()} & {self.cid}, {self.cid})   # 경로석·서판은 아직 안 가려 봄

    def test_old_capture_is_looked_at_once_and_ends_the_same(self):
        self.analyze(None)
        self.assertGreater(len(self.state()[0]), 2)
        self.store.db.execute("UPDATE captures SET judged=NULL, excluded='[]' WHERE id=?", (self.cid,))    # 앞 버전이 남긴 것
        self.assertEqual(self.recheck(), (1, 1))
        self.assertEqual(self.state(), ([(0, 0), (1, 3)], [self.STAFF], 2, "large,tablet,waystone"))
        os.remove(self.image)
        self.assertEqual(self.recheck(), (0, 0))

    def test_capture_searched_the_old_way_is_looked_at_once_more(self):
        """앞 버전이 이미 덩어리를 찾은 캡처도 지금 방법으로 한 번 더 본다. 전에 뺀 것을 두 번 빼지 않는다."""
        self.analyze({})
        params = Find.COUNT
        look = lambda: analysis.recheck_large(self.store, self.world.image_dir, params, lambda *_: None)
        self.assertEqual(look(), (1, 0))
        self.assertEqual(self.state(), ([(0, 0), (1, 3)], [self.STAFF], 2, "large,large-plain"))
        self.assertEqual(look(), (0, 0))

    def test_unreadable_image_is_left_for_later(self):
        self.analyze(None)
        with open(self.image, "rb") as f:
            data = f.read()
        os.remove(self.image)
        self.assertEqual(self.recheck(), (0, 0))
        with open(self.image, "wb") as f:
            f.write(data)
        self.assertEqual(self.recheck(), (1, 1))

    def test_cells_the_user_touched_stay(self):
        self.analyze(None)
        ids = {(r, c): i for i, r, c in self.store.db.execute(
            "SELECT id, row, col FROM rewards WHERE capture_id=?", (self.cid,))}
        self.ed.undo(self.ed.rewards_delete([ids[0, 2]])["edit"])       # 보상 아님을 되돌린 칸
        self.recheck()
        self.assertEqual(self.state()[:2], ([(0, 0), (0, 2), (1, 3)], [self.STAFF]))
        self.analyze({})                                                # --reanalyze도 같다
        self.assertEqual(self.state()[:2], ([(0, 0), (0, 2), (1, 3)], [self.STAFF]))

    def test_cell_the_user_named_keeps_the_box_away(self):
        self.analyze(None)
        wid = self.store.db.execute("SELECT id FROM rewards WHERE capture_id=? AND row=0 AND col=2", (self.cid,)).fetchone()[0]
        self.ed.reward_item(wid, "Currency", "chaos", 1)
        before = self.state()[0]
        self.assertEqual(self.recheck(), (1, 0))
        self.assertEqual(self.state()[0], before)
        self.analyze({})                                                # --reanalyze도 같다
        self.assertEqual((self.state()[0], self.state()[1] or []), (before, []))

    def test_recheck_and_reanalyze_agree_wherever_the_user_named_a_cell(self):
        """가는 창의 칸마다 하나씩 손으로 정해 두고, 지난 캡처 다시 보기와 --reanalyze의 결과를 견준다.
        바탕색뿐인 칸에도 줄이 있게 빈 칸을 거르지 않고 분석한다."""
        self.draw([(0, 1, "lance", F.BLUE, None), (0, 0, "orb", F.BLUE, RED_ORB), (4, 1, "ring", F.BLUE, GREEN_ORB)], rows=5)
        boxes = []
        for at in ((0, 2), (1, 1), (2, 1), (3, 1), (0, 0), None):
            with self.subTest(named=at):
                self.store.db.execute("DELETE FROM rewards")
                self.analyze(None, 0)
                if at:
                    wid = self.store.db.execute("SELECT id FROM rewards WHERE capture_id=? AND row=? AND col=?",
                                                (self.cid, *at)).fetchone()[0]
                    self.ed.reward_item(wid, "Currency", "chaos", 1)
                self.recheck()
                once = self.state()
                self.analyze({}, 0)
                again = self.state()
                self.assertEqual((once[0], once[1] or [], once[2]), (again[0], again[1] or [], again[2]))
                found = [large.Box(e[0], e[1], e[3], e[4]) for e in once[1] or []]
                self.assertNotIn(at, {c for b in found for c in large.cells_of(b)})
                boxes.append(tuple(found))
        self.assertEqual(boxes[-2:], [((0, 1, 4, 2),)] * 2)      # 창 밖을 정했거나 정한 칸이 없으면 창 전체

    def test_reading_old_values(self):
        self.assertEqual(excluded_kinds([None, "x", '[[0, 1, "tablet"], [1, 1, "large", 2, 2]]']), {"tablet": 1, "large": 1})
        self.assertEqual((judged_kinds(None, None), judged_kinds(None, "[]"), judged_kinds("", None)),
                         (set(), {"waystone", "tablet"}, set()))
        self.assertEqual(report.excluded_text({"waystone": 2, "large": 1}), "뺀 것 3: 경로석 2 · 장비 1")
        self.assertEqual(report.excluded_text({}), "")


if __name__ == "__main__":
    unittest.main()
