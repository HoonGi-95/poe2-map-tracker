"""이 PC의 캡처로 글자 기준 모양 만들기(tracker/marks_learn.py, marks_files.py)와 [숫자 알려 주기] 화면의 서버 쪽.

가짜 캡처는 시험용으로 그린 글자 모양(made_glyphs.MADE)으로 찍는다(시험의 Canvas와 같은 방식). 사용자의 캡처·스크린샷은 쓰지
않는다. 게임 화면에서 뽑은 기준 모양 파일이 있는 PC에서는 만들기 시험을 그 모양으로도 돈다(이름이 GameGlyphs로 끝나는 시험).
데이터 폴더는 시험마다 임시 폴더(POE2_TRACKER_DATA)."""
import json
import os
import random
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

from tracker import inventory, marks_files, marks_learn as ml, paths
from tracker.marks import MarkReader, NoGlyphs, crisp_height
from tracker.grid import Grid
from tracker.png import write_png

import noisy_fixture
from made_glyphs import MADE, NO_REAL, REAL
from test_editserver import ServerBase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
    CFG = json.load(f)

CELL = 53
CRISP = crisp_height(CFG, CELL)     # 확인한 칸 크기에서 또렷한 픽셀만 볼 때의 획 높이
NAVY = (8, 10, 40)
WHITE = (240, 240, 236)
BLACK = (0, 0, 0)
MARGIN = 8
LETTERS = MADE             # 지금 찍는 글자 모양. *GameGlyphs 시험만 바꾼다


class Picture:
    """가짜 캡처 한 장: cols x rows 칸(칸 간격 53, 둘레 8픽셀). 칸마다 개수와 등급 표시를 그린다."""

    def __init__(self, cols, rows, fill=(20, 18, 14)):
        self.cols, self.rows = cols, rows
        self.w, self.h = 2 * MARGIN + cols * CELL, 2 * MARGIN + rows * CELL
        self.px = [[fill] * self.w for _ in range(self.h)]

    def origin(self, col, row):
        return MARGIN + col * CELL, MARGIN + row * CELL

    def rect(self, x0, y0, x1, y1, color):
        for y in range(y0, y1):
            for x in range(x0, x1):
                self.px[y][x] = color

    def glyph(self, name, x, y):
        for dy, line in enumerate(LETTERS.glyphs[name]):
            for dx, c in enumerate(line):
                if c == "#":
                    self.px[y + dy][x + dx] = WHITE
                elif c == ".":
                    self.px[y + dy][x + dx] = BLACK

    def item(self, col, row, count="", mark="", icon=(60, 110, 200), overlap=None):
        overlap = LETTERS.overlap if overlap is None else overlap
        cx, cy = self.origin(col, row)
        self.rect(cx + 1, cy + 1, cx + CELL - 1, cy + CELL - 1, NAVY)
        self.rect(cx + 14, cy + 25, cx + 40, cy + 40, icon)      # 아이콘(글자에 닿지 않게)
        x = cx + 4
        for ch in count:                    # 이웃한 글자 상자는 overlap픽셀 겹친다(test_marks.Canvas와 같다)
            self.glyph(ch, x, cy + 4)
            x += len(LETTERS.glyphs[ch][0]) - overlap
        right = cx + 48
        for ch in reversed(mark):           # 오른쪽 아래, 이웃 글자 상자는 1픽셀 겹친다
            g = LETTERS.glyphs[ch]
            right -= len(g[0])
            self.glyph(ch, right, cy + 46 - len(g))
            right += 1
        return self

    def rows_rgba(self):
        return [b"".join(bytes(c + (255,)) for c in line) for line in self.px]

    def grid(self):
        return {"x": MARGIN, "y": MARGIN, "pitch": float(CELL), "cols": self.cols, "rows": self.rows, "left": 0, "top": 0}

    def save(self, path):
        write_png(path, self.w, self.h, self.rows_rgba())


# 캡처 둘: 첫째에 답하고 둘째로 확인한다. 첫째에 0~9와 I, V, X가 모두 든다
FIRST = [("1", ""), ("20", "II"), ("34", ""), ("5", "III"), ("67", ""), ("89", "XVII"), ("1000", ""), ("12", "IX"),
         ("7", ""), ("3", "")]
SECOND = [("4", ""), ("98", "II"), ("250", ""), ("6", "XIX"), ("13", "III"), ("2", ""), ("77", ""), ("410", "XV")]


def paint(cells, cols=5):
    rows = (len(cells) + cols - 1) // cols
    pic = Picture(cols, rows)
    for i, (count, mark) in enumerate(cells):
        pic.item(i % cols, i // cols, count, mark)
    return pic


def answers_for(cid, cells, cols=5):
    return [{"capture_id": cid, "row": i // cols, "col": i % cols, "count": c} for i, (c, _) in enumerate(cells)]


class GameGlyphs:
    """게임 화면에서 뽑은 기준 모양으로 같은 시험을 한 번 더."""

    def setUp(self):
        global LETTERS
        LETTERS = REAL
        self.addCleanup(self.back)
        super().setUp()

    @staticmethod
    def back():
        global LETTERS
        LETTERS = MADE


class TempData(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.dict(os.environ, {paths.ENV: self.tmp})
        patcher.start()
        self.addCleanup(patcher.stop)


class Learning(unittest.TestCase):
    """칸을 자르고 기준 모양을 만들어 다른 칸을 읽는다(서버·파일 없이)."""

    def setUp(self):
        self.lay = ml.layouts(CFG, CELL)

    def build(self, pic, cells):
        rows = pic.rows_rgba()
        items = []
        for i, (count, mark) in enumerate(cells):
            cx, cy = pic.origin(i % pic.cols, i // pic.cols)
            items += [(i, rows, cx, cy, name, text) for name, text in (("count", count), ("mark", mark)) if text]
        cuts, bad = ml.cut_all(items, self.lay)
        self.assertEqual(bad, [])
        return ml.build(CELL, cuts, self.lay, "now")

    def test_learned_shapes_read_other_cells(self):
        profile, problems = self.build(paint(FIRST), FIRST)
        self.assertEqual(problems, [])
        self.assertEqual(sorted(profile["count"]["glyphs"]), list("0123456789"))
        self.assertEqual(sorted(profile["mark"]["glyphs"]), ["I", "V", "X"])
        reader = MarkReader(profile, CELL)
        pic = paint(SECOND)
        rows = pic.rows_rgba()
        for i, (count, mark) in enumerate(SECOND):
            with self.subTest(count=count, mark=mark):
                got = reader.read(rows, *pic.origin(i % 5, i // 5))
                self.assertEqual((got.count, got.mark), (int(count), mark))

    def test_learned_shapes_match_the_original_strokes(self):
        profile, _ = self.build(paint(FIRST), FIRST)
        for line in ("count", "mark"):
            for ch, rows in profile[line]["glyphs"].items():
                orig, new = ml._template_shape(LETTERS.glyphs[ch]), ml._template_shape(rows)
                inter = len(orig[2] & new[2])
                with self.subTest(ch=ch):      # 획 상자의 왼쪽 위를 맞춰 겹친 비율(이웃 글자가 덮은 1~2픽셀은 빠질 수 있다)
                    self.assertGreaterEqual(inter / len(orig[2] | new[2]), 0.9)

    def test_touching_digits_are_split(self):
        pic = Picture(1, 1).item(0, 0, "11", overlap=2)      # 획끼리 닿는다
        cut = ml.cut_cell(pic.rows_rgba(), MARGIN, MARGIN, self.lay["count"], "11")
        self.assertEqual(cut.why, "")
        self.assertEqual([s[0] for s in cut.samples], ["1", "1"])

    def test_answer_with_wrong_length_is_not_used(self):
        pic = Picture(1, 1).item(0, 0, "34")
        cut = ml.cut_cell(pic.rows_rgba(), MARGIN, MARGIN, self.lay["count"], "3")
        self.assertIn("맞추지 못했습니다", cut.why)

    def test_no_glyph_in_the_area_is_not_used(self):
        pic = Picture(1, 1).item(0, 0, "")
        cut = ml.cut_cell(pic.rows_rgba(), MARGIN, MARGIN, self.lay["count"], "5")
        self.assertIn("찾지 못했습니다", cut.why)

    def test_swapped_answers_are_caught(self):
        # 사용자가 3과 8을 바꿔 적었다: 같은 글자의 견본끼리 어긋나거나 두 글자가 같아져 만들지 않는다
        cells = FIRST + [("8", ""), ("3", "")]
        pic = paint(cells)
        cuts = {"count": [], "mark": []}
        for i, (count, _) in enumerate(cells):
            text = {"8": "3", "3": "8"}.get(count, count) if i >= len(FIRST) else count
            cx, cy = pic.origin(i % 5, i // 5)
            cut = ml.cut_cell(pic.rows_rgba(), cx, cy, self.lay["count"], text)
            if not cut.why:
                cuts["count"].append(cut)
        _, problems = ml.build(CELL, cuts, self.lay, "now")
        self.assertTrue({p["letters"] for p in problems} & {"3", "8", "38"}, problems)

    def test_shapes_group_same_digits(self):
        shapes = ml.Shapes()
        pic = paint([("3", ""), ("8", ""), ("3", ""), ("13", "")])
        rows = pic.rows_rgba()
        ids = []
        for i in range(4):
            f = ml.find_line(rows, *pic.origin(i, 0), self.lay["count"])
            ids.append([shapes.add(ml.shape_of(u)) for u in f.units])
        self.assertEqual(ids[0], ids[2])            # 3과 3은 같은 모양
        self.assertNotEqual(ids[0], ids[1])         # 3과 8은 다른 모양
        self.assertEqual(ids[3][1], ids[0][0])


class IncompleteProfiles(unittest.TestCase):
    """이 PC에서 만든 기준 모양에 글자가 빠졌으면 틀리게 읽지 않고 모름으로 둔다."""

    def profile_without(self, count_letters, mark_letters):
        p = json.loads(json.dumps(LETTERS.profile))
        for ch in count_letters:
            del p["count"]["glyphs"][ch]
        for ch in mark_letters:
            del p["mark"]["glyphs"][ch]
        return p

    def test_missing_digits_are_never_misread(self):
        """핵심 안전 조건: 익히지 않은 숫자가 하나라도 든 칸은 반드시 모름. 아는 숫자만 든 칸은 맞거나 모름."""
        texts = [str(n) for n in range(1, 40)] + ["58", "83", "80", "69", "96", "77", "103", "380", "1000", "8888"]
        pic = Picture(8, (len(texts) + 8) // 8)
        for i, text in enumerate(texts):
            pic.item(i % 8, i // 8, text)
        pic.item(len(texts) % 8, len(texts) // 8, "")       # 숫자 없는 칸
        rows = pic.rows_rgba()
        for missing in ("0", "1", "3", "7", "8", "38", "69", "0789", "02468", "123456789"):
            reader = MarkReader(self.profile_without(missing, ""), CELL)
            right = 0
            for i, text in enumerate(texts):
                got = reader.count(rows, *pic.origin(i % 8, i // 8))
                with self.subTest(missing=missing, text=text):
                    self.assertIn(got, (None,) if set(text) & set(missing) else (None, int(text)))
                right += got is not None
            if len(missing) == 1:
                self.assertGreater(right, 15, missing)      # 다 모름으로 두는 것은 아니다
            self.assertIn(reader.count(rows, *pic.origin(len(texts) % 8, len(texts) // 8)), (None, 1))

    def busy(self, texts, seed=3, black=0, tint=0, marks=()):
        """실제 캡처에서 본 성질을 흉내 낸 칸들: 아이콘이 칸을 채우고, 숫자 바로 옆까지 어두운 그늘과 색이 있는 밝은 무늬가
        온다. 글자만 무채색이고 테두리만 아주 검다. black: 테두리의 밝기, tint: 글자 획의 색 치우침."""
        rng = random.Random(seed)
        pic = Picture(8, (len(texts) + 7) // 8)
        for i, text in enumerate(texts):
            cx, cy = pic.origin(i % 8, i // 8)
            for y in range(1, CELL - 1):
                for x in range(1, CELL - 1):
                    light = rng.random() < 0.45
                    v = rng.randrange(120, 200) if light else rng.randrange(12, 50)
                    pic.px[cy + y][cx + x] = (v, max(0, v - 30), max(0, v - 60 if light else v - 9))
            before = [list(r) for r in pic.px]
            x = cx + 4
            for ch in text:
                pic.glyph(ch, x, cy + 4)
                x += len(LETTERS.glyphs[ch][0]) - LETTERS.overlap
            if marks:
                right = cx + 48
                for ch in reversed(marks[i]):
                    right -= len(LETTERS.glyphs[ch][0])
                    pic.glyph(ch, right, cy + 46 - len(LETTERS.glyphs[ch]))
                    right += 1
            ink = {(x, y) for y, row in enumerate(pic.px) for x, c in enumerate(row) if c == WHITE and before[y][x] != WHITE}
            edge = {(x + dx, y + dy) for x, y in ink for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))} - ink
            for y, row in enumerate(pic.px):
                for x, c in enumerate(row):
                    if (x, y) in ink:
                        row[x] = (WHITE[0], WHITE[1] - tint, WHITE[2] - tint)
                    elif (x, y) in edge or c != before[y][x]:       # 게임은 획을 빈틈없이 두른다
                        row[x] = (black,) * 3
        return pic

    def test_known_digits_are_read_over_a_busy_icon(self):
        """빠진 숫자가 있어도 아는 숫자는 요란한 아이콘 위에서 읽는다. 빠진 숫자가 든 칸은 여기서도 모름이다."""
        texts = ["1", "2", "4", "5", "10", "12", "20", "41", "54", "106", "250", "1000", "3", "8", "13", "38", "81", "308", "1", "1"]
        for seed in (1, 2, 3):
            pic = self.busy(texts, seed)
            rows = pic.rows_rgba()
            reader = MarkReader(self.profile_without("38", ""), CELL, CRISP)
            got = [reader.count(rows, *pic.origin(i % 8, i // 8)) for i in range(len(texts))]
            for text, n in zip(texts, got):
                with self.subTest(seed=seed, text=text):
                    self.assertIn(n, (None,) if set(text) & set("38") else (None, int(text)))
            self.assertGreaterEqual(sum(n is not None for n in got), 12, got)       # 아는 숫자만 든 칸은 14칸

    def test_blurred_text_is_judged_the_old_way(self):
        """테두리가 아주 검지 않거나 글자에 색이 도는 화면: 또렷한 픽셀로 가리지 못하므로 전과 같이 의심하고, 틀리지 않는다."""
        texts = ["1", "2", "10", "38", "8", "13", "250", "3"]
        for black, tint in ((30, 0), (0, 12), (30, 12)):
            pic = self.busy(texts, black=black, tint=tint)
            reader = MarkReader(self.profile_without("38", ""), CELL, CRISP)
            for i, text in enumerate(texts):
                with self.subTest(black=black, tint=tint, text=text):
                    self.assertIsNone(reader.count_line.crisp(pic.rows_rgba(), *pic.origin(i, 0)))
                    self.assertIn(reader.count(pic.rows_rgba(), *pic.origin(i, 0)), (None,) if set(text) & set("38") else (None, int(text)))

    def test_no_grade_over_a_busy_icon_is_sure(self):
        """개수가 또렷하면 등급이 없는 칸을 아이콘의 무늬 때문에 모름으로 두지 않는다. 있는 등급은 그대로 읽는다."""
        marks = ["", "II", "", "III", "", "", "II", ""]
        reader = MarkReader(self.profile_without("", "IVX"), CELL, CRISP)
        for seed in (1, 2, 3):
            pic = self.busy(["5"] * 8, seed, marks=marks)
            got = [reader.mark(pic.rows_rgba(), *pic.origin(i, 0)) for i in range(8)]
            self.assertEqual(got, marks)

    def test_grade_touching_a_pale_picture_is_never_misread(self):
        """등급 글자가 뒤의 밝은 무채색 그림과 모서리로만 닿아도 낮은 등급이나 '표시 없음'으로 읽지 않는다(모름은 된다)."""
        reader = MarkReader(self.profile_without("", "IVX"), CELL, CRISP)
        right = 0
        for radius in ((10, 8), (16, 12), (22, 16)):
            for seed in (1, 2):
                rng = random.Random(seed)
                marks = [rng.choice(("", "II", "III", "V", "X")) for _ in range(24)]
                pic = Picture(8, 3)
                edge, ink = set(), set()
                for i, mark in enumerate(marks):
                    cx, cy = pic.origin(i % 8, i // 8)
                    bx, by = cx + 34 + rng.randrange(-4, 5), cy + 38 + rng.randrange(-4, 5)
                    for y in range(cy + 1, cy + CELL - 1):
                        for x in range(cx + 1, cx + CELL - 1):
                            pale = ((x - bx) / radius[0]) ** 2 + ((y - by) / radius[1]) ** 2 < 1
                            v = rng.randrange(160, 181)
                            pic.px[y][x] = tuple(v + rng.randrange(9) for _ in range(3)) if pale else (2, 2, 29)
                    at = [("5", cx + 4, cy + 4)]
                    right_end = cx + 48
                    for ch in reversed(mark):
                        right_end -= len(LETTERS.glyphs[ch][0])
                        at.append((ch, right_end, cy + 46 - len(LETTERS.glyphs[ch])))
                        right_end += 1
                    ink |= {(x + dx, y + dy) for ch, x, y in at for dy, line in enumerate(LETTERS.glyphs[ch])
                            for dx, c in enumerate(line) if c == "#"}
                edge = {(x + dx, y + dy) for x, y in ink for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))} - ink
                for some, color in ((edge, (0, 0, 0)), (ink, WHITE)):       # 대각선 이웃으로는 그림이 비친다
                    for x, y in some:
                        pic.px[y][x] = color
                rows = pic.rows_rgba()
                for i, mark in enumerate(marks):
                    got = reader.mark(rows, *pic.origin(i % 8, i // 8))
                    with self.subTest(radius=radius, seed=seed, i=i, mark=mark):
                        self.assertIn(got, (None, mark))
                    right += got == mark
        self.assertGreater(right, 70)       # 144칸을 다 모름으로 두는 것은 아니다

    def test_unchecked_cell_size_is_judged_the_old_way(self):
        """실제 화면으로 확인하지 않은 칸 크기에서는 또렷한 픽셀로 의심을 줄이지 않는다(사용자 결정 2026-12-24)."""
        self.assertEqual([crisp_height(CFG, n) for n in (39, 70, 105)], [None] * 3)
        self.assertAlmostEqual(CRISP, 11)
        self.assertIsNotNone(crisp_height(CFG, 52))
        self.assertIsNone(ml.layouts(CFG, 70)["count"].crisp)
        pic = self.busy(["5"])
        self.assertIsNone(MarkReader(LETTERS.profile, CELL).count_line.crisp(pic.rows_rgba(), *pic.origin(0, 0)))

    def test_digits_are_learned_over_a_busy_icon(self):
        texts = [t for t, _ in FIRST] + ["2", "4", "6", "8", "9"]
        pic = self.busy(texts)
        items = [(i, pic.rows_rgba(), *pic.origin(i % 8, i // 8), "count", t) for i, t in enumerate(texts)]
        lay = ml.layouts(CFG, CELL)
        cuts, bad = ml.cut_all(items, lay)
        self.assertEqual(bad, [])
        profile, _ = ml.build(CELL, cuts, lay, "now")
        self.assertEqual(sorted(profile["count"]["glyphs"]), list("0123456789"))

    def test_same_digits_that_touch_are_cut_evenly(self):
        """0끼리 닿은 것은 똑같이 나눈다(0의 가운데가 닿은 자리보다 이음이 적다)."""
        zero = {(x, y) for x in range(6) for y in range(11) if x in (0, 5) or y in (0, 10)}
        piece = ml.Piece(zero | {(x + 6, y) for x, y in zero} | {(x + 12, y) for x, y in zero})
        got = ml.split(ml.Found([piece], True, None), 3, ml.layouts(CFG, CELL)["count"], "000", {"1": 4})
        self.assertEqual([(p.x0, p.x1) for p in got], [(0, 5), (6, 11), (12, 17)])

    def test_no_digit_at_all_reads_nothing(self):
        reader = MarkReader(self.profile_without("0123456789", ""), CELL)
        pic = Picture(2, 1).item(0, 0, "7").item(1, 0, "")
        self.assertEqual([reader.count(pic.rows_rgba(), *pic.origin(c, 0)) for c in (0, 1)], [None, None])

    def test_grades_are_read_by_rule_without_learning(self):
        reader = MarkReader(self.profile_without("", "IVX"), CELL)
        marks = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XIV", "XV", "XVI", "XVIII", "XIX", "XX"]
        pic = Picture(6, 3)
        for i, mark in enumerate(marks):
            pic.item(i % 6, i // 6, "3", mark)
        rows = pic.rows_rgba()
        got = [reader.mark(rows, *pic.origin(i % 6, i // 6)) for i in range(len(marks))]
        self.assertEqual([(g, m) for g, m in zip(got, marks) if g not in (m, None)], [])        # 틀림 0
        self.assertGreaterEqual(sum(g is not None for g in got), 15)
        self.assertEqual(got[2:4], ["II", "III"])

    def test_original_profile_is_complete(self):
        reader = MarkReader(LETTERS.profile, CELL)
        self.assertTrue(reader.counts_complete)
        self.assertFalse(reader.careful or reader.by_rule)


@unittest.skipUnless(REAL, NO_REAL)
class LearningGameGlyphs(GameGlyphs, Learning):
    pass


@unittest.skipUnless(REAL, NO_REAL)
class IncompleteProfilesGameGlyphs(GameGlyphs, IncompleteProfiles):
    pass


class Files(TempData):
    def setUp(self):
        super().setUp()
        # 프로그램 폴더에 53px 기준 모양이 있는 PC(소스로 실행하는 개발 PC)를 흉내 낸다. 절대 경로면 ROOT에 붙지 않는다
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        self.program = os.path.join(folder, "marks-53px.json")
        ml.save(MADE.profile, self.program)
        self.cfg = dict(CFG, marks_path=self.program)

    def test_data_folder_first_then_program_file_within_one_pixel(self):
        cfg = {"marks_path": self.program}
        self.assertEqual(marks_files.for_cell(cfg, ROOT, 53), (self.program, "program"))
        self.assertEqual(marks_files.for_cell(cfg, ROOT, 54)[1], "program")
        self.assertEqual(marks_files.for_cell(cfg, ROOT, 71), (None, None))     # 1440p: 53px 파일은 쓰지 않는다
        ml.save({"cell": 71}, marks_files.data_file(71))
        ml.save({"cell": 53}, marks_files.data_file(53))
        self.assertEqual(marks_files.for_cell(cfg, ROOT, 71), (marks_files.data_file(71), "data"))
        self.assertEqual(marks_files.for_cell(cfg, ROOT, 53), (marks_files.data_file(53), "data"))
        self.assertEqual(marks_files.for_cell({"marks_path": "assets/none.json"}, ROOT, 40), (None, None))
        self.assertTrue(marks_files.data_file(53).startswith(self.tmp))

    def test_recognizer_waits_when_no_glyphs_for_that_cell(self):
        fake = mock.Mock()
        fake.exists.return_value = True
        fake.signatures.return_value = {}
        with mock.patch("tracker.gamedata.GameData", return_value=fake):
            with self.assertRaises(inventory.NotReady) as ctx:
                inventory.load_recognizer(dict(CFG, match={}), ROOT, mock.Mock(cell=71))
        self.assertIn("71px", str(ctx.exception))
        self.assertIn("[숫자 알려 주기]", str(ctx.exception))

    def test_setup_window_status_text(self):
        from tracker import __main__ as m
        cfg = dict(CFG, marks_path="assets/none.json")
        self.assertIn("아직 보상 개수를 읽지 못합니다", m.glyph_status_text(cfg))           # 기록도 없음(DB를 만들지 않는다)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "runs.sqlite")))
        self.assertIn("프로그램에 든 것", m.glyph_status_text(self.cfg))
        self.assertIn("숫자를 읽지 않고 분석", m.glyph_status_text(dict(cfg, analyze_without_marks=[53])))
        ml.save({"cell": 53}, marks_files.data_file(53))
        self.assertIn("숫자를 익혔습니다", m.glyph_status_text(cfg))

    def test_stats_defers_only_cells_without_glyphs(self):
        from tracker import __main__ as m
        caps = [(1, "a.png", {"pitch": 52.64}), (2, "b.png", {"pitch": 70.2}), (3, "c.png", {"pitch": 70.9})]
        ready, waiting, without = m.split_by_marks(self.cfg, caps)
        self.assertEqual(([c[0] for c in ready], waiting, without), ([1], {70: 1, 71: 1}, {}))

    def test_review_53_cells_without_glyphs_wait_unless_chosen(self):
        # 리뷰 #53의 재현: 소스 실행(53px 파일 있음)에서 52.64·53만 분석하고 70·71·35는 미룬다(기본).
        # 사용자가 그 칸 크기를 '모양 없이 분석'으로 고르면 미루지 않는다(사용자 결정 2026-12-11)
        from tracker import __main__ as m
        caps = [(i, f"{i}.png", {"pitch": p}) for i, p in enumerate((52.64, 53, 70.2, 71, 35.1), 1)]
        ready, waiting, without = m.split_by_marks(self.cfg, caps)
        self.assertEqual([c[0] for c in ready], [1, 2])
        self.assertEqual((waiting, without), ({70: 1, 71: 1, 35: 1}, {}))
        cfg = dict(self.cfg, analyze_without_marks=[71, 35])
        ready, waiting, without = m.split_by_marks(cfg, caps)
        self.assertEqual([c[0] for c in ready], [1, 2, 4, 5])
        self.assertEqual((waiting, without), ({70: 1}, {71: 1, 35: 1}))
        cfg = dict(self.cfg, analyze_without_marks=[53])       # 기준 모양이 있는 크기는 고른 것과 상관없이 모양으로 읽는다
        self.assertEqual(m.split_by_marks(cfg, caps[:2])[2], {})
        for bad in ("71", None, [True, "x", 5000]):        # 손으로 고친 설정의 잘못된 값은 무시한다
            self.assertEqual(marks_files.without_cells(dict(CFG, analyze_without_marks=bad)), set())

    def test_recognizer_without_glyphs_reads_items_but_never_counts(self):
        fake = mock.Mock()
        fake.exists.return_value = True
        fake.signatures.return_value = {}
        fake.names_by_icon.return_value = {}
        fake.excluded.return_value = {}
        cfg = dict(CFG, marks_path="assets/none.json", analyze_without_marks=[71])
        grid = mock.Mock(cell=71, pitch=71.0)
        with mock.patch("tracker.gamedata.GameData", return_value=fake):
            rec = inventory.load_recognizer(cfg, ROOT, grid, log=lambda _: None)
            with self.assertRaises(inventory.NotReady):       # 고르지 않은 크기는 여전히 미룬다
                inventory.load_recognizer(cfg, ROOT, mock.Mock(cell=40, pitch=40.0), log=lambda _: None)
        self.assertIsInstance(rec.reader, NoGlyphs)
        # 칸 둘: 아이템이 하나뿐인 아이콘(골라짐)과 등급으로 갈리는 아이콘(모름). 개수는 둘 다 모름(1개로 적지 않는다)
        orb = [{"id": "c", "en": "Chaos Orb", "ko": "카오스 오브", "category": "Currency"},
               {"id": "gc", "en": "Greater Chaos Orb", "ko": "상위 카오스 오브", "category": "Currency"}]
        one = [{"id": "d", "en": "Divine Orb", "ko": "신성한 오브", "category": "Currency"}]
        pic = Picture(2, 1).item(0, 0, "", "").item(1, 0, "", "II")      # 숫자 없는 칸(예전이면 1개로 읽힘)
        hits = [(0, 0, mock.Mock(key="div")), (0, 1, mock.Mock(key="chaos"))]
        with mock.patch("tracker.vision.scan", return_value=hits):
            cells = inventory.read_inventory(pic.rows_rgba(), Grid(MARGIN, MARGIN, CELL, 2, 1), None, rec.reader,
                                             {"div": one, "chaos": orb},
                                             CFG["item_marks"])
        self.assertEqual([(c.count, c.mark, c.item["id"] if c.item else None) for c in cells],
                         [(None, None, "d"), (None, None, None)])


def make_db(path, pictures, image_dir):
    """판과 캡처만 있는 기록(완료 판, 분석 전). pictures: [Picture]. 캡처 id는 1부터."""
    from tracker.store import Store
    store = Store(path, "Standard")
    db = store.db
    db.execute("INSERT INTO batches (league, started_at) VALUES ('Standard', '2026-12-11 10:00:00')")
    for i, pic in enumerate(pictures, 1):
        db.execute("INSERT INTO runs (batch_id, area, seed, level, started_at, seconds, deaths, status)"
                   " VALUES (1, 'MapX', ?, 80, ?, 60, 0, 'completed')", (i, f"2026-12-11 10:{i:02d}:00"))
        name = f"cap{i}.png"
        pic.save(os.path.join(image_dir, name))
        db.execute("INSERT INTO captures (run_id, taken_at, image, grid, occupied) VALUES (?, ?, ?, ?, 0)",
                   (i, f"2026-12-11 10:{i:02d}:30", name, json.dumps(pic.grid())))
    db.commit()
    return store


class DeskFlow(TempData):
    def setUp(self):
        super().setUp()
        self.images = os.path.join(self.tmp, "captures")
        os.makedirs(self.images)
        self.store = make_db(os.path.join(self.tmp, "runs.sqlite"), [paint(FIRST), paint(SECOND)], self.images)
        self.addCleanup(self.store.db.close)
        self.cfg = dict(CFG, marks_path="assets/none.json")     # 프로그램 폴더에 기준 모양이 없는 PC(실행 파일)
        self.desk = ml.Desk(self.store.db, self.cfg, ROOT, self.images, lambda: "2026-12-11 11:00:00",
                            capture_view=lambda c: {"id": c["id"]})

    def test_scan_make_save_and_delete(self):
        st = self.desk.status()
        self.assertEqual((st["missing"], st["waiting"]), ([53], 2))
        cells = self.desk.cells()
        self.assertEqual(cells["cell"], 53)
        self.assertEqual(cells["scanned"], 2)
        found = {(c["capture_id"], c["row"], c["col"]) for c in cells["cells"]}
        self.assertEqual(len(found), len(FIRST) + len(SECOND))      # 글자가 있는 칸만, 빈 칸은 없다
        self.assertNotIn("mark", cells["cells"][0])                 # 등급은 묻지 않는다
        for c in cells["cells"]:                                    # 테두리는 개수 자리에
            x0, y0, x1, y1 = c["box"]
            self.assertTrue(0 <= x0 < 8 and 0 <= y0 < 8 and x0 < x1 < 53 and y0 < y1 < 20, c)
        self.assertEqual(set(cells["captures"]), {"1", "2"})
        # 첫 캡처의 칸에 답한다(캡처 id는 최근 것이 먼저라 1이 FIRST)
        out = self.desk.make(53, answers_for(1, FIRST))
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["saved"])
        self.assertEqual(out["answered"]["wrong"], 0)
        self.assertEqual(out["answered"]["same"], len(FIRST))
        self.assertEqual((out["missing"], out["doubts"], out["dropped"], out["careful"]), ([], [], [], False))
        reads = {(c["row"], c["col"]): c["count"] for c in out["others"]["cells"] if c["capture_id"] == 2}
        self.assertEqual(reads, {(i // 5, i % 5): int(c) for i, (c, _) in enumerate(SECOND)})
        self.assertNotIn("profile", out)
        path = marks_files.data_file(53)
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["made"]["answers"][0]["count"], "1")
        self.assertEqual(self.desk.status()["missing"], [])
        again = self.desk.cells()
        self.assertEqual((again["answers"][1]["count"], again["learned"]), ("20", list("0123456789")))
        self.assertTrue(self.desk.delete(53))
        self.assertFalse(os.path.exists(path))
        self.assertFalse(self.desk.delete(53))

    def test_analyze_without_glyphs_setting(self):
        settings_path = os.path.join(self.tmp, "settings.json")
        st = self.desk.set_without(53, True)
        self.assertEqual((st["missing"], st["without"], st["pending"], st["waiting"]), ([], [53], 2, 0))
        self.assertTrue(st["cells"][0]["without"])
        with open(settings_path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["analyze_without_marks"], [53])      # 이 PC의 설정(다음 stats가 읽는다)
        self.assertEqual(self.desk.set_without(53, True)["without"], [53])      # 두 번 눌러도 하나
        st = self.desk.set_without(53, False)
        self.assertEqual((st["missing"], st["without"]), ([53], []))
        for bad in (("x", True), (53, "yes"), (5, True)):
            with self.assertRaises(ValueError):
                self.desk.set_without(*bad)
        # 글자 모양을 만들면 꺼진다: 그 뒤의 캡처는 만든 모양으로 읽는다
        self.desk.set_without(53, True)
        out = self.desk.make(53, answers_for(1, FIRST))
        self.assertTrue(out["saved"] and out["without_off"])
        with open(settings_path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["analyze_without_marks"], [])
        self.assertEqual(self.desk.status()["without"], [])
        with self.assertRaises(ValueError):          # 기준 모양이 있는 크기는 고를 수 없다
            self.desk.set_without(53, True)

    def test_unmeasured_cell_size_is_saved_but_read_carefully(self):
        # 글자 배치를 잰 크기가 53이 아니라고 치면(예: 1440p 칸) 확인이 덜 된 것을 사용자에게 떠넘기지 않고, 저장하되 더 의심하며 읽는다
        cfg = dict(self.cfg, marks_learn=dict(self.cfg["marks_learn"], checked_cells=[71]))
        desk = ml.Desk(self.store.db, cfg, ROOT, self.images, lambda: "2026-12-11 11:00:00")
        out = desk.make(53, answers_for(1, FIRST))      # 0~9가 한 번씩만 든 칸들: 절반에는 빠진 숫자가 있다
        self.assertEqual((out["saved"], out["careful"], out["missing"]), (True, True, []))
        with open(marks_files.data_file(53), encoding="utf-8") as f:
            self.assertTrue(MarkReader(json.load(f), 53).careful)
        for c in out["others"]["cells"]:
            self.assertIn(c["count"], (None, int(SECOND[c["row"] * 5 + c["col"]][0])))
        self.assertFalse(self.desk.make(53, answers_for(1, FIRST))["careful"])

    def test_missing_digits_are_saved_and_the_rest_learned_later(self):
        some = [a for a in answers_for(1, FIRST) if not set(a["count"]) & set("089")]
        out = self.desk.make(53, some)
        self.assertEqual((out["saved"], out["missing"], out["careful"]), (True, ["0", "8", "9"], True))
        reads = {(c["capture_id"], c["row"], c["col"]): c["count"] for c in out["others"]["cells"]}
        for cid, cells in ((1, FIRST), (2, SECOND)):
            for i, (text, _) in enumerate(cells):
                if (cid, i // 5, i % 5) in reads:
                    want = (None,) if set(text) & set("089") else (None, int(text))
                    self.assertIn(reads[cid, i // 5, i % 5], want, text)
        self.assertEqual(self.desk.cells()["learned"], list("1234567"))
        # 나중에 그 숫자가 든 칸만 와도 전에 익힌 숫자는 이어받는다. 화면은 전에 알려 준 칸도 함께 보낸다
        out = self.desk.make(53, [a for a in answers_for(1, FIRST) if set(a["count"]) & set("089")])
        self.assertTrue(out["saved"] and set("1234567") <= set(out["glyphs"]), out["missing"])
        out = self.desk.make(53, answers_for(1, FIRST))
        self.assertEqual((out["saved"], out["missing"]), (True, []))
        self.assertEqual(sorted(out["glyphs"]), list("0123456789"))
        out = self.desk.make(53, some, fresh=True)          # 처음부터 다시면 이어받지 않는다
        self.assertEqual(out["missing"], ["0", "8", "9"])

    def test_notice_when_unlearned_digits_show_up(self):
        self.desk.make(53, [a for a in answers_for(1, FIRST) if not set(a["count"]) & set("89")])
        self.assertIsNone(self.desk.status()["more"])           # 아직 캡처에서 보지 못했다
        with open(marks_files.data_file(53), encoding="utf-8") as f:
            reader = MarkReader(json.load(f), 53)
        pic, lay = paint(FIRST), ml.layouts(self.cfg, 53)["count"]
        rows = pic.rows_rgba()
        seen = [text for i, (text, _) in enumerate(FIRST) if ml.unlearned(rows, *pic.origin(i % 5, i // 5), lay, reader)]
        self.assertTrue(set(seen) <= {"89"}, seen)              # 아는 숫자만 든 칸은 부르지 않는다
        marks_files.note_more(53, [(2, 0, 1)])
        marks_files.note_more(53, [(2, 0, 1), (3, 1, 1)])
        self.assertEqual(marks_files.more_cells(53), [(2, 0, 1), (3, 1, 1)])
        self.assertEqual(self.desk.status()["more"], {"cell": 53, "digits": ["8", "9"]})
        self.desk.make(53, answers_for(1, FIRST))
        self.assertIsNone(self.desk.status()["more"])

    def test_a_typo_is_asked_once_and_never_learned(self):
        """잘못 친 칸만 되묻는다. 맞다고 우기면 그 숫자들은 익히지 않고(모름) 나머지로 저장한다: 막다른 길도 오독도 없다."""
        good = answers_for(1, FIRST) + answers_for(2, SECOND)
        answers = [dict(a) for a in good]
        answers[2]["count"] = "43"      # 34인 칸
        out = self.desk.make(53, answers)
        self.assertFalse(out["saved"])
        self.assertIn((0, 2, "43"), [(d["row"], d["col"], d["answer"]) for d in out["doubts"]])
        self.assertLessEqual(len(out["doubts"]), 3)
        self.assertFalse(os.path.exists(marks_files.data_file(53)))
        fixed = [dict(a, sure=True) if a["capture_id"] == 1 and (a["row"], a["col"]) == (0, 2) else a for a in good]
        self.assertEqual(self.desk.make(53, fixed)["dropped"], [])      # 고치면 다 익힌다
        out = self.desk.make(53, [dict(a, sure=True) for a in answers], fresh=True)
        self.assertEqual(out["doubts"], [])
        self.assertTrue(set("34") & set(out["dropped"]) or set("34") & set(out["missing"]) or out["answered"]["wrong"] == 0)
        if out["saved"]:
            with open(marks_files.data_file(53), encoding="utf-8") as f:
                reader = MarkReader(json.load(f), 53)
            for cells in (FIRST, SECOND):
                pic = paint(cells)
                for i, (text, _) in enumerate(cells):
                    self.assertIn(reader.count(pic.rows_rgba(), *pic.origin(i % 5, i // 5)), (None, int(text)))

    def test_a_confirmed_answer_is_not_asked_again_next_time(self):
        """되물었을 때 맞다고 한 답은 저장되어, 다시 열어 이어서 알려 줄 때 묻지 않는다."""
        answers = answers_for(1, FIRST) + answers_for(2, SECOND)
        answers[2]["count"] = "43"      # 34인 칸
        doubts = {(d["capture_id"], d["row"], d["col"]) for d in self.desk.make(53, answers)["doubts"]}
        self.assertIn((1, 0, 2), doubts)
        for a in answers:
            if (a["capture_id"], a["row"], a["col"]) in doubts:
                a["sure"] = True
        self.assertTrue(self.desk.make(53, answers)["saved"])
        kept = self.desk.cells()["answers"]
        self.assertEqual({(a["capture_id"], a["row"], a["col"]) for a in kept if a.get("sure")}, doubts)
        self.assertEqual(self.desk.make(53, kept)["doubts"], [])
        old = [{k: v for k, v in a.items() if k != "sure"} for a in kept]       # 표시가 없는 옛 파일의 답은 다시 확인한다
        self.assertIn((1, 0, 2), {(d["capture_id"], d["row"], d["col"]) for d in self.desk.make(53, old)["doubts"]})
        self.assertTrue(self.desk.make(53, answers_for(1, FIRST), fresh=True)["saved"])     # 처음부터 다시면 표시도 없다
        self.assertFalse([a for a in self.desk.cells()["answers"] if a.get("sure")])

    def test_a_missing_digit_is_asked_even_when_that_digit_is_unknown(self):
        """그 숫자가 든 유일한 칸을 잘못 쳐도 되묻는다: 모양은 몰라도 보이는 숫자의 수가 다르다."""
        cells = [("547", ""), ("20", ""), ("34", ""), ("5", ""), ("4", "")]
        for typed in ("54", "47", "5547"):
            with self.subTest(typed=typed):
                pic = paint(cells)
                pic.save(os.path.join(self.images, "cap1.png"))
                answers = answers_for(1, cells)
                answers[0]["count"] = typed
                out = self.desk.make(53, answers, fresh=True)
                self.assertFalse(out["saved"])
                asked, = [d for d in out["doubts"] if d["col"] == 0 and d["row"] == 0]
                self.assertEqual((asked["answer"], asked["seen"]), (typed, 3))
                if typed == "54":       # 7을 아무도 가르쳐 주지 않았다
                    self.assertIsNone(asked["read"])
                answers[0].update(count="547", sure=True)
                self.assertEqual(self.desk.make(53, answers, fresh=True)["doubts"], [])

    def test_a_confirmed_wrong_length_does_not_spoil_the_digits(self):
        """자릿수를 잘못 친 답을 맞다고 해도 그 답만 쓰지 않는다. 같은 숫자가 든 다른 칸을 답하면 익힌다."""
        cells = [("547", ""), ("20", ""), ("75", ""), ("47", ""), ("4", ""), ("50", "")]
        paint(cells).save(os.path.join(self.images, "cap1.png"))
        for typed in ("54", "5547"):
            with self.subTest(typed=typed):
                answers = answers_for(1, cells)
                answers[0].update(count=typed, sure=True)
                out = self.desk.make(53, answers, fresh=True)
                self.assertEqual((out["saved"], out["dropped"], out["missing"]), (True, [], list("13689")))
                self.assertEqual([(u["row"], u["col"]) for u in out["unusable"]], [(0, 0)])
                with open(marks_files.data_file(53), encoding="utf-8") as f:
                    reader = MarkReader(json.load(f), 53)
                pic = paint(cells)
                self.assertIn(reader.count(pic.rows_rgba(), *pic.origin(0, 0)), (None, 547))

    def test_touching_digits_are_not_taken_for_a_typo(self):
        """숫자끼리 닿으면 조각이 답보다 적다. 그것만으로는 묻지 않는다. 넘치게 넓으면 더 많은 것이다."""
        lay = ml.layouts(self.cfg, 53)["count"]
        h = lay.ink_height
        def seen(widths, text):
            bits = mock.Mock(w=200, h=40)
            units, x = [], 5
            for w in widths:
                units.append(ml.Piece({(x + i, 5 + j) for i in range(w) for j in range(h)}))
                x += w + 2
            with mock.patch.object(ml, "find_line", return_value=ml.Found(units, True, bits)):
                return ml.seen_digits(None, 0, 0, lay, text)
        for widths, text, want in (([24], "200", None), ([7, 24], "1000", None), ([15], "12", None), ([15, 7], "547", None),
                                   ([7, 8], "10", None), ([10], "11", None), ([8, 7, 7], "41", 3), ([8], "22", 1), ([24], "20", 0), ([15], "2", 0)):
            self.assertEqual(seen(widths, text), want, (widths, text))

    def test_bad_answers_are_refused(self):
        for bad in ([{"capture_id": 1, "row": 0, "col": 0, "count": "1a"}],
                    [{"capture_id": 1, "row": 0, "col": 0, "count": "0"}],
                    [{"capture_id": "x", "row": 0, "col": 0, "count": "1"}],
                    "not a list"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.desk.make(53, bad)
        with self.assertRaises(ValueError):
            self.desk.make(53, [{"capture_id": 1, "row": 0, "col": 1, "count": ""}])   # 개수 답이 하나도 없다
        with self.assertRaises(ValueError):
            self.desk.make("53;", answers_for(1, FIRST))

    def test_saved_answers_on_old_captures_come_with_their_picture(self):
        """찾는 범위(최근 scan_captures장)보다 오래된 캡처에 저장한 답도 되물을 때 그림을 보일 수 있게 캡처를 싣는다."""
        self.cfg["marks_learn"] = dict(self.cfg["marks_learn"], scan_captures=1)
        self.assertEqual(set(self.desk.cells()["captures"]), {"2"})
        self.assertTrue(self.desk.make(53, answers_for(1, FIRST))["saved"])
        with open(marks_files.data_file(53), encoding="utf-8") as f:
            profile = json.load(f)
        profile["made"]["answers"][2]["count"] = "43"       # 34인 칸을 잘못 친 답이 저장돼 있다
        with open(marks_files.data_file(53), "w", encoding="utf-8") as f:
            json.dump(profile, f)
        got = self.desk.cells()
        self.assertEqual({c["capture_id"] for c in got["cells"]}, {2})
        self.assertEqual({k: v["id"] for k, v in got["captures"].items()}, {"1": 1, "2": 2})
        self.assertEqual(set(self.desk._scan[53, 2]["captures"]), {"2"})        # 찾아 둔 것은 그대로다
        again = [dict(a) for a in got["answers"]] + answers_for(2, SECOND)       # 화면은 저장한 답을 함께 보낸다
        doubts = self.desk.make(53, again)["doubts"]
        self.assertIn((1, "43"), [(d["capture_id"], d["answer"]) for d in doubts])
        self.assertTrue({str(d["capture_id"]) for d in doubts} <= set(got["captures"]))

        os.remove(os.path.join(self.images, "cap1.png"))        # 파일이 없으면 싣지 않고, 되묻지도 않는다
        self.assertEqual(set(self.desk.cells()["captures"]), {"2"})
        self.assertNotIn(1, [d["capture_id"] for d in self.desk.make(53, again)["doubts"]])
        self.store.db.execute("DELETE FROM captures WHERE id=1")        # 기록이 없어도
        self.assertEqual(set(self.desk.cells()["captures"]), {"2"})
        self.assertNotIn(1, [d["capture_id"] for d in self.desk.make(53, again)["doubts"]])

    def test_answer_for_another_cell_size_capture_is_unusable(self):
        out = self.desk.make(53, answers_for(99, FIRST[:1]) + answers_for(1, FIRST))
        self.assertTrue(out["ok"])
        self.assertEqual({u["capture_id"] for u in out["unusable"]}, {99})

    def test_recognizer_uses_the_made_file(self):
        fake = mock.Mock()
        fake.exists.return_value = True
        fake.signatures.return_value = {}
        fake.names_by_icon.return_value = {}
        fake.excluded.return_value = {}
        cfg = dict(self.cfg, match=dict(CFG["match"]))
        with mock.patch("tracker.gamedata.GameData", return_value=fake):
            with self.assertRaises(inventory.NotReady):                 # 만들기 전: 분석을 미룬다
                inventory.load_recognizer(cfg, ROOT, mock.Mock(cell=53, pitch=52.64), log=lambda _: None)
            self.desk.make(53, answers_for(1, FIRST))
            self.assertEqual(marks_files.for_cell(self.cfg, ROOT, 53)[1], "data")
            self.assertEqual(marks_files.for_cell(self.cfg, ROOT, 52)[1], "data")
            rec = inventory.load_recognizer(cfg, ROOT, mock.Mock(cell=53, pitch=52.64), log=lambda _: None)
        pic = paint(SECOND)
        got = rec.reader.read(pic.rows_rgba(), *pic.origin(1, 0))          # 만든 모양으로 읽는다
        self.assertEqual((got.count, got.mark), (98, "II"))


@unittest.skipUnless(REAL, NO_REAL)
class DeskFlowGameGlyphs(GameGlyphs, DeskFlow):
    pass


class Scene:
    """noisy_fixture의 장면을 make_db에 넣을 모양으로."""

    def __init__(self, seed, **how):
        self.rows, self.g, self.truth, self.equipment, self.plates = noisy_fixture.scene(random.Random(seed), letters=LETTERS, **how)

    def grid(self):
        return {"x": self.g.x, "y": self.g.y, "pitch": float(self.g.pitch), "cols": self.g.cols, "rows": self.g.rows, "left": 0, "top": 0}

    def save(self, path):
        write_png(path, len(self.rows[0]) // 4, len(self.rows), self.rows)


class OnlyDigitsAreAsked(TempData):
    """무기 자루의 빛나는 부분처럼 숫자가 아닌 밝은 조각은 물어볼 칸에 넣지 않는다."""
    how = ({"cell": 53}, {"cell": 53, "noise": 8}, {"cell": 71})

    def scan(self, scenes, cfg=CFG):
        images = os.path.join(self.tmp, "captures")
        os.makedirs(images, exist_ok=True)
        path = os.path.join(self.tmp, f"runs{len(os.listdir(self.tmp))}.sqlite")
        self.store = make_db(path, scenes, images)
        self.addCleanup(self.store.db.close)
        return ml.scan(self.store.db, images, cfg)

    @staticmethod
    def spots(got):
        return {(c["capture_id"], c["row"], c["col"]) for c in got["cells"]}

    def test_equipment_and_plates_are_never_asked_and_no_digit_is_lost(self):
        for how in self.how:
            scenes = [Scene(seed, equipment=6, plates=5, **how) for seed in (1, 2, 3)]
            lay = ml.layouts(CFG, how["cell"])["count"]
            seen, usable = 0, set()
            for i, s in enumerate(scenes, 1):
                for row, col in s.equipment | s.plates:
                    f = ml.find_line(s.rows, *s.g.origin(col, row), lay)
                    seen += f is not None and f.clear
                usable |= {(i, r, c) for (r, c), text in s.truth.items()
                           if not ml.cut_cell(s.rows, *s.g.origin(c, r), lay, text).why}
            with self.subTest(how=how):
                self.assertGreater(seen, 3)             # 걸러지지 않으면 물었을 칸이 있는 그림이다
                asked = self.spots(self.scan(scenes))
                self.assertEqual(asked - {(i, *at) for i, s in enumerate(scenes, 1) for at in s.truth}, set())
                self.assertEqual(usable - asked, set())

    def test_equipment_missed_as_a_block_is_still_not_asked(self):
        scenes = [Scene(seed, equipment=6, plates=5) for seed in (1, 2, 3)]
        got = self.scan(scenes, dict(CFG, large_items={"enabled": False}))
        self.assertEqual(self.spots(got) - {(i, *at) for i, s in enumerate(scenes, 1) for at in s.truth}, set())

    def test_cells_the_analysis_left_out_are_not_asked(self):
        self.scan([paint(FIRST)])
        db = self.store.db
        db.execute("UPDATE captures SET excluded='[[0, 0, \"tablet\"], [1, 0, \"large\", 1, 2]]'")
        db.execute("INSERT INTO rewards (capture_id, row, col, count, item_id, category, name) VALUES (1, 1, 1, 5, 'a', 'Currency', 'a')")
        asked = self.spots(ml.scan(db, os.path.join(self.tmp, "captures"), CFG))
        self.assertEqual({(r, c) for _, r, c in asked}, {(i // 5, i % 5) for i in range(10)} - {(0, 0), (1, 0)})     # 아이템으로 아는 칸은 남는다

    def test_unlearned_notice_ignores_equipment(self):
        lay, reader = ml.layouts(CFG, 53)["count"], MarkReader(dict(LETTERS.profile, count=dict(
            LETTERS.profile["count"], glyphs={c: g for c, g in LETTERS.profile["count"]["glyphs"].items() if c != "7"})), 53)
        for seed in (1, 2, 3):
            s = Scene(seed, equipment=6, plates=0, counts=["17", "7", "2"])
            hit = {at for at in s.equipment | set(s.truth) if ml.unlearned(s.rows, *s.g.origin(at[1], at[0]), lay, reader)}
            self.assertEqual(hit & s.equipment, set())
            self.assertIn("7", {s.truth[at] for at in hit})

    def test_slanted_bar_is_not_a_digit(self):
        h = ml.layouts(CFG, 53)["count"].ink_height
        for step in (-0.9, -0.5, 0.5, 0.9):
            for thick in (2, 3):
                bar = ml.Piece({(20 + round(step * y) + x, y) for y in range(h) for x in range(thick)})
                self.assertTrue(ml.slanted(bar, h), (step, thick))
        for ch in "0123456789":
            self.assertFalse(ml.slanted(ml.Piece(set(ml._template_shape(LETTERS.glyphs[ch])[2])), h), ch)

    def test_wide_shapes_are_marked(self):
        got = self.scan([paint([("34", ""), ("3", ""), ("4", "")])])
        self.assertEqual(got["wide"], [])
        pic = Picture(1, 1).item(0, 0, "34", overlap=4)          # 닿아 한 조각이 된 두 숫자
        got = self.scan([pic])
        self.assertEqual([len(c["shapes"]) for c in got["cells"]], [1])
        self.assertEqual(got["wide"], got["cells"][0]["shapes"])


@unittest.skipUnless(REAL, NO_REAL)
class OnlyDigitsAreAskedGameGlyphs(GameGlyphs, OnlyDigitsAreAsked):
    pass


class WithoutWarnings(unittest.TestCase):
    """'모양 없이 분석'을 고르기 전과 켠 뒤에, 개수를 적기 전까지 시간당 가치가 낮게 나온다는 것을 알린다(#53 다시 리뷰)."""

    def read(self, name):
        with open(os.path.join(ROOT, "web", name), encoding="utf-8") as f:
            return f.read()

    def test_confirm_and_notes_say_value_is_low_until_counts_are_typed(self):
        view = self.read("glyphs-view.js")
        self.assertIn("맵 시간만 들어가고 가치는 0으로 계산되어, 묶음의 시간당 가치와 옵션 비교가 실제보다 낮게 나옵니다", view)
        self.assertRegex(view, r"window\.confirm\([^;]*\$\{WITHOUT_VALUE\}")      # 확인 창에 든다
        self.assertIn("text: WITHOUT_VALUE }", view)                                 # 상자
        self.assertIn('WITHOUT_VALUE = "값이 0으로 나옵니다.', view)                  # 그것부터 말한다
        self.assertIn("시간당 가치가 낮게 나옵니다", self.read("app.js"))               # 머리 안내 줄


class WatchStaysLight(unittest.TestCase):
    def test_watch_side_does_not_import_glyph_learning(self):
        import subprocess
        code = ("import sys, tracker.__main__ as m, tracker.actions, tracker.capture, tracker.hotkeys, tracker.grid;"
                "print(sorted(n for n in sys.modules if n.startswith('tracker')))")
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True).stdout
        self.assertIn("tracker.capture", out)
        for heavy in ("tracker.marks_learn", "tracker.marks_files", "tracker.marks"):
            self.assertNotIn(heavy + "'", out)


class Endpoints(ServerBase):
    """편집 서버의 /api/marks...: 길, 토큰, 잘못된 값. 만들기 자체는 DeskFlow에서 본다(여기서는 가짜 Desk)."""

    def setUp(self):
        super().setUp()
        self.base = self
        self.desk = mock.Mock()
        self.desk.status.return_value = {"setting_cell": 53, "cells": [], "missing": [], "waiting": 0}
        self.desk.cells.return_value = {"cell": 53, "cells": []}
        self.desk.make.return_value = {"ok": True, "saved": True}
        self.desk.set_without.return_value = {"without": [71]}
        self.desk.delete.return_value = True
        self.server.site.marks = self.desk

    def post(self, path, body, token=True):
        hdrs = {"Origin": f"http://{self.host}"}
        if token:
            hdrs["X-Tracker-Token"] = self.base.server.token
        status, _, raw = self.base.request("POST", path, body, hdrs)
        return status, json.loads(raw)

    def test_reading(self):
        status, leagues = self.base.get("/api/leagues")
        self.assertEqual((status, leagues["marks"]["setting_cell"]), (200, 53))
        self.assertEqual(self.base.get("/api/marks")[0], 200)
        self.desk.work.view.return_value = {"state": "running", "done": 1, "total": 3}
        self.desk.work.fresh = True
        self.assertEqual(self.base.get("/api/marks/work"), (200, {"state": "running", "done": 1, "total": 3}))
        self.desk.work.view.return_value = {"state": "done", "captures": 3}
        with mock.patch.object(self.server.site, "refresh") as refresh:
            for _ in range(2):          # 끝난 뒤 한 번만 새로 읽는다
                self.assertEqual(self.base.get("/api/marks/work")[1]["state"], "done")
        refresh.assert_called_once_with()
        self.assertEqual(self.base.get("/api/marks/cells?cell=71")[0], 200)
        self.desk.cells.assert_called_with(71)
        self.assertEqual(self.base.get("/api/marks/cells")[0], 200)
        self.desk.cells.assert_called_with(None)
        for bad in ("0", "abc", "1000", "53;"):
            self.assertEqual(self.base.get(f"/api/marks/cells?cell={bad}")[0], 400)

    def test_make_and_delete_need_the_token(self):
        body = {"cell": 53, "answers": [{"capture_id": 1, "row": 0, "col": 0, "count": "3"}]}
        self.assertEqual(self.post("/api/marks/make", body, token=False)[0], 403)
        self.desk.make.assert_not_called()
        self.assertEqual(self.post("/api/marks/make", body), (200, {"ok": True, "saved": True}))
        self.desk.make.assert_called_with(53, body["answers"], None)
        status, out = self.post("/api/marks/delete", {"cell": 53})
        self.assertEqual((status, out["deleted"]), (200, True))
        self.assertEqual(self.post("/api/marks/delete", {"cell": 53}, token=False)[0], 403)
        self.assertEqual(self.post("/api/marks/without", {"cell": 71, "on": True}, token=False)[0], 403)
        self.desk.set_without.assert_not_called()
        self.assertEqual(self.post("/api/marks/without", {"cell": 71, "on": True}), (200, {"without": [71]}))
        self.desk.set_without.assert_called_with(71, True)

    def test_errors(self):
        self.desk.make.side_effect = ValueError("답을 읽지 못했습니다")
        status, out = self.post("/api/marks/make", {"cell": 53, "answers": []})
        self.assertEqual(status, 400)
        self.desk.make.side_effect = OSError("disk full")
        self.assertEqual(self.post("/api/marks/make", {"cell": 53, "answers": []})[0], 500)
        self.assertEqual(self.post("/api/marks/make", [1, 2])[0], 400)
        self.base.server.site.marks = None
        self.assertEqual(self.base.get("/api/marks")[0], 404)
        self.assertEqual(self.post("/api/marks/delete", {"cell": 53})[0], 404)


if __name__ == "__main__":
    unittest.main()
