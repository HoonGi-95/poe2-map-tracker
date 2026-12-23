import os
import tempfile
import unittest

from tracker import vision
from tracker.inventory import read_inventory
from tracker.marks import MarkReader
from tracker.png import read_png, write_png

from made_glyphs import MADE, NO_REAL, REAL

CELL = 53
BG = (8, 10, 40)        # 아이템이 든 칸의 바탕색과 비슷한 어두운 남색


def icon(shape):
    """64x64 RGBA 아이콘을 만든다. shape(x, y) -> (r, g, b) 또는 None(투명)."""
    rows = []
    for y in range(64):
        row = bytearray()
        for x in range(64):
            c = shape(x, y)
            row += bytes(c + (255,)) if c else bytes(4)
        rows.append(bytes(row))
    return 64, 64, rows


def disc(color):
    return icon(lambda x, y: color if (x - 32) ** 2 + (y - 32) ** 2 < 26 ** 2 else None)


def halves(top, bottom):
    return icon(lambda x, y: (top if y < 32 else bottom) if 6 <= x < 58 and 6 <= y < 58 else None)


def shard(color):
    """가느다란 아이콘: 불투명한 부분이 적다."""
    return icon(lambda x, y: color if abs(x + y - 64) < 9 and 8 <= x < 56 else None)


ICONS = {
    "red": disc((200, 40, 40)),
    "green": disc((40, 190, 60)),
    "split": halves((220, 200, 60), (60, 80, 220)),
    "split2": halves((220, 200, 60), (60, 80, 216)),   # split과 거의 같은 아이콘
    "split3": halves((220, 200, 60), (60, 160, 120)),  # 아래 절반만 다른 아이콘
    "shard": shard((230, 230, 230)),
}


def screen(cells, cols=4, rows=2, size=52, pos=-2, at=0, pad=0):
    """격자 화면을 그린다. cells: {(행, 열): 아이콘 이름}. 게임처럼 칸보다 조금 어긋나게 그린다.
    at: 첫 칸의 위치(x와 y 같음), pad: 격자 오른쪽·아래의 여백."""
    w, h = at + cols * CELL + 1 + pad, at + rows * CELL + 1 + pad
    px = [bytearray(bytes((3, 3, 6, 255)) * w) for _ in range(h)]
    for (r, c), name in cells.items():
        x0, y0 = at + c * CELL, at + r * CELL
        for y in range(1, CELL):
            for x in range(1, CELL):
                px[y0 + y][4 * (x0 + x):4 * (x0 + x) + 3] = bytes(BG)
        iw, ih, irows = ICONS[name]
        for y in range(size):
            for x in range(size):
                sx, sy = x * iw // size, y * ih // size
                p = irows[sy][4 * sx:4 * sx + 4]
                X, Y = x0 + pos + x, y0 + pos + y
                if p[3] and 0 < X - x0 < CELL and 0 < Y - y0 < CELL:
                    px[Y][4 * X:4 * X + 3] = p[:3]
    return [bytes(r) for r in px]


def matcher(names=("red", "green", "split", "shard"), **kw):
    sigs = {n: vision.icon_signatures(ICONS[n][2], 64, 64, CELL) for n in names}
    return vision.Matcher(sigs, lambda key: ICONS[key], **kw)


GRID = vision.Grid(0, 0, CELL, 4, 2)


def grid_picture(x, y, pitch, cols=6, rows=3, width=500, height=300, lines=True, filled=()):
    """어두운 바탕에 칸 경계선과 아이템 몇 개를 그린 화면. filled의 칸은 경계선까지 덮인다."""
    px = [bytearray(bytes((22, 22, 26, 255)) * width) for _ in range(height)]

    def dot(cx, cy, color):
        if 0 <= cx < width and 0 <= cy < height:
            px[cy][cx * 4:cx * 4 + 3] = bytes(color)

    for c, r, color in ((0, 0, (200, 60, 40)), (3, 1, (60, 180, 90)), (5, 2, (220, 200, 80))):
        for dy in range(8, 40):
            for dx in range(8, 40):
                dot(round(x + c * pitch) + dx, round(y + r * pitch) + dy, color)
    if lines:
        for c in range(cols + 1):
            for yy in range(round(y), round(y + rows * pitch) + 1):
                dot(round(x + c * pitch), yy, (70, 66, 60))
        for r in range(rows + 1):
            for xx in range(round(x), round(x + cols * pitch) + 1):
                dot(xx, round(y + r * pitch), (70, 66, 60))
    for n, (c, r) in enumerate(filled):
        for dy in range(round(pitch) + 1):
            for dx in range(round(pitch) + 1):
                shade = 40 + (dx * 7 + dy * 13 + n * 31) % 150
                dot(round(x + c * pitch) + dx, round(y + r * pitch) + dy, (shade, 90, 200 - shade))
    return [bytes(row) for row in px]


class GridFitting(unittest.TestCase):
    X, Y, P = 101, 57, 52.64

    def box(self, c0, r0, c1, r1, slop=(0, 0, 0, 0)):
        """칸 c0..c1-1, r0..r1-1을 slop만큼 어긋나게 끌어 잡은 영역."""
        edges = (self.X + c0 * self.P, self.Y + r0 * self.P, self.X + c1 * self.P, self.Y + r1 * self.P)
        return tuple(v + d for v, d in zip(edges, slop))

    def fit(self, *args, **kw):
        return vision.fit_grid(grid_picture(self.X, self.Y, self.P), 500, 300, self.box(*args, **kw))

    def test_sloppy_drag_is_snapped_to_the_cell_borders(self):
        for slop in ((0, 0, 0, 0), (-14, 9, 11, -8), (12, -15, -9, 13)):
            grid = self.fit(0, 0, 6, 3, slop=slop)
            self.assertEqual((grid.x, grid.y, grid.cols, grid.rows), (101, 57, 6, 3))
            self.assertAlmostEqual(grid.pitch, 52.64, delta=0.15)

    def test_only_the_dragged_cells_become_the_area(self):
        # 오른쪽 두 열을 빼고
        grid = self.fit(0, 0, 4, 3, slop=(8, -6, -10, 7))
        self.assertEqual((grid.x, grid.y, grid.cols, grid.rows), (101, 57, 4, 3))
        # 왼쪽 두 열을 빼고
        grid = self.fit(2, 0, 6, 3, slop=(-9, 5, 6, -7))
        self.assertEqual((grid.x, grid.y, grid.cols, grid.rows), (round(101 + 2 * 52.64), 57, 4, 3))
        # 마지막 행을 빼고
        grid = self.fit(0, 0, 6, 2, slop=(5, 5, -5, -12))
        self.assertEqual((grid.x, grid.y, grid.cols, grid.rows), (101, 57, 6, 2))

    def test_full_cells_outside_the_area_do_not_change_the_result(self):
        # 들고 다니는 칸(오른쪽 두 열)이 꽉 차 있어도, 그 칸을 빼고 잡으면 비어 있을 때와 같다
        carried = [(c, r) for c in (4, 5) for r in range(3)]
        box = self.box(0, 0, 4, 3, slop=(7, -5, -9, 6))
        empty = vision.fit_grid(grid_picture(self.X, self.Y, self.P), 500, 300, box)
        full = vision.fit_grid(grid_picture(self.X, self.Y, self.P, filled=carried), 500, 300, box)
        self.assertEqual(full, empty)
        self.assertEqual((full.x, full.y, full.cols, full.rows), (101, 57, 4, 3))

    def test_other_cell_sizes_are_found_too(self):
        px = grid_picture(40, 30, 70.2, cols=5, rows=3)
        grid = vision.fit_grid(px, 500, 300, (48, 22, 385, 250))
        self.assertEqual((grid.x, grid.y, grid.cols, grid.rows), (40, 30, 5, 3))
        self.assertAlmostEqual(grid.pitch, 70.2, delta=0.15)

    def test_area_without_cell_borders_is_not_accepted(self):
        px = grid_picture(101, 57, 52.64, lines=False)
        self.assertIsNone(vision.fit_grid(px, 500, 300, (95, 60, 420, 210)))

    def test_tiny_or_edge_drags_do_not_crash(self):
        px = grid_picture(101, 57, 52.64)
        self.assertIsNone(vision.fit_grid(px, 500, 300, (10, 10, 14, 13)))
        vision.fit_grid(px, 500, 300, (300, 200, 499, 299))
        vision.fit_grid(px, 500, 300, (-50, -50, 900, 900))


class Png(unittest.TestCase):
    def test_write_then_read_gives_same_pixels(self):
        w, h, rows = ICONS["split"]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.png")
            write_png(path, w, h, rows)
            self.assertEqual(read_png(path), (w, h, rows))


class Recognition(unittest.TestCase):
    def test_recognizes_each_icon_and_skips_empty_cells(self):
        cells = {(0, 0): "red", (0, 2): "green", (1, 1): "split", (1, 3): "shard"}
        found = vision.scan(screen(cells), GRID, matcher())
        self.assertEqual({(r, c): m.key for r, c, m in found}, cells)

    def test_icon_drawn_at_a_different_size_and_offset_is_still_recognized(self):
        found = vision.scan(screen({(0, 1): "split"}, size=50, pos=-1), GRID, matcher())
        self.assertEqual([(r, c, m.key) for r, c, m in found], [(0, 1, "split")])

    def test_thin_icon_does_not_win_over_a_full_icon(self):
        # 가느다란 아이콘은 불투명한 부분이 적어, 투명한 쪽을 보지 않으면 아무 칸에나 맞는다
        found = vision.scan(screen({(0, 0): "red"}), GRID, matcher())
        self.assertEqual(found[0][2].key, "red")

    def test_item_not_in_the_list_is_unknown(self):
        found = vision.scan(screen({(0, 0): "green"}), GRID, matcher(names=("red", "split", "shard")))
        self.assertIsNone(found[0][2].key)

    def test_nearly_identical_icons_are_unknown_rather_than_guessed(self):
        m = matcher(names=("red", "split", "split2"), min_margin=5)
        match = vision.scan(screen({(0, 0): "split"}), GRID, m)[0][2]
        self.assertIsNone(match.key)
        self.assertIn(match.best, ("split", "split2"))

    def test_similar_icons_are_told_apart(self):
        m = matcher(names=("red", "split", "split3"))
        found = vision.scan(screen({(0, 0): "split", (0, 1): "split3"}), GRID, m)
        self.assertEqual([m.key for _, _, m in found], ["split", "split3"])

    def test_grid_a_few_pixels_off_gives_the_same_result(self):
        # 끌어 잡아 맞춘 격자가 아이콘이 그려진 자리와 몇 픽셀 다를 수 있다
        cells = {(0, 0): "red", (0, 2): "green", (1, 1): "split", (1, 3): "shard", (0, 1): "split3"}
        px = screen(cells, at=4, pad=6)
        m = matcher(names=("red", "green", "split", "split3", "shard"))
        for d in (2, 3, 4, 5, 6):
            with self.subTest(d=d):
                found = vision.scan(px, vision.Grid(d, d, CELL, 4, 2), m)
                self.assertEqual({(r, c): mm.key for r, c, mm in found}, cells)

    def test_searching_nearby_positions_does_not_make_unlisted_items_known(self):
        px = screen({(0, 0): "green", (1, 2): "green"}, at=3, pad=4)
        m = matcher(names=("red", "split", "shard"))
        for d in (1, 3, 5):
            with self.subTest(d=d):
                found = vision.scan(px, vision.Grid(d, d, CELL, 4, 2), m)
                self.assertEqual([mm.key for _, _, mm in found], [None, None])

    def test_grid_must_fit_inside_the_image(self):
        g = vision.Grid(1271, 590, 52.64, 12, 5)
        self.assertTrue(g.fits(1920, 1080))
        self.assertFalse(g.fits(1280, 720))
        self.assertFalse(vision.Grid(-5, 0, 53, 2, 2).fits(500, 500))
        self.assertTrue(vision.Grid(0, 0, 53, 12, 5).fits(637, 265))

    def test_grid_with_fractional_pitch_rounds_each_cell(self):
        g = vision.Grid(1271, 590, 52.64, 12, 5)
        self.assertEqual(g.cell, 53)
        self.assertEqual(g.origin(0, 0), (1271, 590))
        self.assertEqual(g.origin(11, 4), (1850, 801))


class Inventory(unittest.TestCase):
    """아이콘, 개수, 등급 표시를 함께 읽어 아이템을 고른다."""

    letters = MADE          # 시험용으로 그린 글자 모양(made_glyphs.py)
    TIERS = [{"en": "Split Orb", "ko": "분할 오브"}, {"en": "Greater Split Orb", "ko": "상위 분할 오브"},
             {"en": "Perfect Split Orb", "ko": "완벽한 분할 오브"}]
    RULES = {"tiers": {"": "", "II": "Greater ", "III": "Perfect "}, "level_pattern": r"\(Level (\d+)\)$"}

    def setUp(self):
        self.reader = MarkReader(self.letters.profile, CELL)
        self.glyphs = self.letters.glyphs

    def stamp(self, px, text, x, y, overlap=None):
        overlap = self.letters.overlap if overlap is None else overlap
        for ch in text:
            g = self.glyphs[ch]
            for dy, line in enumerate(g):
                for dx, c in enumerate(line):
                    if c != " ":
                        px[y + dy][4 * (x + dx):4 * (x + dx) + 3] = bytes((240, 240, 236) if c == "#" else (0, 0, 0))
            x += len(g[0]) - overlap

    def test_icon_count_and_tier_pick_the_item(self):
        px = [bytearray(r) for r in screen({(0, 0): "split", (0, 1): "split", (1, 0): "red", (1, 1): "green"})]
        self.stamp(px, "20", 4, 4)                              # (0,0): 20개, 표시 없음
        self.stamp(px, "3", CELL + 4, 4)                        # (0,1): 3개, II
        self.stamp(px, "II", CELL + 40, 33, overlap=0)
        self.stamp(px, "254", 4, CELL + 4)                      # (1,0): 254개
        names = {"split": self.TIERS, "red": [{"en": "Red Orb", "ko": "빨간 오브"}]}
        cells = read_inventory([bytes(r) for r in px], GRID, matcher(names=("red", "split", "shard")),
                               self.reader, names, self.RULES)
        got = {(c.row, c.col): (c.item and c.item["ko"], c.count) for c in cells}
        self.assertEqual(got, {
            (0, 0): ("분할 오브", 20),
            (0, 1): ("상위 분할 오브", 3),
            (1, 0): ("빨간 오브", 254),
            (1, 1): (None, 1),          # 목록에 없는 아이콘: 아이템은 모르지만 개수는 읽는다
        })
        unknown_icon = [c for c in cells if c.row == 1 and c.col == 1][0]
        self.assertIsNone(unknown_icon.match.key)


@unittest.skipUnless(REAL, NO_REAL)
class InventoryGameGlyphs(Inventory):
    letters = REAL


if __name__ == "__main__":
    unittest.main()
