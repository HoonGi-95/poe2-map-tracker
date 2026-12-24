"""프로그램 안에서 업데이트(docs/distribution.md). GitHub에는 요청하지 않는다: 릴리스 정보와 파일은 127.0.0.1의 가짜 서버가 준다.
프로그램 폴더는 임시 폴더의 가짜 설치이고, 새 버전을 켜는 일은 가짜로 바꾼다."""
import hashlib
import http.server
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from types import SimpleNamespace
from unittest import mock

import tracker
from tracker import __main__ as main
from tracker import overlay_view as view
from tracker import paths, selfupdate, settings, tray
from tracker import update_files as uf

IN_MAP = {"recording": True, "in_map": True,
          "last_run": {"id": 1, "area": "MapA", "status": "active", "captures": 0, "started_at": "", "ended_at": None}}
UNCAPTURED = {"recording": True, "in_map": False, "at_home": True,
              "last_run": {"id": 1, "area": "MapA", "status": "completed", "captures": 0, "started_at": "", "ended_at": "1"}}
IDLE = {"recording": False, "in_map": False, "at_home": True, "last_run": None}
PREFIX = "https://github.com/o/r/releases/download/"
FILES = {"poe2-tracker/poe2-tracker.exe": b"new gui", "poe2-tracker/poe2-tracker-cli.exe": b"new cli",
         "poe2-tracker/_internal/config.json": b"{}", "poe2-tracker/_internal/web/index.html": b"<p>"}


def zipped(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(zipfile.ZipInfo(name), data)
    return out.getvalue()


def release(tag="v0.2.0", prefix=PREFIX, data=b"x" * 10, **more):
    version = tag.lstrip("v")
    name = f"poe2-tracker-{version}.zip"
    asset = {"name": name, "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
             "browser_download_url": f"{prefix}{tag}/{name}"}
    return dict({"tag_name": tag, "draft": False, "prerelease": False, "assets": [asset]}, **more)


class Versions(unittest.TestCase):
    def test_numbers_are_compared_part_by_part(self):
        for tag, now, expected in (("v0.1.1", "0.1.0", True), ("v0.2.0", "0.1.1", True), ("v0.1.1", "0.2.0", False),
                                   ("0.1.10", "0.1.9", True), ("v1", "0.9.9", True),
                                   ("v0.1.0", "0.1.0", False), ("v0.1", "0.1.0", False), ("v0.0.9", "0.1.0", False),
                                   ("v0.2.0-beta", "0.1.0", False), ("latest", "0.1.0", False), ("", "0.1.0", False),
                                   (None, "0.1.0", False), ("v0.2.0", "?", False), ("v٣.0", "0.1.0", False)):
            self.assertEqual(uf.newer(tag, now), expected, (tag, now))

    def test_draft_and_prerelease_are_ignored(self):
        self.assertEqual(uf.find_update(release(), "0.1.0", PREFIX)["version"], "0.2.0")
        for more in ({"draft": True}, {"prerelease": True}):
            self.assertIsNone(uf.find_update(release(**more), "0.1.0", PREFIX))
        for odd in (None, [], {}, {"tag_name": 3}):
            self.assertIsNone(uf.find_update(odd, "0.1.0", PREFIX))

    def test_only_the_exact_asset_address_is_accepted(self):
        good = release()["assets"][0]
        self.assertEqual(uf.find_update(release(), "0.1.0", PREFIX)["asset"]["url"], good["browser_download_url"])
        for change in ({"browser_download_url": "https://evil.example/releases/download/v0.2.0/poe2-tracker-0.2.0.zip"},
                       {"browser_download_url": PREFIX.replace("/o/", "/x/") + "v0.2.0/poe2-tracker-0.2.0.zip"},
                       {"browser_download_url": PREFIX + "../../../x/v0.2.0/poe2-tracker-0.2.0.zip"},
                       {"browser_download_url": good["browser_download_url"].replace("https", "http")},
                       {"digest": None}, {"digest": "md5:1"}, {"size": 0}, {"size": "10"}, {"size": uf.MAX_ZIP + 1},
                       {"name": "other.zip"}):
            found = uf.find_update(release(assets=[dict(good, **change)]), "0.1.0", PREFIX)
            self.assertEqual(found, {"version": "0.2.0", "asset": None}, change)     # 알리기는 하되 페이지만 연다


class Server(unittest.TestCase):
    """가짜 GitHub."""

    def setUp(self):
        self.answers, self.seen = {}, []
        case = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                case.seen.append((self.path, dict(self.headers)))
                code, body, headers = case.answers.get(self.path, (404, b"", {}))
                self.send_response(code)
                for k, v in dict({"Content-Length": str(len(body))}, **headers).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_port}"
        self.cfg = {"user_agent": "poe2-tracker/test", "update": {
            "repository": "o/r", "api_url": self.base + "/repos/{repository}/releases/latest",
            "download_url": self.base + "/{repository}/releases/download/", "page_url": "https://github.com/{repository}/releases"}}
        self.prefix = uf.source(self.cfg)[1]
        self.top = tempfile.mkdtemp(prefix="poe2 업데이트-")
        self.addCleanup(shutil.rmtree, self.top, True)
        self.work = os.path.join(self.top, "data", "update")
        self.install = os.path.join(self.top, "poe2-tracker")
        os.makedirs(os.path.join(self.install, "_internal"))
        for exe in uf.EXES:
            self.write(os.path.join(self.install, exe), "old")

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, *parts):
        with open(os.path.join(self.top, *parts), encoding="utf-8") as f:
            return f.read()

    def serve(self, data, **asset):
        """릴리스와 zip을 올리고 확인까지 한 정보."""
        rel = release(prefix=self.prefix, data=data)
        rel["assets"][0].update(asset)
        self.answers["/repos/o/r/releases/latest"] = (200, json.dumps(rel).encode(), {})
        self.answers["/o/r/releases/download/v0.2.0/poe2-tracker-0.2.0.zip"] = (200, data, {})
        return uf.check(self.cfg, "0.1.0")

    def fetch(self, info):
        return uf.fetch(self.cfg, info, self.install, self.work)

    def beside(self):
        return sorted(n for n in os.listdir(self.top) if n != "data")


class Check(Server):
    def test_one_request_that_tells_nothing_about_the_user(self):
        info = self.serve(zipped(FILES))
        self.assertEqual(info["version"], "0.2.0")
        self.assertEqual(len(self.seen), 1)
        headers = self.seen[0][1]
        self.assertEqual({k: v for k, v in headers.items() if k not in ("Host", "Connection")},
                         {"User-Agent": "poe2-tracker/test", "Accept": "application/vnd.github+json", "Accept-Encoding": "identity"})

    def test_failure_is_logged_and_not_repeated(self):
        for answer in ((403, b"{}", {}), (200, b"not json", {}), (500, b"", {})):
            self.answers["/repos/o/r/releases/latest"] = answer
            self.seen.clear()
            logs = []
            self.assertEqual(uf.check_main(self.cfg, logs.append), 1)
            self.assertEqual((len(self.seen), len(logs)), (1, 1))

    def test_unreachable(self):
        self.cfg["update"]["api_url"] = "http://127.0.0.1:9/x"
        self.assertEqual(uf.check_main(self.cfg, lambda text: None), 1)

    def test_found_line(self):
        info = self.serve(zipped(FILES))
        with mock.patch("builtins.print") as out, mock.patch("tracker.__version__", "0.1.1"):
            self.assertEqual(uf.check_main(self.cfg, None), 0)
        self.assertEqual(json.loads(out.call_args.args[0].removeprefix(uf.FOUND)), info)


class Fetch(Server):
    def test_staged_beside_the_program(self):
        shown = []
        info = self.serve(zipped(FILES))
        staged = uf.fetch(self.cfg, info, self.install, self.work, lambda done, total: shown.append((done, total)))
        self.assertEqual(os.path.dirname(staged), self.top)
        self.assertEqual(self.read(staged, "poe2-tracker.exe"), "new gui")
        self.assertEqual(self.read("poe2-tracker", "poe2-tracker.exe"), "old")
        self.assertEqual(shown[-1], (info["asset"]["size"],) * 2)
        self.assertEqual([n.partition("-")[0] for n in os.listdir(self.work)], ["staged"])     # zip은 지웠다

    def refused(self, info, text):
        with self.assertRaises(uf.UpdateError) as caught:
            self.fetch(info)
        self.assertIn(text, str(caught.exception))
        self.assertEqual(self.beside(), ["poe2-tracker"])
        self.assertEqual(os.listdir(self.work) if os.path.isdir(self.work) else [], [])
        self.assertEqual(self.read("poe2-tracker", "poe2-tracker.exe"), "old")

    def test_wrong_hash_or_size_is_deleted(self):
        data = zipped(FILES)
        self.refused(self.serve(data, digest="sha256:" + "0" * 64), "SHA-256")
        self.refused(self.serve(data, size=len(data) + 1), "크기")
        self.refused(self.serve(data, size=len(data) - 1), "크기")

    def test_entries_that_leave_the_folder_are_refused(self):
        for name in ("poe2-tracker/../evil.txt", "../evil.txt", "/evil.txt", "C:/evil.txt", "poe2-tracker/C:/evil.txt",
                     "poe2-tracker/a:b", "poe2-tracker/.. /evil.txt", "poe2-tracker//evil.txt", "other/evil.txt"):
            self.refused(self.serve(zipped(dict(FILES, **{name: b"x"}))), "벗어나는")

    def test_zip_must_hold_this_program(self):
        for drop in ("poe2-tracker/poe2-tracker.exe", "poe2-tracker/poe2-tracker-cli.exe"):
            self.refused(self.serve(zipped({k: v for k, v in FILES.items() if k != drop})), "달라")
        self.refused(self.serve(zipped(dict(FILES, **{"poe2-tracker/more.dll": b"x"}))), "달라")
        self.refused(self.serve(b"not a zip"), "풀지 못했습니다")

    def test_redirect_to_another_host_is_refused(self):
        info = self.serve(zipped(FILES))
        path = "/o/r/releases/download/v0.2.0/poe2-tracker-0.2.0.zip"
        for target in ("http://localhost:9/x", "https://githubusercontent.com.evil.example/x", "http://a.githubusercontent.com/x"):
            self.answers[path] = (302, b"", {"Location": target})
            self.refused(info, "GitHub가 아닌 곳")
        self.answers["/file"] = (200, zipped(FILES), {})
        self.answers[path] = (302, b"", {"Location": self.base + "/file"})
        self.assertTrue(self.fetch(info))

    def test_address_outside_the_repository_is_not_requested(self):
        info = self.serve(zipped(FILES))
        self.seen.clear()
        info["asset"]["url"] = self.base + "/x/r/releases/download/v0.2.0/poe2-tracker-0.2.0.zip"
        self.refused(info, "저장소의 릴리스가 아니라")
        self.assertEqual(self.seen, [])

    def test_folder_that_must_not_be_replaced(self):
        info = self.serve(zipped(FILES))
        self.seen.clear()
        self.write(os.path.join(self.install, "내 메모.txt"), "x")
        self.refused(info, "다른 파일")
        os.remove(os.path.join(self.install, "내 메모.txt"))
        with mock.patch.object(uf, "_can_rename", lambda folder: False):
            self.refused(info, "권한")
        real = os.mkdir

        def mkdir(path, *args):
            if "-new-" in path:
                raise PermissionError("시험")
            return real(path, *args)
        with mock.patch("os.mkdir", mkdir):
            self.refused(info, "쓸 수 없습니다")
        self.assertEqual(self.seen, [])     # 받기 전에 안다


class Swap(Server):
    def setUp(self):
        super().setUp()
        self.new = self.fetch(self.serve(zipped(FILES)))
        self.old = self.install + "-old-0.1.0"
        self.launched = []
        self.job = {"target": self.install, "new": self.new, "old": self.old, "exe": "poe2-tracker.exe", "args": ["watch"],
                    "version": "0.2.0", "origin": "tray", "work": self.work,
                    "listing": os.path.join(os.path.dirname(self.work), "update-old.json")}
        self.listing = self.job["listing"]

    def launch(self, folder, exe, args):
        with open(os.path.join(folder, exe), encoding="utf-8") as f:
            self.launched.append((os.path.basename(folder), f.read(), args))

    def apply(self, **kw):
        kw.setdefault("launch", self.launch)
        return uf.apply(self.job, seconds=0.3, log=lambda text: None, **kw)

    def test_replaced_and_old_kept(self):
        self.assertEqual(self.apply()["state"], "done")
        self.assertEqual(self.launched, [("poe2-tracker", "new gui", ["watch"])])
        self.assertEqual(self.beside(), ["poe2-tracker", "poe2-tracker-old-0.1.0"])
        self.assertEqual(self.read(self.old, "poe2-tracker.exe"), "old")
        self.assertEqual(json.loads(self.read(self.work, uf.RESULT))["state"], "done")

    def failed(self, **kw):
        self.assertEqual(self.apply(**kw)["state"], "failed")
        self.assertEqual(self.launched, [("poe2-tracker", "old", ["watch"])])
        self.assertEqual(self.read(self.install, "poe2-tracker.exe"), "old")
        self.assertFalse(os.path.exists(self.old))
        self.assertEqual(json.loads(self.read(self.work, uf.RESULT))["state"], "failed")
        self.assertEqual(selfupdate.read_old(self.listing), [])

    def test_helper_still_running(self):
        def rename(src, dst):
            raise AssertionError("폴더를 건드리면 안 된다")
        self.failed(released=False, rename=rename)
        self.assertIn("도우미", json.loads(self.read(self.work, uf.RESULT))["text"])

    def make(self, name, *files):
        path = os.path.join(os.path.dirname(self.install), name)
        for file in ("poe2-tracker.exe", "_internal/a.dll", *files):
            os.makedirs(os.path.dirname(os.path.join(path, file)), exist_ok=True)
            self.write(os.path.join(path, file), name)
        return path

    def test_only_the_previous_version_made_by_an_update_is_kept(self):
        listed = [self.make("poe2-tracker-old-0.0.8"), self.make("poe2-tracker-old-0.0.9"),
                  self.make("poe2-tracker-old-0.0.7", "memo.txt")]          # 사용자가 다른 파일을 넣은 폴더
        self.make("poe2-tracker-old-1222")                                  # 사용자가 손으로 만든 폴더
        selfupdate.write_old(self.listing, listed)
        self.apply()
        self.assertEqual(selfupdate.read_old(self.listing), listed + [self.old])
        with mock.patch.object(sys, "executable", os.path.join(self.install, "poe2-tracker.exe")):
            selfupdate.remove_older(self.listing, self.old)
        self.assertEqual(self.beside(), ["poe2-tracker", "poe2-tracker-old-0.0.7", "poe2-tracker-old-0.1.0",
                                         "poe2-tracker-old-1222"])
        self.assertEqual(selfupdate.read_old(self.listing), [listed[2], self.old])

    def test_running_folder_and_a_busy_folder_are_left_for_the_next_update(self):
        running, busy = self.make("poe2-tracker-old-0.0.8"), self.make("poe2-tracker-old-0.0.9")
        selfupdate.write_old(self.listing, [running, busy, self.old])
        with mock.patch.object(sys, "executable", os.path.join(running, "poe2-tracker.exe")):
            with mock.patch.object(selfupdate.os, "rename", side_effect=PermissionError("쓰는 중")):
                selfupdate.remove_older(self.listing, self.old)
            self.assertEqual(self.read(busy, "_internal", "a.dll"), "poe2-tracker-old-0.0.9")     # 반만 지워지지 않는다
            self.assertEqual(selfupdate.read_old(self.listing), [running, busy])
            selfupdate.remove_older(self.listing, self.old)
        self.assertFalse(os.path.exists(busy))
        self.assertTrue(os.path.exists(running))

    def test_updating_a_folder_that_was_an_old_one(self):
        selfupdate.write_old(self.listing, [self.install])
        self.apply()
        self.assertEqual(selfupdate.read_old(self.listing), [self.old])     # 이제 쓰는 폴더라 지울 목록에서 뺀다

    def test_broken_list_deletes_nothing(self):
        for text in ("{", "{}", "[1, \"poe2-tracker-old-1\"]"):
            self.write(self.listing, text)
            self.assertEqual(selfupdate.older(self.listing, self.old), [])

    @unittest.skipUnless(sys.platform == "win32", "Windows 전용")
    def test_program_folder_in_use(self):
        with open(os.path.join(self.install, "poe2-tracker.exe"), encoding="utf-8"):     # 파이썬의 open은 이름 바꾸기를 막는다
            self.failed()

    def test_second_rename_fails(self):
        def rename(src, dst):
            if src == self.new:
                raise PermissionError("시험")
            os.rename(src, dst)
        self.failed(rename=rename)

    def test_new_program_does_not_start(self):
        def launch(folder, exe, args):
            self.launch(folder, exe, args)
            if self.launched[-1][1] == "new gui":
                self.launched.pop()
                raise OSError("시험")
        self.failed(launch=launch)

    def test_waiting_for_a_folder_that_is_released(self):
        tries = []

        def rename(src, dst):
            tries.append(src)
            if len(tries) < 3:
                raise PermissionError("아직")
        uf.move("a", "b", 5, rename, sleep=lambda s: None)
        self.assertEqual(len(tries), 3)

    def test_result_is_told_once_and_leftovers_are_removed(self):
        self.apply()
        with mock.patch.object(selfupdate, "__version__", "0.2.0"):
            self.assertEqual(selfupdate.take_result(self.work)["version"], "0.2.0")
            self.assertIsNone(selfupdate.take_result(self.work))
        selfupdate.clean_up(self.work, tries=1)
        self.assertFalse(os.path.exists(self.work))
        self.assertEqual(self.beside(), ["poe2-tracker", "poe2-tracker-old-0.1.0"])     # 예전 것은 남는다

    def test_unused_new_folder_is_removed_later(self):
        selfupdate.clean_up(self.work, tries=1)
        self.assertEqual(self.beside(), ["poe2-tracker"])


@unittest.skipUnless(sys.platform == "win32", "Windows 전용")
class Leaving(unittest.TestCase):
    """끝내면서 관리자 권한 도우미를 기다리는 것. 도우미는 보통 권한의 가짜 프로세스다(진짜 UAC 없음)."""

    def child(self, seconds):
        p = subprocess.Popen([sys.executable, "-c", f"import time; time.sleep({seconds})"], stdin=subprocess.DEVNULL,
                             creationflags=0x08000000)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    def released(self, seconds, limit):
        from tracker.hotkeys import HotkeyLoop
        helper, link, loop = self.child(seconds), SimpleNamespace(gone=threading.Event()), HotkeyLoop([])
        loop.attach(link)
        loop._drop_remote("시험")       # 놓은 도우미도 기다린다
        threading.Thread(target=lambda: (helper.wait(), link.gone.set()), daemon=True).start()
        said = SimpleNamespace(stdin=mock.Mock())
        updater = selfupdate.Updater({"version": "0.2.0", "asset": None}, {}, *[None] * 10, open_page=lambda: None)
        updater.release(loop.helper_gone, limit)        # 업데이트로 끝내는 것이 아니면 기다리지 않는다
        self.assertIsNone(helper.poll())
        updater.process = said
        updater.release(loop.helper_gone, limit)
        return said.stdin.write.call_args[0][0], helper.poll()

    def test_waits_for_the_helper(self):
        self.assertEqual(self.released(1, 20), (b"go\n", 0))

    def test_gives_up_on_a_helper_that_stays(self):
        self.assertEqual(self.released(60, 0.3), (b"helper\n", None))

    def test_without_a_helper(self):
        from tracker.hotkeys import HotkeyLoop
        self.assertTrue(HotkeyLoop([]).helper_gone(0))

    def test_exit_of_a_process(self):
        p = self.child(60)
        self.assertFalse(uf.wait_exit(p.pid, 0.2))
        p.kill()
        self.assertTrue(uf.wait_exit(p.pid, 10))
        with mock.patch.object(uf.ctypes, "get_last_error", return_value=5), \
                mock.patch.object(uf.ctypes, "WinDLL") as dll:
            dll.return_value.OpenProcess.return_value = None
            self.assertFalse(uf.wait_exit(1, 0))        # 접근 거부는 끝난 것이 아니다

    def test_word_from_the_program(self):
        job = json.dumps({"log": os.path.join(tempfile.gettempdir(), "x.log"), "target": os.path.join(os.getcwd(), "x"),
                          "pid": 1})
        self.addCleanup(os.chdir, os.getcwd())
        for word, applied in (("go\n", [True]), ("helper\n", [False]), ("", [])):
            got = []
            with mock.patch.object(uf, "wait_exit", return_value=True), mock.patch("tracker.filelog.FileLog"), \
                    mock.patch.object(sys, "stdin", io.StringIO(word)), \
                    mock.patch.object(sys, "stdout", io.TextIOWrapper(io.BytesIO())), \
                    mock.patch.object(uf, "apply", lambda job, log, released: got.append(released) or {"state": "done"}):
                uf.apply_main([job])
            self.assertEqual(got, applied)


class FakeProcess:
    pid = 1

    def __init__(self, *lines, code=0):
        self.stdout, self.code, self.killed = io.BytesIO("".join(line + "\n" for line in lines).encode()), code, False

    def wait(self):
        return self.code

    def kill(self):
        self.killed = True


class Click(unittest.TestCase):
    """누름에서 끝내기까지. 프로세스는 가짜이고, 스레드 일은 그 자리에서 한다."""

    def setUp(self):
        self.status, self.why = IDLE, None
        self.told, self.cmds, self.quits, self.pages = [], [], [], []
        self.fetching = lambda: FakeProcess("[진행] 1.0 / 2.0 MB", '[받음] {"path": "C:/x/poe2-tracker-new-0.2.0"}')
        self.helper = FakeProcess("[준비] 0.2.0")
        patch = mock.patch.object(selfupdate.threading, "Thread", self.thread)
        patch.start()
        self.addCleanup(patch.stop)

    @staticmethod
    def thread(target, **kw):
        return SimpleNamespace(start=target, join=lambda seconds: None)

    def popen(self, cmd, **kw):
        self.cmds.append((cmd, kw))
        return self.helper if "apply-update" in cmd else self.fetching()

    def updater(self, frozen=True, asset={"url": "u", "size": 16e6, "sha256": "0"}):
        cfg = {"update": {"repository": "o/r", "page_url": "https://github.com/{repository}/releases"}}
        return selfupdate.Updater({"version": "0.2.0", "asset": asset}, cfg, "root", "work", "log", lambda fn, *a: fn(*a),
                                  lambda ev, origin: self.told.append((ev["state"], origin)), lambda: self.status,
                                  lambda: self.why, lambda: self.quits.append("server"), lambda: self.quits.append("quit"),
                                  lambda: None, frozen=frozen, popen=self.popen, open_page=lambda: self.pages.append(1))

    def test_whole_way(self):
        self.updater().click("tray")
        self.assertEqual(self.told, [(s, "tray") for s in ("started", "progress", "restarting")])
        self.assertEqual(self.quits, ["server", "quit"])
        cmd, kw = self.cmds[1]
        self.assertEqual((cmd[1], kw["cwd"], kw["env"]["PYINSTALLER_RESET_ENVIRONMENT"]), ("apply-update", "C:/x", "1"))
        self.assertEqual(json.loads(cmd[2])["new"], "C:/x/poe2-tracker-new-0.2.0")

    def test_from_source_only_the_page_opens(self):
        for updater in (self.updater(frozen=False), self.updater(asset=None)):
            self.assertFalse(updater.offer["can"])
            updater.click()
        self.assertEqual((self.pages, self.cmds, self.told, self.quits), ([1, 1], [], [], []))

    def test_refused_in_a_map(self):
        self.why = main.UPDATE_IN_MAP
        self.updater().click()
        self.assertEqual((self.told, self.cmds), ([("refused", "overlay")], []))

    def test_asks_when_a_run_would_be_lost(self):
        self.status = UNCAPTURED
        updater = self.updater()
        updater.click()
        self.assertEqual((self.told, self.cmds), ([("ask", "overlay")], []))
        updater.click(agreed=view.quit_question(UNCAPTURED))
        self.assertEqual(self.quits, ["server", "quit"])

    def test_map_entered_while_downloading(self):
        done = self.fetching

        def fetching():
            self.why = main.UPDATE_IN_MAP
            return done()
        self.fetching = fetching
        updater = self.updater()
        updater.click()
        self.assertEqual((self.told[-1][0], self.quits), ("waiting", []))
        self.why = None
        updater.click()                 # 다시 받지 않는다
        self.assertEqual((len(self.cmds), self.quits), (2, ["server", "quit"]))

    def test_map_entered_just_before_quitting(self):
        updater = self.updater()
        updater.before_quit = lambda: setattr(self, "why", main.UPDATE_IN_MAP)
        updater.click()
        self.assertEqual((self.told[-1][0], self.quits, self.helper.killed), ("waiting", [], True))

    def test_failures_are_told_once_and_leave_only_the_page(self):
        def none():
            raise OSError("없음")
        for name, value in (("fetching", lambda: FakeProcess("받은 파일이 다릅니다", code=1)), ("fetching", none),
                            ("helper", FakeProcess("Traceback")), ("helper", FakeProcess("[준비] 0.1.9"))):
            with self.subTest(name), mock.patch.object(self, name, value):
                self.told.clear()
                self.pages.clear()
                updater = self.updater()
                updater.click()
                self.assertEqual([s for s, _ in self.told].count("failed"), 1)
                self.assertEqual((self.told[-1][0], self.quits, updater.offer["can"]), ("failed", [], False))
                updater.click()
                self.assertEqual(self.pages, [1])


class Watch(unittest.TestCase):
    def test_check_runs_in_another_process_and_can_be_turned_off(self):
        found, got = threading.Event(), []
        out = ("[새 버전] " + json.dumps({"version": "0.2.0", "asset": None}) + "\n").encode()
        with mock.patch("subprocess.run", return_value=SimpleNamespace(stdout=out)) as run:
            real = main.__dict__.get("_real_update_check", main.start_update_check)
            real({"update_check": False}, None)
            self.assertFalse(run.called)
            real({}, lambda info: (got.append(info), found.set()))
            self.assertTrue(found.wait(5))
        self.assertEqual((got[0]["version"], run.call_count, run.call_args.args[0][-1]), ("0.2.0", 1, "check-update"))

    def test_map_by_the_log(self):
        follower = SimpleNamespace(tracker=SimpleNamespace(in_map=False), in_waystone_map=False, began_in_map=False,
                                   area_known=False)
        self.assertFalse(main.in_map_now(follower, {}))
        for change in ({"in_waystone_map": True}, {"tracker": SimpleNamespace(in_map=True)}):
            self.assertTrue(main.in_map_now(SimpleNamespace(**dict(vars(follower), **change)), {}))
        follower.began_in_map = True
        for rect, expected in (((0, 0, 1, 1), True), (None, False)):    # 켤 때 맵 안이던 로그는 게임이 켜져 있을 때만
            with mock.patch("tracker.reminder.game_rect", lambda name: rect):
                self.assertEqual(main.in_map_now(follower, {}), expected)

    def test_source_run_does_not_fetch(self):
        with mock.patch.object(sys, "argv", ["tracker", "fetch-update", "--info", "{}"]), \
                mock.patch.object(sys, "stdout", mock.Mock()), mock.patch.object(main, "prepare_data_dir"):
            with self.assertRaises(SystemExit) as caught:
                main.main()
        self.assertIn("소스", str(caught.exception))

    def test_result_without_an_update_loads_nothing(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {paths.ENV: folder}):
            self.assertIsNone(main.update_result())
            os.mkdir(paths.path("update"))
            with open(os.path.join(paths.path("update"), "result.json"), "w", encoding="utf-8") as f:
                json.dump({"state": "done", "version": tracker.__version__, "old": "C:/x/poe2-tracker-old-0", "origin": "tray"}, f)
            ev = main.update_result()
        self.assertEqual((ev["state"], ev["old"]), ("result_done", "poe2-tracker-old-0"))

    def test_config(self):
        cfg = settings.defaults(main.ROOT)
        self.assertTrue(cfg["update_check"])
        self.assertEqual(uf.source(cfg), ("https://api.github.com/repos/HoonGi-95/poe2-map-tracker/releases/latest",
                                          "https://github.com/HoonGi-95/poe2-map-tracker/releases/download/"))


class Texts(unittest.TestCase):
    OFFER = {"version": "0.1.3", "current": "0.1.0", "can": True, "size": 16206518}

    def test_labels_and_popups(self):
        self.assertEqual(view.app_update_label(self.OFFER), "새 버전 0.1.3으로 업데이트")
        self.assertEqual(view.app_update_label(dict(self.OFFER, can=False, version="0.1.1")), "새 버전 0.1.1 내려받기 페이지 열기")
        self.assertIn("16 MB", view.app_update_offer(self.OFFER, 1).lines[0])
        for state in ("ask", "failed", "result_failed", "result_done", "started", "progress", "busy", "refused", "waiting",
                      "restarting"):
            ev = {"type": "menu", "name": "app_update", "state": state, "version": "0.1.3", "text": "까닭", "old": "옛"}
            self.assertTrue(view.menu_popup(ev, 1).title)
        self.assertEqual(view.menu_popup(dict(ev, state="result_done"), 1).title, "0.1.3으로 바뀌었습니다")

    def test_tray(self):
        asked, clicked, state = [], [], [IDLE]
        t = tray.Tray(None, None, lambda: state[0])
        t.ask = lambda text: bool(asked.append(text))
        t.set_update(self.OFFER, clicked.append)
        t.choose(tray.UPDATE)
        state[0] = IN_MAP           # 묻지 않고 넘긴다(누름을 받은 쪽이 거절한다)
        t.choose(tray.UPDATE)
        self.assertEqual((asked, clicked), ([], [None, None]))
        state[0] = UNCAPTURED
        t.choose(tray.UPDATE)
        self.assertEqual((len(asked), len(clicked)), (1, 2))
        t.ask = lambda text: True
        t.choose(tray.UPDATE)
        self.assertEqual(clicked[-1], view.quit_question(UNCAPTURED))


if __name__ == "__main__":
    unittest.main()
