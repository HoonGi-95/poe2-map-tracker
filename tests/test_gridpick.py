"""보상 칸 정하기: 격자 찾기(gridfind), 화면 한 번 복사(gridshot), 창의 동작(gridpicker). 창은 띄우지 않는다."""
import contextlib
import os
import random
import tempfile
import unittest
from unittest import mock

from tracker import capture, gridfind, gridpicker, gridshot, settings
from tracker import overlay_view as view
from tracker.grid import Grid
from tracker.png import encode_png, read_png

W, H = 1000, 640


def screen(x, y, pitch, cols=12, rows=5, filled=(), lattice=True, seed=1, others=()):
    """잡음 배경 위에 어두운 패널과 격자를 직접 그린 가짜 화면(RGBA 행 목록). others: 더 그릴 격자 (x, y, pitch, cols, rows)."""
    rnd = random.Random(seed)
    lines = [bytearray() for _ in range(H)]
    at = 0
    while at < H:
        strip = bytearray()
        while len(strip) < W:
            strip += bytes([rnd.randrange(20, 120)]) * rnd.randrange(4, 50)
        for row in range(at, min(at + rnd.randrange(3, 20), H)):
            lines[row] = bytearray(strip[:W])
            at = row + 1

    def fill(x0, y0, x1, y1, shade):
        for row in range(max(round(y0), 0), min(round(y1), H)):
            a, b = max(round(x0), 0), min(round(x1), W)
            lines[row][a:b] = bytes(shade() for _ in range(b - a))

    def draw(gx, gy, p, nc, nr, taken):
        fill(gx - 15, gy - 60, gx + nc * p + 15, gy + nr * p + 30, lambda: rnd.randrange(14, 23))
        for c in range(nc + 1):
            fill(gx + c * p, gy, round(gx + c * p) + 1, gy + nr * p + 1, lambda: 42)
        for r in range(nr + 1):
            fill(gx, gy + r * p, gx + nc * p + 1, round(gy + r * p) + 1, lambda: 42)
        for c, r in taken:
            fill(gx + c * p, gy + r * p, gx + (c + 1) * p + 1, gy + (r + 1) * p + 1, lambda: rnd.randrange(50, 150))
    if lattice:
        draw(x, y, pitch, cols, rows, filled)
    for gx, gy, p, nc, nr in others:
        draw(gx, gy, p, nc, nr, ())
    out = []
    for g in lines:
        row = bytearray(b"\xff" * (4 * W))
        row[0::4] = row[1::4] = row[2::4] = g
        out.append(bytes(row))
    return out


class Finding(unittest.TestCase):
    def check(self, grid, x, y, pitch, cols, rows):
        self.assertIsNotNone(grid)
        self.assertEqual((grid.cols, grid.rows), (cols, rows))
        self.assertLessEqual(max(abs(grid.x - x), abs(grid.y - y)), 1)
        self.assertAlmostEqual(grid.pitch, pitch, delta=0.15)

    def test_finds_the_whole_grid_at_several_cell_sizes(self):
        for x, y, pitch, cols, rows in ((590, 300, 31.2, 12, 5), (470, 250, 42.64, 12, 5), (560, 320, 35.1, 10, 6)):
            with self.subTest(pitch=pitch):
                self.check(gridfind.find_grid(screen(x, y, pitch, cols, rows), W, H), x, y, pitch, cols, rows)

    def test_a_few_items_do_not_matter(self):
        filled = [(0, 0), (3, 1), (4, 1), (7, 3), (11, 2), (5, 4), (9, 0)]
        self.check(gridfind.find_grid(screen(590, 300, 31.2, filled=filled), W, H), 590, 300, 31.2, 12, 5)

    def test_picks_the_inventory_on_the_right_over_the_stash(self):
        px = screen(590, 330, 31.2, others=((20, 70, 31.2, 12, 12),))
        self.check(gridfind.find_grid(px, W, H), 590, 330, 31.2, 12, 5)

    def test_nothing_is_made_up_without_a_grid(self):
        for seed in range(3):
            self.assertIsNone(gridfind.find_grid(screen(0, 0, 0, lattice=False, seed=seed), W, H))
        self.assertIsNone(gridfind.find_grid([bytes(4 * 50)] * 40, 50, 40))
        self.assertIsNone(gridfind.find_grid([b"\0\0\0\xff" * W] * H, W, H))


class Snapping(unittest.TestCase):
    LATTICE = Grid(100, 50, 40.0, 10, 5)

    def test_sloppy_box_becomes_whole_cells(self):
        self.assertEqual(gridfind.snap(self.LATTICE, (112, 41, 395, 260)), Grid(100, 50, 40.0, 7, 5))

    def test_can_reach_past_the_found_grid(self):
        # 가장자리 열이 아이템에 가려 덜 찾았을 때 밖으로 끌어 넓힌다
        self.assertEqual(gridfind.snap(self.LATTICE, (100, 50, 583, 250)), Grid(100, 50, 40.0, 12, 5))

    def test_far_or_tiny_box_is_left_to_the_line_fitting(self):
        self.assertIsNone(gridfind.snap(self.LATTICE, (900, 50, 990, 250)))
        self.assertIsNone(gridfind.snap(self.LATTICE, (105, 55, 110, 60)))

    def test_cells_under_items_can_be_dragged(self):
        filled = [(c, r) for c in range(4) for r in range(5)]
        px = screen(590, 300, 31.2, filled=filled)
        lattice = Grid(590, 300, 31.2, 12, 5)
        got = gridpicker.choose_cells(px, W, H, lattice, (592, 297, 715, 460))
        self.assertEqual((got.x, got.y, got.cols, got.rows), (590, 300, 4, 5))


class Shot(unittest.TestCase):
    def test_area_is_the_visible_part_of_the_game_window(self):
        self.assertEqual(gridshot.area((0, 0, 1920, 1080), (-1280, 0, 3200, 1080)), (0, 0, 1920, 1080))
        self.assertEqual(gridshot.area((-1300, 20, 800, 600), (-1280, 0, 3200, 1080)), (-1280, 20, 780, 600))
        self.assertIsNone(gridshot.area((5000, 0, 100, 100), (0, 0, 1920, 1080)))
        self.assertIsNone(gridshot.area(None, (0, 0, 1920, 1080)))

    def test_one_copy_inside_the_guard(self):
        log = []

        @contextlib.contextmanager
        def guard(rect):
            log.append("hide")
            yield
            log.append("show")

        def grab(*rect):
            log.append(rect)
            return [bytes([1, 2, 3, 255]) * rect[2]] * rect[3]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "new", "shot.png")
            gridshot.take((-7, 5, 4, 3), guard, grab, path)
            self.assertEqual(log, ["hide", (-7, 5, 4, 3), "show"])
            self.assertEqual(read_png(path)[:2], (4, 3))
            gridshot.discard(path)
            gridshot.discard(path)          # 없어도 된다
            self.assertFalse(os.path.exists(path))

    def test_nothing_is_written_when_the_overlay_cannot_hide(self):
        @contextlib.contextmanager
        def guard(rect):
            raise RuntimeError("숨기지 못함")
            yield
        grab = mock.Mock()
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(RuntimeError):
                gridshot.take((0, 0, 4, 3), guard, grab, os.path.join(d, "shot.png"))
            self.assertEqual(os.listdir(d), [])
        grab.assert_not_called()


class Picker(unittest.TestCase):
    """창은 가짜 tkinter로 바꾸고 고르는 동작만 본다."""

    def picker(self, px, current=None, origin=(0, 0)):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = os.path.join(d.name, "shot.png")
        with open(path, "wb") as f:
            f.write(encode_png(W, H, px, level=1))
        for name in ("tk", "theme"):
            patcher = mock.patch.object(gridpicker, name)
            patcher.start()
            self.addCleanup(patcher.stop)
        root = mock.Mock()
        root.winfo_screenwidth.return_value, root.winfo_screenheight.return_value = 1920, 1080
        picker = gridpicker.GridPicker(root, path, current, origin, lambda: gridshot.discard(path))
        self.assertFalse(os.path.exists(path))      # 읽자마자 지운다
        return picker

    def message(self, p):
        return p.message.config.call_args.kwargs["text"]

    def test_found_grid_is_ready_but_not_saved_until_pressed(self):
        p = self.picker(screen(590, 300, 31.2), origin=(-1920, 40))
        p.search()
        self.assertIn("12열 x 5행을 찾았습니다", self.message(p))
        self.assertIsNone(p.result)
        p.save()
        self.assertEqual((p.result.x, p.result.y, p.result.cols, p.result.rows), (590 - 1920, 340, 12, 5))

    def test_dragging_leaves_out_carried_cells(self):
        p = self.picker(screen(590, 300, 31.2))
        p.search()
        self.assertGreater(p.x, 0)                  # 격자 둘레만 크게 보인다
        p.press(mock.Mock(x=590 - p.x + 5, y=300 - p.y - 4))
        p.release(mock.Mock(x=590 - p.x + 315, y=300 - p.y + 150))
        p.save()
        self.assertEqual((p.result.x, p.result.y, p.result.cols, p.result.rows), (590, 300, 10, 5))

    def test_not_found_shows_the_current_cells_without_saving(self):
        p = self.picker(screen(0, 0, 0, lattice=False), current=Grid(100, 100, 40.0, 10, 5))
        p.search()
        self.assertIn("찾지 못했습니다", self.message(p))
        self.assertIn("노란 점선", self.message(p))
        self.assertIsNone(p.grid)
        self.assertIsNone(p.result)

    def test_manual_starts_over(self):
        p = self.picker(screen(590, 300, 31.2))
        p.search()
        p.manual()
        self.assertEqual((p.lattice, p.grid, p.x, p.y), (None, None, 0, 0))
        p.choose((584, 306, 970, 450))              # 선에 맞추기(fit_grid)는 전과 같다
        self.assertEqual((p.grid.cols, p.grid.rows), (12, 5))

    def test_view_shrinks_only_when_it_must(self):
        self.assertEqual(gridpicker.view_of(None, 3840, 2160, (1728, 756)), (0, 0, 3840, 2160, 3))
        self.assertEqual(gridpicker.view_of(Grid(1271, 590, 52.64, 12, 5), 1920, 1080, (1728, 756))[4], 1)


class Command(unittest.TestCase):
    def test_shot_command_saves_screen_cells_and_removes_the_picture(self):
        from tracker import __main__ as main
        with tempfile.TemporaryDirectory() as d:
            shot = os.path.join(d, "grid-shot.png")
            with open(shot, "wb") as f:
                f.write(b"x")

            def pick(image, current, origin, loaded):
                self.assertEqual((image, origin, current.cols), (shot, (-1920, 40), 10))
                loaded()
                return Grid(-600, 300, 31.2, 12, 5)
            argv = ["tracker", "set-grid", "--image", shot, "--at=-1920,40", "--shot"]
            with mock.patch.dict(os.environ, {"POE2_TRACKER_DATA": d}), mock.patch.object(gridpicker, "pick_grid", pick), \
                    mock.patch("sys.argv", argv), mock.patch("sys.stdout") as out:
                main.main()
            self.assertTrue(out.write.called)
            self.assertFalse(os.path.exists(shot))
            self.assertEqual(settings._read_local(d)["inventory_grid"],
                             {"x": -600, "y": 300, "pitch": 31.2, "cols": 12, "rows": 5})


class NotSetYet(unittest.TestCase):
    DEFAULT = [0, 0, 1920, 1080]

    def test_capture_is_held_only_when_the_default_cells_cannot_fit(self):
        self.assertIsNone(settings.grid_problem(True, (0, 0, 2560, 1440), self.DEFAULT))
        self.assertIsNone(settings.grid_problem(False, (0, 0, 1920, 1080), self.DEFAULT))
        self.assertIsNone(settings.grid_problem(False, None, self.DEFAULT))
        for game in ((0, 0, 2560, 1440), (1920, 0, 1920, 1080)):
            self.assertIn("[보상 칸 정하기]", settings.grid_problem(False, game, self.DEFAULT))

    def test_knows_whether_this_pc_has_its_own_cells(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(settings.grid_is_set(d))
            settings.save(d, {"league": "Standard"})
            self.assertFalse(settings.grid_is_set(d))
            settings.save(d, {"inventory_grid": {"x": 1}})
            self.assertTrue(settings.grid_is_set(d))

    def test_messages_lead_to_the_button(self):
        with self.assertRaises(capture.CaptureError) as err:
            capture.region_for(Grid(1271, 590, 52.64, 10, 5), (0, 0, 1366, 768))
        self.assertIn("[보상 칸 정하기]", str(err.exception))
        self.assertIn("맵을 나온 뒤", view.menu_refusal("grid", {"in_map": True}))
        self.assertIsNone(view.menu_refusal("grid", {"in_map": False}))
        self.assertEqual(view.menu_label("grid", True), "칸 정하기 창 열림")


if __name__ == "__main__":
    unittest.main()
