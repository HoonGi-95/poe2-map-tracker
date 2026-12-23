"""칸의 개수와 등급 표시 읽기(tracker/marks.py).

글자는 시험용으로 그린 모양(made_glyphs.MADE)으로 찍고 읽는다. 게임 화면에서 뽑은 기준 모양 파일이 있는 PC에서는 같은
시험을 그 모양으로도 돈다(이름이 GameGlyphs로 끝나는 시험)."""
import unittest

from tracker import marks
from tracker.marks import MarkReader, pick_item

from made_glyphs import MADE, NO_REAL, REAL

CELL = 53
NAVY = (8, 10, 40)          # 아이템이 든 칸의 바탕
WHITE = (240, 240, 236)
BLACK = (0, 0, 0)
LETTERS = MADE             # 지금 찍고 읽는 글자 모양. *GameGlyphs 시험만 바꾼다


class Canvas:
    """칸 하나(53x53)를 그린다. 글자는 기준 모양대로 흰 획과 검은 테두리로 찍는다."""

    def __init__(self, fill=NAVY):
        self.px = [[fill] * CELL for _ in range(CELL)]

    def rect(self, x0, y0, x1, y1, color):
        for y in range(y0, y1):
            for x in range(x0, x1):
                self.px[y][x] = color
        return self

    def stripes(self, x0, y0, x1, y1, a, b):
        """밝기가 번갈아 바뀌는 아이콘 조각(어둡지 않은 무늬)."""
        for y in range(y0, y1):
            for x in range(x0, x1):
                self.px[y][x] = a if (x // 2 + y) % 3 else b
        return self

    def glyph(self, name, x, y, ink=WHITE):
        for dy, line in enumerate(LETTERS.glyphs[name]):
            for dx, c in enumerate(line):
                if c == "#":
                    self.px[y + dy][x + dx] = ink
                elif c == ".":
                    self.px[y + dy][x + dx] = BLACK
        return self

    def count(self, text, x=4, y=4):
        """왼쪽 위에서 시작하는 개수. 이웃한 글자 상자는 LETTERS.overlap픽셀 겹친다."""
        for ch in text:
            self.glyph(ch, x, y)
            x += len(LETTERS.glyphs[ch][0]) - LETTERS.overlap
        return self

    def mark(self, text, right=48, bottom=46, ink=WHITE):
        """오른쪽 아래에 끝을 맞춘 표시. 이웃한 글자 상자는 1픽셀 겹친다."""
        for ch in reversed(text):
            g = LETTERS.glyphs[ch]
            right -= len(g[0])
            self.glyph(ch, right, bottom - len(g), ink)
            right += 1
        return self

    def rows(self):
        return [b"".join(bytes(c + (255,)) for c in line) for line in self.px]


def read(canvas):
    return MarkReader(LETTERS.profile, CELL).read(canvas.rows(), 0, 0)


class GameGlyphs:
    """게임 화면에서 뽑은 기준 모양으로 같은 시험을 한 번 더."""

    def setUp(self):
        super().setUp()
        global LETTERS
        LETTERS = REAL
        self.addCleanup(self.back)

    @staticmethod
    def back():
        global LETTERS
        LETTERS = MADE


class Counts(unittest.TestCase):
    def test_no_number_is_one(self):
        self.assertEqual(read(Canvas()).count, 1)
        self.assertEqual(read(Canvas().rect(6, 6, 46, 46, (120, 60, 30))).count, 1)

    def test_single_and_touching_digits(self):
        for text in ("1", "7", "20", "34", "254", "1000", "4152", "9068"):
            with self.subTest(text=text):
                self.assertEqual(read(Canvas().count(text)).count, int(text))

    def test_digits_drawn_over_an_icon(self):
        icon = Canvas().rect(2, 2, 50, 50, (60, 110, 200))      # 파란 아이콘이 칸을 거의 채움
        self.assertEqual(read(icon.count("30")).count, 30)

    def test_white_digits_over_a_bright_icon(self):
        # 밝은 회색 아이콘 위의 흰 숫자: 획만으로는 아이콘과 안 갈리고 검은 테두리로 갈린다
        icon = Canvas().stripes(0, 0, CELL, CELL, (205, 205, 200), (170, 172, 168))
        self.assertEqual(read(icon.count("20")).count, 20)
        icon = Canvas().stripes(0, 0, CELL, CELL, (205, 205, 200), (170, 172, 168))
        self.assertEqual(read(icon.count("8")).count, 8)

    def test_bright_icon_without_number_is_not_read_as_a_number(self):
        for a, b in (((205, 205, 200), (170, 172, 168)), ((250, 250, 250), (20, 20, 24))):
            with self.subTest(colors=(a, b)):
                count = read(Canvas().stripes(0, 0, CELL, CELL, a, b)).count
                self.assertIn(count, (1, None))     # 1이거나 모름. 다른 숫자로 읽으면 안 된다

    def test_digit_next_to_something_glyph_like_is_unknown(self):
        # 두 자리 중 둘째 자리가 일부 지워졌다: 첫 자리만 읽고 끝내면 틀린 개수가 된다
        c = Canvas().count("25")
        x = 4 + len(LETTERS.glyphs["2"][0]) - LETTERS.overlap
        c.rect(x + 1, 8, x + 9, 12, NAVY)
        self.assertIsNone(read(c).count)

    def test_more_than_four_digits_is_unknown(self):
        self.assertIsNone(read(Canvas().count("12345")).count)


class OtherCellSize(unittest.TestCase):
    """기준 모양의 칸 크기와 다른 해상도에서는 읽지 않고 모름으로 둔다(1개로 기록하지 않는다)."""

    def test_far_cell_size_is_unknown_not_one(self):
        c = Canvas()        # 숫자도 표시도 없는 칸: 53px에서는 1개, 표시 없음
        for cell in (70, 40, CELL + 2):
            with self.subTest(cell=cell):
                reader = MarkReader(LETTERS.profile, cell)
                self.assertFalse(reader.supported)
                got = reader.read(c.rows(), 0, 0)
                self.assertEqual((got.count, got.mark), (None, None))
                self.assertIn(str(cell), reader.unsupported_message(cell))

    def test_within_one_pixel_still_reads(self):
        c = Canvas().count("34").mark("II")
        for cell in (CELL - 1, CELL, CELL + 1):
            with self.subTest(cell=cell):
                reader = MarkReader(LETTERS.profile, cell)
                self.assertTrue(reader.supported)
                got = reader.read(c.rows(), 0, 0)
                self.assertEqual((got.count, got.mark), (34, "II"))


class Marks(unittest.TestCase):
    def test_no_mark(self):
        self.assertEqual(read(Canvas()).mark, "")
        self.assertEqual(read(Canvas().rect(4, 4, 49, 49, (150, 110, 50))).mark, "")
        bright = Canvas().stripes(0, 0, CELL, CELL, (205, 205, 200), (170, 172, 168))
        self.assertIn(read(bright).mark, ("", None))

    def test_tier_marks(self):
        for text in ("II", "III"):
            with self.subTest(text=text):
                c = Canvas().rect(4, 4, 49, 49, (60, 110, 200)).count("40").mark(text)
                got = read(c)
                self.assertEqual((got.count, got.mark), (40, text))

    def test_level_marks(self):
        for text in ("XIX", "XVII", "XV", "IX", "XX"):
            with self.subTest(text=text):
                self.assertEqual(read(Canvas().mark(text)).mark, text)

    def test_red_mark_is_unknown_not_missing(self):
        # 쓸 수 없는 아이템은 표시가 빨갛다. 흰 글자만 읽으므로 '표시 없음'이 아니라 모름이어야 한다
        self.assertIsNone(read(Canvas().mark("XV", ink=(220, 30, 30))).mark)

    def test_shifted_cell_still_reads(self):
        # 격자가 1~2픽셀 어긋나도 같은 결과
        c = Canvas().count("13").mark("III")
        rows = c.rows()
        pad = [bytes((0, 0, 0, 255)) * (CELL + 4)] * 2
        shifted = pad + [bytes((0, 0, 0, 255)) * 2 + r + bytes((0, 0, 0, 255)) * 2 for r in rows] + pad
        for d in (0, 1, 2):
            with self.subTest(d=d):
                got = MarkReader(LETTERS.profile, CELL).read(shifted, d, d)
                self.assertEqual((got.count, got.mark), (13, "III"))


@unittest.skipUnless(REAL, NO_REAL)
class CountsGameGlyphs(GameGlyphs, Counts):
    pass


@unittest.skipUnless(REAL, NO_REAL)
class OtherCellSizeGameGlyphs(GameGlyphs, OtherCellSize):
    pass


@unittest.skipUnless(REAL, NO_REAL)
class MarksGameGlyphs(GameGlyphs, Marks):
    pass


ITEMS = [
    {"en": "Orb of Transmutation", "ko": "진화의 오브"},
    {"en": "Greater Orb of Transmutation", "ko": "상위 진화의 오브"},
    {"en": "Perfect Orb of Transmutation", "ko": "완벽한 진화의 오브"},
]
GEMS = [{"en": f"Uncut Spirit Gem (Level {n})", "ko": f"미가공 정신력 젬 ({n}레벨)"} for n in range(4, 21)]
RULES = {"tiers": {"": "", "II": "Greater ", "III": "Perfect "}, "level_pattern": r"\(Level (\d+)\)$"}


class PickItem(unittest.TestCase):
    def test_tier_mark_picks_the_tier(self):
        self.assertEqual(pick_item(ITEMS, "", RULES)["ko"], "진화의 오브")
        self.assertEqual(pick_item(ITEMS, "II", RULES)["ko"], "상위 진화의 오브")
        self.assertEqual(pick_item(ITEMS, "III", RULES)["ko"], "완벽한 진화의 오브")

    def test_unknown_or_unexpected_mark_picks_nothing(self):
        self.assertIsNone(pick_item(ITEMS, None, RULES))
        self.assertIsNone(pick_item(ITEMS, "IV", RULES))

    def test_single_item_needs_no_mark(self):
        self.assertEqual(pick_item(ITEMS[:1], None, RULES)["ko"], "진화의 오브")

    def test_level_mark_picks_the_level(self):
        self.assertEqual(pick_item(GEMS, "XIX", RULES)["ko"], "미가공 정신력 젬 (19레벨)")
        self.assertEqual(pick_item(GEMS, "XVII", RULES)["ko"], "미가공 정신력 젬 (17레벨)")
        self.assertIsNone(pick_item(GEMS, "", RULES))       # 젬은 늘 레벨이 찍힌다
        self.assertIsNone(pick_item(GEMS, "III", RULES))    # 목록에 없는 레벨
        self.assertIsNone(pick_item(GEMS, "IIX", RULES))    # 로마 숫자가 아님

    def test_level_that_could_hide_an_unreadable_letter_is_unknown(self):
        # V의 기준 모양이 없으면 XV를 X로, XVII를 II로 읽었을 수 있다
        self.assertIsNone(pick_item(GEMS, "X", RULES, readable="IX"))
        self.assertIsNone(pick_item(GEMS, "II", RULES, readable="IX"))
        self.assertEqual(pick_item(GEMS, "XIX", RULES, readable="IX")["ko"], "미가공 정신력 젬 (19레벨)")


class Roman(unittest.TestCase):
    def test_round_trip(self):
        for n in range(1, 40):
            self.assertEqual(marks.from_roman(marks.to_roman(n)), n)
        self.assertIsNone(marks.from_roman("IIII"))
        self.assertIsNone(marks.from_roman(""))


if __name__ == "__main__":
    unittest.main()
