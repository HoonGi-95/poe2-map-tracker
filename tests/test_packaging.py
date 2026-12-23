"""실행 파일로 묶을 때의 동작(docs/distribution.md "실행 파일 만들기"). 실행 파일(sys.frozen)은 흉내 내고, 실제 프로세스나
설정 창은 띄우지 않는다(가짜 run). 빌드 스크립트는 넣을 파일 고르기와 넣지 말아야 할 것 찾기만 임시 폴더로 시험한다."""
import contextlib
import importlib.util
import io
import os
import shutil
import struct
import sys
import tempfile
import unittest
from unittest import mock

import tracker
import tracker.__main__ as M
from tracker import editserver, hotkey_helper as hh, inventory, menu, paths, webdata

ROOT = M.ROOT


class Out(io.StringIO):
    """main()이 부르는 sys.stdout.reconfigure를 받아 주는 출력."""

    def reconfigure(self, **kw):
        pass


def load_build_script():
    spec = importlib.util.spec_from_file_location("build_exe", os.path.join(ROOT, "tools", "build_exe.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ConsoleExecutable(unittest.TestCase):
    """프로그램이 스스로 띄우는 명령은 콘솔용 실행 파일(poe2-tracker-cli.exe)로 띄운다."""

    def test_windowless_program_launches_the_console_sibling(self):
        gui, cli = os.path.join("D:/게임 도구", "poe2-tracker.exe"), os.path.join("D:/게임 도구", "poe2-tracker-cli.exe")
        has_cli = lambda p: os.path.normcase(p) == os.path.normcase(cli)
        self.assertEqual(menu.console_executable(gui, has_cli), cli)
        self.assertEqual(menu.console_executable(cli, has_cli), cli)                  # 이미 콘솔용
        self.assertEqual(menu.console_executable(gui, lambda p: False), gui)          # 옆에 없으면 그대로
        self.assertEqual(menu.command("stats", frozen=True, executable=gui, isfile=has_cli), [cli, "stats"])
        self.assertEqual(menu.command("stats", frozen=False, executable="C:/Py/python.exe", isfile=has_cli),
                         ["C:/Py/python.exe", "-m", "tracker", "stats"])

    def test_helper_uses_the_console_program(self):
        gui = os.path.join("D:/t", "poe2-tracker.exe")
        cli = os.path.join("D:/t", "poe2-tracker-cli.exe")
        exe, params = hh.helper_command("b", "t", 1, "S", ROOT, frozen=True, executable=gui, isfile=lambda p: True)
        self.assertEqual((exe, params), (cli, "hotkey-helper --pipe b --token t --pid 1 --sid S"))


class DoubleClick(unittest.TestCase):
    def test_no_command_means_watch_only_for_the_executable(self):
        self.assertEqual(M.default_args(["poe2-tracker.exe"], True), (["poe2-tracker.exe", "watch"], True))
        self.assertEqual(M.default_args(["x.exe", "stats"], True), (["x.exe", "stats"], False))
        self.assertEqual(M.default_args(["tracker"], False), (["tracker"], False))

    def test_first_run_opens_setup_and_waits(self):
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data, True)
        calls = []
        with mock.patch.dict(os.environ, {paths.ENV: data}), contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(M.first_run_setup(run=lambda cmd, **kw: calls.append((cmd, kw))))
            self.assertEqual(calls[0][0][-1], "setup")
            self.assertEqual(calls[0][1]["cwd"], ROOT)
            with open(paths.path("settings"), "w", encoding="utf-8") as f:
                f.write("{}")
            self.assertFalse(M.first_run_setup(run=lambda cmd, **kw: calls.append(cmd)))   # 설정이 있으면 띄우지 않음
        self.assertEqual(len(calls), 1)

    def test_first_run_setup_failure_still_starts_watch(self):
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data, True)

        def fail(cmd, **kw):
            raise OSError("없음")
        out = io.StringIO()
        with mock.patch.dict(os.environ, {paths.ENV: data}), contextlib.redirect_stdout(out):
            self.assertTrue(M.first_run_setup(run=fail))
        self.assertIn("[설정]", out.getvalue())

    def test_main_dispatches_double_click_to_watch_after_setup(self):
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data, True)
        seen = {}
        with mock.patch.dict(os.environ, {paths.ENV: data}), \
                mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "argv", ["poe2-tracker.exe"]), \
                mock.patch.object(M, "first_run_setup", lambda: seen.setdefault("setup", True)), \
                mock.patch.object(M, "watch", lambda cfg, replay, image, overlay: seen.update(
                    watch=(replay, image, overlay))), \
                contextlib.redirect_stdout(Out()):
            M.main()
        self.assertEqual(seen, {"setup": True, "watch": (False, None, True)})

    def test_missing_stdio_is_replaced(self):
        with mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            M.quiet_stdio()
            try:
                print("버려짐")
                sys.stdout.reconfigure(encoding="utf-8")
                self.assertIsNotNone(sys.stderr)
            finally:
                sys.stdout.close()
                sys.stderr.close()

    def test_version(self):
        out = Out()
        with mock.patch.object(sys, "argv", ["tracker", "--version"]), contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as ctx:
                M.main()
        self.assertEqual(ctx.exception.code, 0)
        self.assertEqual(out.getvalue().strip(), f"poe2-tracker {tracker.__version__}")


class RemovedCommands(unittest.TestCase):
    """지운 명령(2026-12-22)은 argparse의 보통 오류(끝 코드 2)로 끝난다. 데이터 폴더를 준비하기 전에 멈춘다."""

    def test_they_are_unknown(self):
        for args in (["mcp"], ["build-analyze", "x"], ["passive-tree"], ["game-names"], ["stats", "--plain"]):
            err = Out()
            with mock.patch.object(sys, "argv", ["tracker"] + args), mock.patch.object(M, "prepare_data_dir") as prepare, \
                    contextlib.redirect_stdout(Out()), contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit) as ctx:
                    M.main()
            self.assertEqual(ctx.exception.code, 2, args)
            self.assertIn(args[-1] if args[0] == "stats" else args[0], err.getvalue())
            prepare.assert_not_called()


class PackedPage(unittest.TestCase):
    """실행 파일의 index.html은 모의 데이터 줄 대신 자리 표시(PACKED_SLOT)다. 정적 화면과 편집 화면 모두 그 자리를 쓴다."""

    def test_slot_is_filled_in_both_forms(self):
        dev = f"<body>\n{webdata.MOCK_SLOT}\n<script src=\"api.js\"></script>"
        packed = dev.replace(webdata.MOCK_SLOT, webdata.PACKED_SLOT)
        for page in (dev, packed):
            self.assertEqual(webdata.fill_slot(page, "X"), "<body>\nX\n<script src=\"api.js\"></script>")
        with self.assertRaises(ValueError):
            webdata.fill_slot("<body></body>", "X")

    def test_build_script_keeps_the_slot_names_in_step(self):
        build = load_build_script()
        self.assertEqual((build.MOCK_SLOT, build.PACKED_SLOT), (webdata.MOCK_SLOT, webdata.PACKED_SLOT))

    def test_edit_server_page_from_packed_index(self):
        web = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, web, True)
        with open(os.path.join(web, "index.html"), "w", encoding="utf-8") as f:
            f.write(f"<head></head><body>{webdata.PACKED_SLOT}</body>")
        server = mock.Mock(web_dir=web, token="tok")
        page = editserver.Server.page(server)
        self.assertIn('content="tok"', page)
        self.assertIn('<script src="edit.js"></script>', page)


class MarksFile(unittest.TestCase):
    def test_missing_glyph_file_postpones_analysis(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        cfg = {"marks_path": "assets/marks-53px.json"}
        fake = mock.Mock()
        fake.exists.return_value = True
        fake.signatures.return_value = {}
        with mock.patch("tracker.gamedata.GameData", return_value=fake):
            with self.assertRaises(inventory.NotReady) as ctx:
                inventory.load_recognizer(dict(cfg, match={}), root, mock.Mock(cell=53))
        self.assertIn("미룹니다", str(ctx.exception))


class BuildScript(unittest.TestCase):
    def setUp(self):
        self.build = load_build_script()
        self.top = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.top, True)

    def test_stage_leaves_out_mock_data_and_assets(self):
        stage = os.path.join(self.top, "stage")
        with mock.patch.object(self.build, "STAGE", stage):
            names = self.build.stage()
        self.assertFalse([n for n in names if n.startswith("mock-")])
        self.assertIn("index.html", names)
        self.assertEqual(sorted(os.listdir(stage)), ["config.json", "web"])      # assets/는 넣지 않는다
        self.assertEqual(sorted(os.listdir(os.path.join(stage, "web"))), sorted(names))
        with open(os.path.join(stage, "web", "index.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertNotIn("mock-data", page)
        self.assertEqual(page.count(webdata.PACKED_SLOT), 1)

    def test_icon_is_the_tray_picture(self):
        from tracker import tray
        from tracker.png import read_png
        data = self.build.icon_file()
        _, kind, count = struct.unpack_from("<HHH", data)
        self.assertEqual((kind, count), (1, 5))
        for i, size in enumerate((16, 24, 32, 48, 256)):
            w, h, _, _, _, bits, length, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * i)
            self.assertEqual((w, h, bits), (size % 256, size % 256, 32))
            image = data[offset:offset + length]
            if size < 256:
                self.assertEqual(image, tray.icon_resource(size))
        self.assertEqual(offset + length, len(data))
        path = os.path.join(self.top, "256.png")
        with open(path, "wb") as f:
            f.write(image)
        width, height, rows = read_png(path)
        b, g, r, a = tray.draw(256)[128 * 1024 + 512:128 * 1024 + 516]
        self.assertEqual((width, height, tuple(rows[128][512:516])), (256, 256, (r, g, b, a)))

    def test_problems_finds_what_must_not_ship(self):
        def put(rel, data=b"x"):
            path = os.path.join(self.top, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
        for rel in ("poe2-tracker.exe", "poe2-tracker-cli.exe", "_internal/config.json"):
            put(rel)
        put("_internal/web/index.html", webdata.PACKED_SLOT.encode())
        found, _ = self.build.problems(self.top, ["index.html"])
        self.assertEqual(found, [])
        for rel in ("_internal/assets/marks-53px.json", "_internal/web/mock-data.js", "_internal/runs.sqlite",
                    "_internal/gamedata/items.json", "_internal/settings.json"):
            put(rel)
        found, _ = self.build.problems(self.top, ["index.html"])
        text = "\n".join(found)
        for word in ("marks-53px", "runs.sqlite", "gamedata", "settings.json", "웹 화면 파일이 다릅니다"):
            self.assertIn(word, text)

    def test_missing_tracker_imports_ignore_other_importers(self):
        warn = os.path.join(self.top, "warn.txt")
        with open(warn, "w", encoding="utf-8") as f:
            f.write("missing module named pwd - imported by shutil (delayed, optional)\n"
                    "missing module named asyncio - imported by tracker.x (top-level), http.server (delayed)\n")
        self.assertEqual(self.build.missing_tracker_imports(warn),
                         ["missing module named asyncio - imported by tracker.x (top-level), http.server (delayed)"])


if __name__ == "__main__":
    unittest.main()
