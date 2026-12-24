"""데이터 폴더와 옛 data/ 옮기기(tracker/paths.py). 모두 임시 폴더의 가짜 기록으로 시험한다(사용자의 data/를 쓰지 않음)."""
import contextlib
import hashlib
import io
import os
import shutil
import sqlite3
import tempfile
import unittest
from unittest import mock

from tracker import paths
from tracker.store import Store


def tree_hash(top):
    """폴더 안 파일의 {상대 경로: sha256}."""
    out = {}
    for folder, _, names in os.walk(top):
        for name in names:
            full = os.path.join(folder, name)
            with open(full, "rb") as f:
                out[os.path.relpath(full, top)] = hashlib.sha256(f.read()).hexdigest()
    return out


class DataDir(unittest.TestCase):
    def test_local_app_data_by_default(self):
        env = {"LOCALAPPDATA": r"C:\Users\u\AppData\Local"}
        self.assertEqual(paths.data_dir(env), os.path.join(r"C:\Users\u\AppData\Local", "poe2-tracker"))
        self.assertFalse(paths.overridden(env))

    def test_override_for_development(self):
        env = {"LOCALAPPDATA": r"C:\L", paths.ENV: r"D:\dev\data"}
        self.assertEqual(paths.data_dir(env), os.path.abspath(r"D:\dev\data"))
        self.assertTrue(paths.overridden(env))
        self.assertFalse(paths.overridden({paths.ENV: "  "}))   # 빈 값은 없는 것으로

    def test_every_path_is_inside_the_data_dir(self):
        for name in paths.NAMES:
            self.assertEqual(os.path.dirname(paths.path(name, r"C:\d")), r"C:\d")
        self.assertEqual(paths.path("update_block", r"C:\d"), os.path.join(r"C:\d", "update-block.json"))


class OldDataCase(unittest.TestCase):
    """임시 폴더의 옛 data/(판 2개, 캡처 1개)와 아직 없는 새 데이터 폴더."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.tmp = tmp
        self.old = os.path.join(tmp, "program", "data")
        self.new = os.path.join(tmp, "Local", "poe2-tracker")
        os.makedirs(os.path.join(self.old, "captures"))
        os.makedirs(os.path.join(self.old, "gamedata", "icons"))
        store = Store(os.path.join(self.old, "runs.sqlite"), "Standard")
        store.db.executescript(
            "INSERT INTO batches (id, league, started_at) VALUES (1, 'Standard', '2026-12-09 20:00:00');"
            "INSERT INTO runs (id, area, seed, level, started_at, status, batch_id)"
            " VALUES (1, 'MapA', 1, 70, '2026-12-09 20:01:00', 'completed', 1);"
            "INSERT INTO runs (id, area, seed, level, started_at, status, batch_id)"
            " VALUES (2, 'MapB', 2, 70, '2026-12-09 20:11:00', 'completed', 1);")
        store.db.execute("INSERT INTO captures (run_id, taken_at, image, grid) VALUES (1, '2026-12-09 20:10:00', 'c1.png', '{}')")
        store.db.commit()
        store.db.close()
        self.write("captures/c1.png", b"\x89PNG fake")
        self.write("gamedata/icons/a.png", b"icon")
        self.write("settings.json", '{"league": "Standard"}'.encode())
        self.write("stats.html", "<html>통계</html>".encode())
        self.write("settings.json.part", b"half")               # 쓰다 만 파일은 옮기지 않는다
        self.write("runs.sqlite-journal", b"")                  # SQLite 보조 파일도
        self.before = tree_hash(self.old)

    def write(self, rel, data):
        path = os.path.join(self.old, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)

    def assert_old_untouched(self, note=False):
        after = tree_hash(self.old)
        if note:
            self.assertIn(paths.MOVED_NOTE, after)
            after.pop(paths.MOVED_NOTE)
        self.assertEqual(after, self.before)

    def leftovers(self):
        return [n for n in os.listdir(os.path.dirname(self.new)) if ".moving-" in n]

    def runs_in(self, folder):
        db = sqlite3.connect(os.path.join(folder, "runs.sqlite"))
        try:
            return db.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        finally:
            db.close()

    def asides(self):
        return [n for n in os.listdir(os.path.dirname(self.new)) if ".unused-" in n]

    def make_new_records(self, runs=1):
        os.makedirs(self.new, exist_ok=True)
        store = Store(os.path.join(self.new, "runs.sqlite"), "Standard")
        store.db.execute("INSERT INTO batches (id, league, started_at) VALUES (1, 'Standard', '2026-12-10 09:00:00')")
        for i in range(runs):
            store.db.execute("INSERT INTO runs (area, seed, level, started_at, status, batch_id)"
                             " VALUES ('MapZ', ?, 70, '2026-12-10 10:00:00', 'completed', 1)", (100 + i,))
        store.db.commit()
        store.db.close()
        return tree_hash(self.new)


class Migrate(OldDataCase):
    def test_copies_verifies_and_leaves_the_old_folder(self):
        counts = paths.migrate(self.old, self.new, clock=lambda: "2026-12-10 12:00:00")
        self.assertEqual(counts, {"files": 5, "runs": 2, "captures": 1, "aside": None})
        self.assert_old_untouched(note=True)
        moved = tree_hash(self.new)
        self.assertEqual(sorted(moved), sorted(["captures" + os.sep + "c1.png", "gamedata" + os.sep + "icons"
                                                + os.sep + "a.png", "settings.json", "stats.html", "runs.sqlite"]))
        for rel in ("settings.json", "stats.html", os.path.join("captures", "c1.png")):
            self.assertEqual(moved[rel], self.before[rel])
        store = Store(os.path.join(self.new, "runs.sqlite"), "Standard")
        self.assertEqual(store.open_batch(), 1)
        self.assertEqual(store.db.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 2)
        store.db.close()
        with open(os.path.join(self.old, paths.MOVED_NOTE), encoding="utf-8") as f:
            note = f.read()
        self.assertIn(self.new, note)
        self.assertIn("판 2개, 캡처 1개", note)
        self.assertEqual(self.leftovers(), [])

    def test_runs_only_once(self):
        paths.migrate(self.old, self.new)
        self.assertIsNone(paths.migrate(self.old, self.new))    # 안내 파일이 있다
        os.remove(os.path.join(self.old, paths.MOVED_NOTE))
        with self.assertRaises(paths.Conflict):                 # 안내 파일이 없어졌는데 양쪽에 기록이 있다: 묻는다
            paths.migrate(self.old, self.new)

    def test_nothing_to_move(self):
        self.assertIsNone(paths.migrate(os.path.join(self.tmp, "none"), self.new))
        self.assertIsNone(paths.migrate(self.old, self.old))
        self.assertFalse(os.path.exists(self.new))

    def test_empty_new_folder_is_filled(self):
        os.makedirs(self.new)
        self.assertEqual(paths.migrate(self.old, self.new)["runs"], 2)

    def test_copy_failure_keeps_the_old_folder_and_makes_no_new_one(self):
        real = shutil.copy2

        def fail_on_icon(src, dst, *a, **kw):
            if src.endswith("a.png"):
                raise PermissionError(13, "다른 프로그램이 쓰는 중")
            return real(src, dst, *a, **kw)
        with mock.patch.object(paths.shutil, "copy2", fail_on_icon):
            with self.assertRaises(paths.MigrationError):
                paths.migrate(self.old, self.new)
        self.assertFalse(os.path.exists(self.new))
        self.assertEqual(self.leftovers(), [])
        self.assert_old_untouched()

    def test_records_written_during_the_copy_stop_the_move(self):
        real = paths._copy_db

        def copy_then_write(src, dst):
            real(src, dst)
            db = sqlite3.connect(src)       # 옛 watch가 그 사이에 판을 하나 더 썼다
            db.execute("INSERT INTO runs (id, area, seed, level, started_at, status, batch_id)"
                       " VALUES (3, 'MapC', 3, 70, '2026-12-09 20:30:00', 'active', 1)")
            db.commit()
            db.close()
        with mock.patch.object(paths, "_copy_db", copy_then_write):
            with self.assertRaisesRegex(paths.MigrationError, "기록 수가 다릅니다"):
                paths.migrate(self.old, self.new)
        self.assertFalse(os.path.exists(self.new))
        self.assertEqual(self.leftovers(), [])

    def test_changed_file_stops_the_move(self):
        real = paths._copy_tree

        def copy_then_change(old, stage):
            real(old, stage)
            with open(os.path.join(stage, "settings.json"), "ab") as f:
                f.write(b" ")
        with mock.patch.object(paths, "_copy_tree", copy_then_change):
            with self.assertRaisesRegex(paths.MigrationError, "settings.json"):
                paths.migrate(self.old, self.new)
        self.assertFalse(os.path.exists(self.new))

    def test_another_process_that_finishes_first_wins(self):
        real = paths.verify

        def other_finishes(old, stage):
            counts = real(old, stage)
            shutil.copytree(stage, self.new)    # 다른 watch가 같은 기록을 먼저 옮겨 놓았다(안내 파일은 아직)
            with open(os.path.join(self.new, "other.txt"), "w", encoding="utf-8") as f:
                f.write("먼저 옮긴 쪽")
            return counts
        with mock.patch.object(paths, "verify", other_finishes):
            self.assertIsNone(paths.migrate(self.old, self.new))
        self.assertTrue(os.path.exists(os.path.join(self.new, "other.txt")))  # 먼저 옮긴 것을 덮지 않는다
        self.assertEqual(self.leftovers(), [])
        self.assertFalse(os.path.exists(os.path.join(self.old, paths.MOVED_NOTE)))

    def test_migrate_old_uses_the_program_folder_and_skips_when_overridden(self):
        program = os.path.dirname(self.old)
        local = os.path.join(self.tmp, "Local")
        lines = []
        self.assertIsNone(paths.migrate_old(program, lines.append, {paths.ENV: self.new, "LOCALAPPDATA": local}))
        self.assertFalse(os.path.exists(self.new))
        counts = paths.migrate_old(program, lines.append, {"LOCALAPPDATA": local})
        self.assertEqual(counts["runs"], 2)
        self.assertTrue(os.path.isfile(os.path.join(self.new, "runs.sqlite")))
        self.assertIn(self.new, lines[0])

    # ---- 새 폴더가 먼저 생겨 있을 때(PR #20 리뷰)

    def test_review_two_steps_an_empty_new_folder_does_not_hide_the_old_records(self):
        local = os.path.join(self.tmp, "Local")
        env = {"LOCALAPPDATA": local}
        # 1. 옛 data/가 없는 사본(worktree 등)에서 명령을 한 번 실행: 새 폴더와 빈 runs.sqlite가 생긴다
        other = os.path.join(self.tmp, "worktree")
        os.makedirs(other)
        self.assertIsNone(paths.migrate_old(other, print, env))
        Store(paths.path("db", paths.data_dir(env)), "Standard").db.close()
        self.assertEqual(self.runs_in(self.new), 0)
        # 2. 기록이 있는 저장소에서 실행: 옮긴다(빈 새 폴더는 옆으로 치움)
        lines = []
        counts = paths.migrate_old(os.path.dirname(self.old), lines.append, env)
        self.assertEqual(counts["runs"], 2)
        self.assertEqual(self.runs_in(self.new), 2)
        self.assertTrue(os.path.exists(os.path.join(self.old, paths.MOVED_NOTE)))
        self.assertEqual(len(self.asides()), 1)
        self.assertEqual(counts["aside"], os.path.join(os.path.dirname(self.new), self.asides()[0]))
        self.assertEqual(self.runs_in(counts["aside"]), 0)          # 치운 폴더는 지우지 않는다
        self.assertTrue(any("이름을 바꿔" in line for line in lines))
        self.assert_old_untouched(note=True)

    def test_new_folder_with_only_downloads_and_logs_is_set_aside(self):
        for rel in ("gamedata/items.json", "logs/stats.log", "stats/index.html", "guide-browser/Default/Prefs"):
            path = os.path.join(self.new, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write("x")
        self.assertFalse(paths.has_records(paths.records(self.new)))
        counts = paths.migrate(self.old, self.new)
        self.assertEqual(counts["runs"], 2)
        self.assertTrue(os.path.isfile(os.path.join(counts["aside"], "gamedata", "items.json")))

    def test_records_on_both_sides_stop_and_change_nothing(self):
        new_before = self.make_new_records(runs=3)
        with self.assertRaises(paths.Conflict) as caught:
            paths.migrate(self.old, self.new)
        err = caught.exception
        self.assertEqual((err.old_records["runs"], err.new_records["runs"]), (2, 3))
        text = "\n".join(paths.conflict_lines(err))
        self.assertIn(self.old, text)
        self.assertIn(self.new, text)
        self.assertIn("판 2개", text)
        self.assertIn("판 3개", text)
        self.assert_old_untouched()
        self.assertEqual(tree_hash(self.new), new_before)
        self.assertEqual(self.leftovers() + self.asides(), [])

    def test_settings_alone_count_as_records(self):
        os.makedirs(self.new)
        with open(os.path.join(self.new, "settings.json"), "w") as f:
            f.write("{}")
        with self.assertRaises(paths.Conflict):
            paths.migrate(self.old, self.new)

    # 지운 액트 스톱워치(2026-12-15), 가이드·빌드 분석(2026-12-22)이 남긴 파일. 프로그램은 쓰지도 지우지도 않는다
    LEFTOVERS = {"stopwatch.json": '{"status": "paused"}'.encode(), "stopwatch-history.jsonl": b'{"total": 100}\n',
                 "guides/library.json": b'{"passive": []}', "guides/passive-1.png": b"\x89PNG",
                 "guide-browser/Default/Preferences": b"{}", "analyses/a.json": b"{}", "stats.html": b"<html>"}

    def test_leftovers_of_removed_features_are_not_records_and_are_kept(self):
        """지운 기능의 파일만 있는 새 폴더는 기록이 없는 폴더다. 옮길 때 옆으로 치울 뿐 그 파일은 지우지 않는다."""
        for name, data in self.LEFTOVERS.items():
            os.makedirs(os.path.dirname(os.path.join(self.new, name)), exist_ok=True)
            with open(os.path.join(self.new, name), "wb") as f:
                f.write(data)
        rec = paths.records(self.new)
        self.assertFalse(paths.has_records(rec))
        self.assertEqual(paths.describe(rec), "판 0개, 캡처 0개, 서판·경로석 0개, 설정 없음")
        counts = paths.migrate(self.old, self.new, clock=lambda: "2026-12-10 12:00:00")
        self.assertIsNotNone(counts["aside"])
        for name, data in self.LEFTOVERS.items():
            with open(os.path.join(counts["aside"], name), "rb") as f:
                self.assertEqual(f.read(), data)

    def test_leftovers_of_removed_features_still_move_with_old_data(self):
        """옛 data/에 남은 지운 기능의 파일도 다른 파일과 같이 바이트까지 같게 옮긴다(이름으로 가르지 않는다)."""
        for name, data in self.LEFTOVERS.items():
            self.write(name, data)
        counts = paths.migrate(self.old, self.new, clock=lambda: "2026-12-10 12:00:00")
        self.assertEqual(counts["files"], 4 + len(self.LEFTOVERS))      # 기본 5개 중 stats.html은 겹친다
        for name, data in self.LEFTOVERS.items():
            with open(os.path.join(self.new, name), "rb") as f:
                self.assertEqual(f.read(), data)

    def test_user_keeps_the_new_folder(self):
        self.make_new_records()
        paths.keep_new(self.old, self.new, clock=lambda: "2026-12-10 12:00:00")
        with open(os.path.join(self.old, paths.MOVED_NOTE), encoding="utf-8") as f:
            note = f.read()
        self.assertIn("옮기지 않았습니다", note)
        self.assertIn("판 2개", note)
        self.assertIsNone(paths.migrate(self.old, self.new))       # 다시 묻지 않는다
        self.assertEqual(self.runs_in(self.new), 1)
        self.assert_old_untouched(note=True)

    def test_user_takes_the_old_folder(self):
        self.make_new_records()
        counts = paths.use_old(self.old, self.new)
        self.assertEqual(counts["runs"], 2)
        self.assertEqual(self.runs_in(self.new), 2)
        self.assertEqual(self.runs_in(counts["aside"]), 1)          # 새 폴더의 기록은 옆에 그대로
        self.assert_old_untouched(note=True)

    def test_taking_the_old_folder_puts_the_new_one_back_when_the_copy_fails(self):
        before = self.make_new_records()
        with mock.patch.object(paths, "_copy_db", side_effect=sqlite3.OperationalError("disk I/O error")):
            with self.assertRaises(paths.MigrationError):
                paths.use_old(self.old, self.new)
        self.assertEqual(tree_hash(self.new), before)
        self.assertEqual(self.asides(), [])

    def test_old_folder_without_records_is_not_moved(self):
        shutil.rmtree(self.old)
        self.write("gamedata/items.json", b"{}")
        self.assertIsNone(paths.migrate(self.old, self.new))
        self.assertFalse(os.path.exists(self.new))

    def test_old_folder_with_only_guide_images_is_not_moved(self):
        """지운 가이드의 이미지만 있는 옛 폴더는 기록이 없는 폴더라 옮기지 않는다(그대로 남는다)."""
        shutil.rmtree(self.old)
        self.write("guides/library.json", b'{"passive": []}')
        self.assertIsNone(paths.migrate(self.old, self.new))
        self.assertFalse(os.path.exists(self.new))
        self.assertTrue(os.path.isfile(os.path.join(self.old, "guides", "library.json")))

    def test_open_guide_browser_stops_with_a_clear_reason(self):
        self.write("guide-browser/lockfile", b"")
        self.before = tree_hash(self.old)
        real = shutil.copy2

        def locked(src, dst, *a, **kw):
            if "guide-browser" in src:
                raise PermissionError(13, "다른 프로세스가 파일을 사용 중")
            return real(src, dst, *a, **kw)
        with mock.patch.object(paths.shutil, "copy2", locked):
            with self.assertRaisesRegex(paths.MigrationError, "가이드 창"):
                paths.migrate(self.old, self.new)
        self.assertFalse(os.path.exists(self.new))
        self.assert_old_untouched()


class PrepareDataDir(OldDataCase):
    """명령의 처음(tracker.__main__.prepare_data_dir): 양쪽에 기록이 있으면 묻고, 고른 대로 한다."""

    def run_prepare(self, choice):
        from tracker import __main__ as cli
        program = os.path.dirname(self.old)
        os.makedirs(os.path.join(program, ".git"), exist_ok=True)       # 저장소 본체처럼
        env = {k: v for k, v in os.environ.items() if k != paths.ENV}
        env["LOCALAPPDATA"] = os.path.join(self.tmp, "Local")
        asked = []
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(cli, "ROOT", program), \
                contextlib.redirect_stdout(io.StringIO()):
            cli.prepare_data_dir(ask=lambda err: asked.append(err) or choice)
        return asked

    def test_choose_old(self):
        self.make_new_records()
        self.assertEqual(len(self.run_prepare("old")), 1)
        self.assertEqual(self.runs_in(self.new), 2)
        self.assertEqual(len(self.asides()), 1)

    def test_choose_new(self):
        self.make_new_records()
        self.run_prepare("new")
        self.assertEqual(self.runs_in(self.new), 1)
        self.assertTrue(os.path.exists(os.path.join(self.old, paths.MOVED_NOTE)))
        self.assertEqual(self.run_prepare("old"), [])        # 다시 묻지 않는다

    def test_no_choice_stops(self):
        before = self.make_new_records()
        with self.assertRaises(SystemExit):
            self.run_prepare(None)
        self.assertEqual(tree_hash(self.new), before)
        self.assert_old_untouched()

    def test_no_question_when_only_the_old_folder_has_records(self):
        self.assertEqual(self.run_prepare("new"), [])
        self.assertEqual(self.runs_in(self.new), 2)

class HotJournal(unittest.TestCase):
    """예전 watch가 쓰는 도중 강제로 꺼져 runs.sqlite-journal(hot journal)이 남은 경우."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.old = os.path.join(tmp, "program", "data")
        self.new = os.path.join(tmp, "Local", "poe2-tracker")
        os.makedirs(self.old)
        db = os.path.join(self.old, "runs.sqlite")
        store = Store(db, "Standard")
        store.db.executescript(
            "INSERT INTO batches (id, league, started_at) VALUES (1, 'Standard', 't');"
            "INSERT INTO runs (id, area, seed, level, started_at, status, batch_id) VALUES (1, 'MapA', 1, 70, 't', 'completed', 1);"
            "INSERT INTO runs (id, area, seed, level, started_at, status, batch_id) VALUES (2, 'MapB', 2, 70, 't', 'completed', 1);")
        store.db.commit()
        store.db.close()
        # 다른 프로세스가 커밋하지 않은 채 죽는다: 파일에 쓴 페이지와 되돌릴 journal이 남는다
        code = ("import os, sqlite3, sys\n"
                "c = sqlite3.connect(sys.argv[1])\n"
                "c.execute('PRAGMA cache_size=1')\n"
                "c.execute('BEGIN')\n"
                "c.executemany(\"INSERT INTO runs (area, seed, level, started_at, status, batch_id) VALUES (?, 0, 1, 't', 'x', 1)\","
                " [('x' * 500,)] * 2000)\n"
                "os._exit(0)\n")
        import subprocess
        import sys
        subprocess.run([sys.executable, "-c", code, db], check=True)
        self.journal = db + "-journal"
        self.assertTrue(os.path.getsize(self.journal) > 0)
        self.before = tree_hash(self.old)
        with self.assertRaises(sqlite3.OperationalError):     # 읽기 전용으로는 열리지 않는다(되돌릴 수 없음)
            ro = paths._open_ro(db)
            try:
                ro.execute("SELECT COUNT(*) FROM runs").fetchone()
            finally:
                ro.close()

    def test_moves_the_committed_records_without_touching_the_original(self):
        counts = paths.migrate(self.old, self.new)
        self.assertEqual(counts["runs"], 2)                 # 커밋된 판만
        after = tree_hash(self.old)
        after.pop(paths.MOVED_NOTE)
        self.assertEqual(after, self.before)                # 원본 DB와 journal 그대로
        self.assertFalse(os.path.exists(os.path.join(self.new, "runs.sqlite-journal")))
        self.assertEqual(paths.records(self.old)["runs"], 2)


class DevCopy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = {"LOCALAPPDATA": os.path.join(self.tmp, "Local")}

    def test_repository_itself_is_fine(self):
        os.makedirs(os.path.join(self.tmp, ".git"))
        self.assertIsNone(paths.dev_copy_problem(self.tmp, self.env))

    def test_worktree_and_copies_stop_without_a_test_data_folder(self):
        self.assertIn(paths.ENV, paths.dev_copy_problem(self.tmp, self.env))            # 사본(.git 없음)
        with open(os.path.join(self.tmp, ".git"), "w") as f:
            f.write("gitdir: C:/repo/.git/worktrees/x\n")
        self.assertIn("worktree", paths.dev_copy_problem(self.tmp, self.env))          # worktree(.git이 파일)
        self.assertIsNone(paths.dev_copy_problem(self.tmp, dict(self.env, **{paths.ENV: self.tmp})))
        self.assertIsNone(paths.dev_copy_problem(self.tmp, self.env, frozen=True))     # 실행 파일


def dacl_protected(path):
    """그 폴더가 위 폴더의 허용 목록 상속을 끊었는지(SE_DACL_PROTECTED)."""
    import ctypes
    from ctypes import wintypes
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD,
                                             ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                             ctypes.POINTER(ctypes.c_void_p)]
    advapi.GetSecurityDescriptorControl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.WORD),
                                                    ctypes.POINTER(wintypes.DWORD)]
    sd = ctypes.c_void_p()
    err = advapi.GetNamedSecurityInfoW(path, 1, 0x4, None, None, None, None, ctypes.byref(sd))   # DACL
    assert err == 0, err
    control, rev = wintypes.WORD(), wintypes.DWORD()
    advapi.GetSecurityDescriptorControl(sd, ctypes.byref(control), ctypes.byref(rev))
    ctypes.windll.kernel32.LocalFree(sd)
    return bool(control.value & 0x1000)


@unittest.skipUnless(os.name == "nt", "Windows에서만")
class StageFolder(unittest.TestCase):
    def test_migration_stage_inherits_the_folder_acl(self):
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            stage = paths.make_dir_inherited(os.path.join(tmp, "poe2-tracker.moving-"))
            self.assertTrue(os.path.isdir(stage))
            self.assertFalse(dacl_protected(stage))      # 위 폴더의 허용 목록(사용자 본인)을 상속한다
            self.assertNotEqual(stage, paths.make_dir_inherited(os.path.join(tmp, "poe2-tracker.moving-")))
            if sys.version_info >= (3, 12, 4):          # 피한 까닭: mkdtemp는 상속을 끊는다
                self.assertTrue(dacl_protected(tempfile.mkdtemp(dir=tmp)))


if __name__ == "__main__":
    unittest.main()
