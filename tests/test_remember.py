"""답한 그림 기억하기(tracker/remember.py): 답 모으기, 견주기, 분석에 쓰기, 보고 지우기.

그림은 모두 코드로 그린다. 게임 화면이나 사용자의 캡처에서 나온 것은 없다. 데이터 폴더는 임시 폴더다."""
import io
import os
import unittest
from contextlib import redirect_stdout
from unittest import mock

import tracker.__main__ as M
from tracker import remember, report, settings, value_view
from tracker.edits import Editor
from tracker.png import read_png

import test_learnwork as TW
import test_vision as TV
from made_capture import CELL
from test_editserver import ServerBase

CFG = settings.load(TW.ROOT)
P = remember.params(CFG)
QUIET = "2026-12-10 00:00:00"


def patchy(seed, colors=((90, 200, 210), (200, 90, 40), (70, 90, 200), (120, 160, 60))):
    """시세 항목에 없는, 얼룩이 있는 그림."""
    return TV.icon(lambda x, y: colors[(x // 9 * 7 + y // 9 * 5 + seed * (x // 9)) % 4] if (x - 32) ** 2 + (y - 32) ** 2 < 28 ** 2 else None)


STRANGE = {"odd1": patchy(1), "odd2": patchy(2), "faint": TV.icon(lambda x, y: (90, 200, 210) if abs(x - 50) + abs(y - 50) < 7 else None)}


class Compare(unittest.TestCase):
    """그림 견주기."""

    def setUp(self):
        patch = mock.patch.dict(TV.ICONS, STRANGE)
        patch.start()
        self.addCleanup(patch.stop)

    def far(self, a, b, shift=(0, 0), change=None):
        known = remember.picture(remember.crop(TV.screen({(0, 1): a}), CELL, 0, CELL), CELL)
        rows = [bytearray(r) for r in TV.screen({(0, 1): b})]
        if change:
            change(rows)
        return remember.nearest(known, remember.table([bytes(r) for r in rows], CELL + shift[0], shift[1], CELL), P)

    def test_same_picture_a_little_off(self):
        for shift in ((0, 0), (1, 0), (0, 1), (-1, 1)):
            self.assertTrue(remember.same(self.far("odd1", "odd1", shift), P), shift)

    def test_other_pictures(self):
        for a, b in (("odd1", "odd2"), ("odd1", "red"), ("red", "green"), ("green", "split")):
            self.assertFalse(remember.same(self.far(a, b), P), (a, b))

    def test_letters_do_not_matter_but_colors_do(self):
        def draw(color, edge):
            def change(rows):
                for y in range(28, 44):
                    for x in range(CELL + 6, CELL + 24):
                        rows[y][4 * x:4 * x + 3] = bytes(color if (x // 3) % 2 else edge)
            return change
        self.assertTrue(remember.same(self.far("odd1", "odd1", change=draw((240, 240, 238), (0, 0, 0))), P))
        self.assertFalse(remember.same(self.far("odd1", "odd1", change=draw((240, 40, 38), (40, 0, 90))), P))

    def test_nearly_empty_cell_is_never_the_same(self):
        self.assertIsNone(self.far("faint", "faint"))

    def test_nothing_outside_the_image(self):
        rows = TV.screen({(0, 0): "odd1"})
        self.assertIsNone(remember.crop(rows, -1, 0, CELL))
        self.assertIsNone(remember.crop(rows, len(rows[0]) // 4 - CELL + 1, 0, CELL))
        remember.table(rows, 0, 0, CELL).blocks(-8, -8)


class Base(TW.Base):
    FIRST = {(0, 0): ("odd1", ""), (0, 1): ("odd2", ""), (0, 2): ("green", "2")}

    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(TV.ICONS, STRANGE)
        patch.start()
        self.addCleanup(patch.stop)
        self.w = self.world()
        self.ed = Editor(self.w.store.db, lambda: "2026-12-10 00:00:00", items=self.w.data.items)
        self.runs = 0

    def add(self, cells, **cfg):
        """판 하나를 더해 그 캡처를 분석한다. {(행, 열): 아이템 id나 뺀 종류나 None}과 캡처 id."""
        self.runs += 1
        n = self.runs
        self.w.run(f"21:{2 * n:02d}:00", f"21:{2 * n + 1:02d}:00", "MapB", 10 + n)
        self.w.capture(cells, f"2026-12-09 21:{2 * n + 1:02d}:30")
        with redirect_stdout(io.StringIO()):
            M.analyze_captures(dict(CFG, league="Standard", **cfg), self.w.store, self.w.store.captures())
        cid, out = self.w.store.db.execute("SELECT id, excluded FROM captures ORDER BY id DESC LIMIT 1").fetchone()
        from tracker.store import excluded_list
        got = {(r, c): item for r, c, item in self.w.store.db.execute("SELECT row, col, item_id FROM rewards WHERE capture_id=?", (cid,))}
        got.update({(r, c): kind for r, c, kind, _, _ in excluded_list(out)})
        return got, cid

    def close(self):
        self.w.store.db.execute("UPDATE batches SET closed_at='2026-12-09 23:59:00'")
        self.w.store.db.commit()

    def open(self):
        self.w.store.db.execute("UPDATE batches SET closed_at=NULL")
        self.w.store.db.commit()

    def edit(self, call):
        """call(보상 줄 id를 찾는 함수). 묶음을 잠깐 닫고 고친다."""
        self.close()
        try:
            return call(lambda cid, *at: self.w.store.db.execute(
                "SELECT id FROM rewards WHERE capture_id=? AND row=? AND col=?", (cid, *at)).fetchone()[0])
        finally:
            self.open()


class Answers(Base):
    def test_answered_pictures_are_not_asked_again(self):
        got, cid = self.add(self.FIRST)
        self.assertEqual(got, {(0, 0): None, (0, 1): None, (0, 2): "b"})
        self.edit(lambda row: (self.ed.rewards_delete([row(cid, 0, 0)]), self.ed.reward_item(row(cid, 0, 1), "Currency", "c", 3)))
        got, cid = self.add({(1, 3): ("odd1", "5"), (1, 0): ("odd2", "28"), (0, 0): ("red", "3")})
        self.assertEqual(got, {(1, 3): remember.KIND, (1, 0): "c", (0, 0): "a"})
        count, known = self.w.store.db.execute("SELECT count, remembered FROM rewards WHERE item_id='c' ORDER BY id DESC").fetchone()
        self.assertEqual(count, 28)         # 개수는 읽은 것
        self.assertTrue(known)
        self.assertEqual(report.excluded_text({remember.KIND: 1}), "뺀 것 1: 답한 그림 1")

    def test_undone_and_changed_answers(self):
        _, cid = self.add(self.FIRST)
        done = self.edit(lambda row: self.ed.rewards_delete([row(cid, 0, 0)]))
        self.assertEqual(self.add({(0, 0): ("odd1", "")})[0], {(0, 0): remember.KIND})
        self.edit(lambda row: self.ed.undo(done["edit"]))
        self.assertEqual(self.add({(0, 0): ("odd1", "")})[0], {(0, 0): None})
        self.edit(lambda row: self.ed.reward_item(row(cid, 0, 0), "Currency", "c", 1))
        self.edit(lambda row: self.ed.reward_item(row(cid, 0, 0), "Currency", "a", 1))
        self.assertEqual(self.add({(0, 0): ("odd1", "")})[0], {(0, 0): "a"})        # 마지막 답

    def test_two_answers_for_one_picture_are_asked(self):
        _, one = self.add(self.FIRST)
        _, two = self.add(self.FIRST)
        self.edit(lambda row: (self.ed.reward_item(row(one, 0, 0), "Currency", "a", 1), self.ed.reward_delete(row(two, 0, 0))))
        self.assertEqual(self.add({(0, 0): ("odd1", "")})[0], {(0, 0): None})
        items = self.book().items()
        self.assertEqual([(i["kind"], i["clash"]) for i in items], [("out", True), ("item", True)])
        self.book().forget(items[0]["id"])
        self.assertEqual([i["clash"] for i in self.book().items()], [False])
        self.assertEqual(self.add({(0, 0): ("odd1", "")})[0], {(0, 0): "a"})

    def test_undo_right_after_forgetting(self):
        _, one = self.add(self.FIRST)
        _, two = self.add(self.FIRST)
        self.edit(lambda row: (self.ed.reward_item(row(one, 0, 0), "Currency", "a", 1), self.ed.reward_delete(row(two, 0, 0))))
        rows = lambda: self.w.store.db.execute("SELECT * FROM answers ORDER BY id").fetchall()
        book = self.book()
        out, item = book.items()
        self.assertEqual((out["clash_with"], item["clash_with"]), (item["id"], out["id"]))
        was = rows()
        self.assertFalse(book.restore(out["id"]))               # 지운 적이 없다
        self.assertTrue(book.forget(out["id"]))
        self.assertNotEqual(rows(), was)
        self.assertFalse(book.restore(item["id"]))              # 방금 지운 것만
        self.assertTrue(book.restore(out["id"]))
        self.assertEqual(rows(), was)                           # 엇갈림 표시까지 그대로
        self.assertFalse(book.restore(out["id"]))
        book.forget(out["id"])
        _, three = self.add({(0, 0): ("odd2", "")})
        self.edit(lambda row: self.ed.reward_delete(row(three, 0, 0)))
        book.items()
        self.assertFalse(book.restore(out["id"]))               # 그 사이 새로 답했으면 엇갈림을 알 수 없어 되돌리지 않는다

    def test_correcting_a_remembered_cell_counts_as_an_answer(self):
        _, one = self.add(self.FIRST)
        self.edit(lambda row: self.ed.reward_item(row(one, 0, 0), "Currency", "a", 1))
        got, two = self.add({(0, 0): ("odd1", "")})
        self.assertEqual(got, {(0, 0): "a"})
        self.edit(lambda row: self.ed.reward_delete(row(two, 0, 0)))
        self.assertEqual(self.add({(0, 0): ("odd1", "")})[0], {(0, 0): None})       # 답이 엇갈려 묻는다

    def test_only_unknown_cells_teach_and_change(self):
        """알아본 칸을 지우거나 바꾼 것은 그림의 답이 아니다. 사용자가 정한 칸은 다시 분석해도 그대로다."""
        got, cid = self.add(self.FIRST)
        self.edit(lambda row: (self.ed.reward_delete(row(cid, 0, 2)), self.ed.reward_item(row(cid, 0, 0), "Currency", "c", 1)))
        self.assertEqual(self.add({(0, 2): ("green", "2")})[0], {(0, 2): "b"})
        self.assertEqual(len(self.book().items()), 1)
        self.edit(lambda row: self.ed.rewards_delete([row(cid, 0, 1)]))
        with redirect_stdout(io.StringIO()):
            M.analyze_captures(dict(CFG, league="Standard"), self.w.store, self.w.store.captures(only_new=False))
        self.assertEqual(self.w.store.db.execute("SELECT row, col, item_id, source, remembered FROM rewards WHERE capture_id=?", (cid,)).fetchall(),
                         [(0, 0, "c", "edited", None)])

    def test_misread_cell_without_a_count_thrown_away_is_an_answer(self):
        """아이템을 잘못 알고 개수를 몰라 묻던 칸을 치운 것도 답이다. 다만 아이콘을 알아본 칸에는 쓰지 않는다."""
        _, cid = self.add(self.FIRST)
        self.w.store.db.execute("UPDATE rewards SET item_id='c', category='Currency', count=NULL WHERE capture_id=? AND col=0", (cid,))
        self.w.store.db.execute("UPDATE rewards SET count=NULL WHERE capture_id=? AND col=2", (cid,))
        self.w.store.db.commit()
        self.edit(lambda row: self.ed.rewards_delete([row(cid, 0, 0), row(cid, 0, 2)]))
        self.assertEqual(self.add({(0, 0): ("odd1", ""), (0, 2): ("green", "")})[0], {(0, 0): remember.KIND, (0, 2): "b"})

    def test_value_right_after_a_capture_does_not_wait(self):
        """오버레이가 값을 기다리는 분석: 숫자 모양을 새로 고치지 않고, 답한 그림도 정해 둔 시간만큼만 최근 것부터 넣는다."""
        _, one = self.add(self.FIRST)
        _, two = self.add(self.FIRST)
        self.edit(lambda row: (self.ed.rewards_delete([row(one, 0, 0)]), self.ed.reward_item(row(two, 0, 1), "Currency", "c", 1)))
        self.w.run("22:00:00", "22:01:00", "MapB", 90)
        self.w.capture({(0, 0): ("odd1", "")}, "2026-12-09 22:01:30")
        cid, = self.w.store.db.execute("SELECT MAX(id) FROM captures").fetchone()
        learned = lambda: [r[0] for r in self.w.store.db.execute("SELECT kind FROM answers ORDER BY id")]
        ask = lambda: M.analyze_capture(dict(CFG, league="Standard"), cid)
        with mock.patch.object(M, "refresh_marks", side_effect=AssertionError("여기서 하지 않는다")), redirect_stdout(io.StringIO()):
            with mock.patch.object(M, "QUICK_SECONDS", -1):
                ask()
            self.assertEqual(learned(), [])
            self.w.store.db.execute("UPDATE captures SET analyzed_at=NULL WHERE id=?", (cid,))
            self.w.store.db.commit()
            ask()
        self.assertEqual(learned(), ["item", "out"])
        self.assertIn(remember.KIND, self.w.store.db.execute("SELECT excluded FROM captures WHERE id=?", (cid,)).fetchone()[0])

    def test_latest_answers_come_first_when_time_is_short(self):
        _, one = self.add(self.FIRST)
        _, two = self.add(self.FIRST)
        self.edit(lambda row: (self.ed.rewards_delete([row(two, 0, 0)]), self.ed.reward_item(row(one, 0, 1), "Currency", "c", 1)))
        left = iter((False, True))
        icons = remember.icons_of(self.w.data.names_by_icon())
        self.assertEqual(remember.sync(self.w.store.db, M.image_dir(), P, QUIET, icons, lambda: next(left)), 1)
        self.assertEqual(self.w.store.db.execute("SELECT capture_id FROM answers").fetchall(), [(one,)])

    def test_forgotten_until_answered_again(self):
        _, one = self.add(self.FIRST)
        _, two = self.add(self.FIRST)
        self.edit(lambda row: self.ed.rewards_delete([row(one, 0, 0), row(two, 0, 0)]))
        item, = self.book().items()
        self.assertEqual((item["cells"], item["clash"]), (2, False))
        self.assertTrue(self.book().forget(item["id"]))
        self.assertFalse(self.book().forget(item["id"]))
        self.assertEqual(self.book().items(), [])
        got, three = self.add({(0, 0): ("odd1", "")})
        self.assertEqual(got, {(0, 0): None})
        self.edit(lambda row: self.ed.rewards_delete([row(three, 0, 0)]))
        self.assertEqual(self.add({(0, 0): ("odd1", "")})[0], {(0, 0): remember.KIND})

    def test_forgotten_stays_forgotten_when_its_first_answer_is_undone(self):
        """대표 답(그림을 가진 줄)을 되돌려도, 같은 그림으로 묶인 다른 답은 지운 채로 있다."""
        _, one = self.add(self.FIRST)
        _, two = self.add(self.FIRST)
        self.edit(lambda row: self.ed.rewards_delete([row(one, 0, 0)]))
        done = self.edit(lambda row: self.ed.rewards_delete([row(two, 0, 0)]))
        item, = self.book().items()
        rows = lambda: self.w.store.db.execute("SELECT capture_id, same_as, forgotten_at FROM answers ORDER BY id").fetchall()
        self.assertEqual(rows(), [(two, None, None), (one, item["id"], None)])      # 최근 답이 대표다
        self.assertTrue(self.book().forget(item["id"]))
        self.assertEqual(self.add({(0, 0): ("odd1", "")})[0], {(0, 0): None})
        self.edit(lambda row: self.ed.undo(done["edit"]))
        got, three = self.add({(0, 0): ("odd1", "")})
        self.assertEqual(got, {(0, 0): None})
        self.assertEqual(rows(), [(one, None, QUIET)])
        self.assertEqual(self.book().items(), [])
        self.edit(lambda row: self.ed.rewards_delete([row(three, 0, 0)]))           # 다시 답하면 다시 쓴다
        self.assertEqual(self.add({(0, 0): ("odd1", "")})[0], {(0, 0): remember.KIND})

    def test_picture_passes_to_the_next_answer_when_the_first_is_undone(self):
        """지우지 않은 그림: 대표 답을 되돌려도 남은 답으로 이어 쓰고, 엇갈린 답의 표시와 묶인 수도 이어진다."""
        cids = [self.add(self.FIRST)[1] for _ in range(4)]
        self.edit(lambda row: self.ed.reward_item(row(cids[3], 0, 0), "Currency", "a", 1))
        self.edit(lambda row: self.ed.rewards_delete([row(cids[0], 0, 0), row(cids[1], 0, 0)]))
        done = self.edit(lambda row: self.ed.rewards_delete([row(cids[2], 0, 0)]))
        view = lambda: [(i["kind"], i["cells"], i["clash"]) for i in self.book().items()]
        self.assertEqual(view(), [("out", 3, True), ("item", 1, True)])
        os.remove(os.path.join(M.image_dir(), self.w.store.db.execute("SELECT image FROM captures WHERE id=?", (cids[0],)).fetchone()[0]))
        self.edit(lambda row: self.ed.undo(done["edit"]))
        self.assertEqual(view(), [("out", 2, True), ("item", 1, True)])
        self.assertTrue(all(self.book().image(i["id"]) for i in self.book().items()))
        out = next(i for i in self.book().items() if i["kind"] == "out")
        self.book().forget(out["id"])
        self.assertEqual(view(), [("item", 1, False)])
        self.assertEqual(self.add({(0, 0): ("odd1", "")})[0], {(0, 0): "a"})

    def test_item_not_in_the_price_list_now_is_asked(self):
        """지금 시세 항목에 없는 아이템은 기억이 있어도 적지 않는다(요구사항 5). 기억은 남아 이름표에 돌아오면 다시 쓴다."""
        _, cid = self.add(self.FIRST)
        self.edit(lambda row: (self.ed.reward_item(row(cid, 0, 0), "Currency", "c", 1), self.ed.rewards_delete([row(cid, 0, 1)])))
        shot = {(0, 0): ("odd1", "5"), (0, 1): ("odd2", "")}
        self.assertEqual(self.add(shot)[0], {(0, 0): "c", (0, 1): remember.KIND})
        items = self.w.data.items()
        self.w.write("gamedata/items.json", [i for i in items if i["id"] != "c"])
        self.assertEqual(self.add(shot)[0], {(0, 0): None, (0, 1): remember.KIND})      # '보상 아님'은 이름표와 상관없다
        self.w.write("gamedata/items.json", [dict(i, icon="") if i["id"] == "c" else i for i in items])
        self.assertEqual(self.add(shot)[0], {(0, 0): "c", (0, 1): remember.KIND})       # 아이콘이 없어도 시세 항목이다
        self.w.write("gamedata/items.json", items)
        self.assertEqual(self.add(shot)[0], {(0, 0): "c", (0, 1): remember.KIND})

    def test_picture_of_a_retaken_capture_is_not_the_answered_one(self):
        _, cid = self.add(self.FIRST)
        self.edit(lambda row: self.ed.rewards_delete([row(cid, 0, 0)]))
        self.w.store.db.execute("UPDATE captures SET taken_at='2026-12-11 00:00:00' WHERE id=?", (cid,))
        self.w.store.db.commit()
        self.assertEqual(self.book().items(), [])

    def test_missing_image_and_faint_picture_teach_nothing(self):
        _, one = self.add({(0, 0): ("odd1", ""), (0, 1): ("odd2", "")})
        self.edit(lambda row: self.ed.rewards_delete([row(one, 0, 0)]))
        image, = self.w.store.db.execute("SELECT image FROM captures WHERE id=?", (one,)).fetchone()
        os.remove(os.path.join(M.image_dir(), image))
        self.assertEqual(self.book().items(), [])

    def test_off_and_unchecked_sizes(self):
        _, cid = self.add(self.FIRST)
        self.edit(lambda row: self.ed.rewards_delete([row(cid, 0, 0)]))
        self.assertEqual(self.add({(0, 0): ("odd1", "")}, remember={"enabled": False})[0], {(0, 0): None})
        far = dict(CFG["marks_learn"], checked_cells=[100])
        self.assertEqual(self.add({(0, 0): ("odd1", "")}, marks_learn=far)[0], {(0, 0): None})

    def test_twin_price_icon_is_asked(self):
        """그만큼 닮은 다른 시세 아이콘이 있으면 답한 아이템으로 적지 않는다."""
        blank = remember.icon_blocks
        rows = TV.screen({(0, 0): "red"})
        names = {n: [{"id": n, "category": "Currency", "ko": n}] for n in ("red", "green", "split")}
        matcher = TV.matcher(names=tuple(names))
        entry = {"id": 1, "kind": remember.ITEM, "item_id": "red", "category": "Currency", "name": "red",
                 "blocks": remember.picture(remember.crop(rows, 0, 0, CELL), CELL)}
        match = mock.Mock(best="red", score=20, shift=(0, 0))
        find = lambda: remember.Memory([entry], P, names).find(rows, 0, 0, CELL, match, matcher)
        self.assertIs(find(), entry)
        with mock.patch.object(remember, "icon_blocks", lambda m, key, *a: blank(m, "red", *a)):
            self.assertIsNone(find())

    def book(self):
        return remember.Book(self.w.store.db, M.image_dir(), P, lambda: QUIET, self.w.data.names_by_icon)

    def test_picture_for_the_screen(self):
        _, cid = self.add(self.FIRST)
        self.edit(lambda row: self.ed.rewards_delete([row(cid, 0, 1)]))
        item, = self.book().items()
        path = os.path.join(self.w.root, "cell.png")
        with open(path, "wb") as f:
            f.write(self.book().image(item["id"]))
        w, h, rows = read_png(path)
        self.assertEqual((w, h), (CELL, CELL))
        image, = self.w.store.db.execute("SELECT image FROM captures WHERE id=?", (cid,)).fetchone()
        _, _, shot = read_png(os.path.join(M.image_dir(), image))
        self.assertTrue(any(rows[20] in line for line in shot))
        self.assertIsNone(self.book().image(99))


class Fake:
    def __init__(self):
        self.left = {3: b"\x89PNG"}

    def items(self):
        return [{"id": i} for i in self.left]

    def image(self, i):
        return self.left.get(i)

    def forget(self, i):
        return self.left.pop(i, None) is not None

    def restore(self, i):
        if i != 3 or i in self.left:
            return False
        self.left[i] = b"\x89PNG"
        return True


class Served(ServerBase):
    def test_list_picture_and_forget(self):
        self.assertEqual(self.get("/api/answers"), (200, {"items": []}))
        self.assertEqual(self.get("/api/answers/3/image")[0], 404)
        self.server.answers = Fake()
        self.assertEqual(self.get("/api/answers"), (200, {"items": [{"id": 3}]}))
        self.assertEqual(self.get("/api/answers/3/image"), (200, b"\x89PNG"))
        ok = {"Origin": f"http://{self.host}", "X-Tracker-Token": self.server.token}
        post = lambda body, headers=ok: self.request("POST", "/api/answers/forget", body, headers)[0]
        self.assertEqual(post({"id": 3}, {}), 403)
        self.assertEqual([post({"id": v}) for v in ("3", None, 0, True)], [400] * 4)
        self.assertEqual([post({"id": 3}), post({"id": 3})], [200, 409])
        back = lambda body, headers=ok: self.request("POST", "/api/answers/restore", body, headers)[0]
        self.assertEqual([back({"id": 3}, {}), back({"id": "3"}), back({"id": 4}), back({"id": 3})], [403, 400, 409, 200])


class Names(unittest.TestCase):
    def test_every_screen_calls_it_the_same(self):
        name = report.KIND_LABELS[remember.KIND]
        self.assertEqual(dict(value_view.KINDS)[remember.KIND], name)
        with open(os.path.join(TW.ROOT, "web", "app.js"), encoding="utf-8") as f:
            self.assertIn(f'remembered: "{name}"', f.read())


if __name__ == "__main__":
    unittest.main()
