"""통계 화면을 프로그램 창으로 여는 길(tracker/statswindow.py)과 그 창을 이어 쓰는 것. Edge와 브라우저는 띄우지 않는다:
가짜 실행기로 명령 줄만 본다."""
import contextlib
import io
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest import mock

from tracker import __main__ as main
from tracker import datastate, editserver, gamedata, instance, menu, paths, pricing, settings, statswindow as sw, tray, webdata
from tracker.store import Store

from test_editserver import ITEMS, ServerBase
from test_rewards import table
from test_webdata import ROOT, Base

EDGE = r"C:\Edge dir\msedge.exe"
URL = "http://127.0.0.1:5123/"


class Opening(unittest.TestCase):
    def show(self, target=URL, mode="app", reuse=False, view="", edge=EDGE, windows=(), fail=()):
        """(결과, 띄운 것들, 앞으로 가져온 창들, 콘솔 글)."""
        started, fronted, out = [], [], io.StringIO()

        def start(*args):
            started.append(args)
            if args[0] in fail:
                raise OSError("막힘")
        with contextlib.redirect_stdout(out):
            got = sw.show(target, mode, reuse, view, start=start, edge=lambda: edge,
                          find=lambda title: sw.find_window(title, windows), front=fronted.append)
        return got, started, fronted, out.getvalue()

    def test_edge_app_window(self):
        got, started, _, said = self.show(view="#/glyphs")
        self.assertEqual(got, "app")
        self.assertEqual(started, [(EDGE, "open", f"--app={URL}?window=app#/glyphs --no-first-run", r"C:\Edge dir", 1)])
        self.assertEqual(said, "")

    def test_read_only_file(self):
        path = os.path.join(tempfile.gettempdir(), "가 나", "index.html")
        got, started, _, _ = self.show(path)
        args = started[0][2]
        self.assertEqual(got, "app")
        self.assertTrue(args.startswith("--app=file:///"), args)
        self.assertIn("/%EA%B0%80%20%EB%82%98/index.html?window=app --no-first-run", args)      # 빈칸과 한글이 있어도 인자 하나
        self.assertEqual(self.show(path, mode="browser")[1], [(path,)])

    def test_browser_when_chosen(self):
        got, started, fronted, said = self.show(mode="browser", reuse=True, view="#/glyphs", windows=[(7, sw.TITLE)])
        self.assertEqual((got, started, fronted, said), ("browser", [(URL + "#/glyphs",)], [], ""))

    def test_browser_when_edge_is_missing_or_fails(self):
        got, started, _, said = self.show(edge=None)
        self.assertEqual((got, started), ("browser", [(URL,)]))
        self.assertIn("찾지 못해", said)
        got, started, _, said = self.show(fail=(EDGE,))
        self.assertEqual((got, started[1:]), ("browser", [(URL,)]))
        self.assertIn("띄우지 못해", said)

    def test_open_window_is_used_again(self):
        windows = [(1, f"요약 · Standard · {sw.TITLE} - Microsoft\u200b Edge"), (2, "다른 창"),
                   (3, f"요약 · Standard · {sw.READ_ONLY_TITLE}"), (4, f"요약 · Standard · {sw.TITLE}")]
        got, started, fronted, _ = self.show(reuse=True, windows=windows)
        self.assertEqual((got, started, fronted), ("front", [], [4]))
        self.assertEqual(self.show("x.html", reuse=True, windows=windows)[2], [3])      # 읽기 전용은 읽기 전용 창만
        self.assertEqual(self.show(reuse=False, windows=windows)[0], "app")             # 포트가 바뀌었으면 새 창
        self.assertEqual(self.show(reuse=True, windows=windows[:3])[0], "app")

    def test_find_edge(self):
        env = {"ProgramFiles(x86)": r"C:\PF86", "ProgramFiles": r"C:\PF"}
        installed = os.path.join(r"C:\PF", "Microsoft", "Edge", "Application", "msedge.exe")
        self.assertEqual(sw.find_edge(env, lambda p: True, [EDGE]), EDGE)
        self.assertEqual(sw.find_edge(env, lambda p: p == installed, [EDGE]), installed)
        self.assertIsNone(sw.find_edge(env, lambda p: False, [EDGE]))
        self.assertIsNone(sw.find_edge({}, lambda p: True, []))

    def test_titles_match_the_page(self):
        with open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8") as f:
            self.assertIn(f"<title>{sw.TITLE}</title>", f.read())


class EveryWayUsesOneDoor(unittest.TestCase):
    """stats(기본, --read-only, 서버를 띄우지 못함)와 설정 창의 글자 모양이 모두 statswindow.show를 부른다."""

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data, True)
        env = mock.patch.dict(os.environ, {paths.ENV: self.data})
        env.start()
        self.addCleanup(env.stop)
        Store(paths.path("db"), "Standard").db.close()
        self.cfg = settings.load(ROOT)

    def stats(self, server, **kw):
        with mock.patch.object(sw, "show") as show, mock.patch.object(main, "start_edit_server", return_value=server) as start, \
                contextlib.redirect_stdout(io.StringIO()):
            main.stats(self.cfg, **kw)
        return show.call_args, start.call_count

    def test_stats(self):
        page = os.path.join(self.data, "stats", "index.html")
        self.assertEqual(self.stats((URL, True)), (mock.call(URL, "app", reuse=True), 1))
        self.assertEqual(self.stats((URL, False)), (mock.call(URL, "app", reuse=False), 1))
        self.assertEqual(self.stats((None, False)), (mock.call(page, "app", reuse=True), 1))
        self.assertEqual(self.stats(None, read_only=True), (mock.call(page, "app", reuse=True), 0))
        self.assertEqual(self.stats(None, open_browser=False), (None, 0))
        self.cfg["stats_window"] = "browser"
        self.assertEqual(self.stats((URL, True))[0].args, (URL, "browser"))

    def test_setting_is_told(self):
        text = menu.settings_diff(self.cfg, dict(self.cfg, stats_window="browser"))[1]
        self.assertIn("기본 브라우저", text)
        self.assertNotIn("통계 화면", menu.settings_diff(self.cfg, dict(self.cfg))[1])

    def test_next_server_takes_the_same_port(self):
        """진짜 stats-server 프로세스를 두 번(창 없음): 두 번째가 첫 번째를 끄고 같은 포트를 쓴다."""
        info = lambda: json.load(open(os.path.join(self.data, "logs", "stats-server.json"), encoding="utf-8"))
        self.addCleanup(main.wait_edit_server_gone)
        self.addCleanup(main.stop_edit_server)
        with contextlib.redirect_stdout(io.StringIO()):
            first, same = main.start_edit_server()
            self.assertFalse(same)
            old = info()
            second, same = main.start_edit_server(view="#/glyphs")
        self.assertEqual((second, same), (first, True))
        self.assertNotEqual(info()["token"], old["token"])
        with urllib.request.urlopen(second + "api/ping", timeout=5) as res:
            self.assertEqual(json.load(res)["view"], "#/glyphs")
        self.assertTrue(main.stop_edit_server())
        main.wait_edit_server_gone()
        self.assertEqual(info(), {"port": old["port"]})     # 토큰은 지우고 포트만 남긴다
        self.assertFalse(main.stop_edit_server())


class Quitting(unittest.TestCase):
    """watch가 끝날 때: 통계 창과 편집 서버를 닫는다. 이 PC의 진짜 창은 찾지도 닫지도 않는다(가짜 창 목록)."""

    TAB = f"요약 · Standard · {sw.TITLE} - 프로필 1 - Microsoft\u200b Edge"

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data, True)
        self.windows, self.closed, self.looked = [], [], []
        for patch in (mock.patch.dict(os.environ, {paths.ENV: self.data}),
                      mock.patch.object(sw, "edge_windows", lambda: self.looked.append(1) or self.windows),
                      mock.patch.object(sw.close_windows, "__defaults__", (None, lambda hwnd: self.closed.append(hwnd) or True)),
                      mock.patch("builtins.print")):
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop(menu.FROM_WATCH, None)

    def opened(self, how="app"):
        with mock.patch.object(sw, "show", return_value=how):
            main.show_stats(URL, "app", reuse=True)

    def test_only_our_windows_are_chosen(self):
        self.windows = [(1, self.TAB), (2, "다른 창"), (3, f"요약 · {sw.READ_ONLY_TITLE}"), (4, f"요약 · Standard · {sw.TITLE}"),
                        (5, f"{sw.TITLE} 쓰는 법"), (6, f"{sw.READ_ONLY_TITLE} - Microsoft\u200b Edge"), (7, "")]
        self.opened()
        main.close_stats()
        self.assertEqual(self.closed, [3, 4])
        main.close_stats()                      # 닫은 뒤에는 다시 찾지 않는다
        self.assertEqual(len(self.looked), 1)

    def test_nothing_was_opened(self):
        self.windows = [(4, sw.TITLE)]          # 다른 데이터 폴더의 프로그램이 띄운 창일 수 있다
        with mock.patch.object(main, "stop_edit_server") as stop:
            main.close_stats()
        self.assertEqual((self.looked, self.closed, stop.call_count), ([], [], 0))

    def test_browser_tab_is_left_and_server_is_stopped(self):
        self.windows = [(1, self.TAB)]
        self.opened("browser")
        url, _ = main.start_edit_server()
        self.assertIsNotNone(url)
        main.close_stats()
        main.wait_edit_server_gone()
        self.assertEqual((self.looked, self.closed), ([], []))
        self.assertNotIn("token", main.edit_server_info())      # 서버가 꺼지며 토큰을 지웠다

    def test_window_already_closed_by_the_user(self):
        self.opened()
        main.close_stats()
        self.assertEqual((self.looked, self.closed), ([1], []))

    def test_silent_server_does_not_hold_the_end(self):
        """연결은 받고 답하지 않는 서버, 창 찾기 실패: 끝내기는 계속된다."""
        with socket.create_server(("127.0.0.1", 0)) as silent:
            os.makedirs(paths.path("logs"))
            with open(os.path.join(paths.path("logs"), "stats-server.json"), "w", encoding="utf-8") as f:
                json.dump({"port": silent.getsockname()[1], "token": "t", "pid": os.getpid()}, f)
            self.opened()
            began = time.monotonic()
            with mock.patch.object(sw, "edge_windows", side_effect=OSError("시험")):
                main.close_stats()
            self.assertLess(time.monotonic() - began, main.QUIT_SERVER_SECONDS + 2)

    def test_server_killed_before_is_not_asked(self):
        """강제로 꺼진 서버는 토큰이 파일에 남는다. 그 프로세스가 없으면 요청하지 않는다."""
        gone = subprocess.Popen([sys.executable, "-c", ""])
        gone.wait()
        pid = gone.pid
        gone._handle.Close()        # 핸들이 남아 있으면 끝난 프로세스도 열린다
        with mock.patch.object(main, "edit_server_info", return_value={"port": 1, "token": "t", "pid": pid}), \
                mock.patch.object(main, "stop_edit_server") as stop:
            main.close_stats()
        stop.assert_not_called()

    def test_busy_server_stops_later(self):
        """다른 연결에 붙잡힌 서버: 끝내기는 기다리지 않고, 서버는 그 연결이 끊긴 뒤(5초) 부탁을 읽고 꺼진다."""
        self.assertIsNotNone(main.start_edit_server()[0])
        self.addCleanup(main.wait_edit_server_gone)
        self.addCleanup(main.stop_edit_server)
        with socket.create_connection(("127.0.0.1", main.edit_server_info()["port"])):
            time.sleep(0.3)
            with mock.patch.object(main, "QUIT_SERVER_SECONDS", 0.3):
                main.close_stats()
            self.assertIn("token", main.edit_server_info())
            main.wait_edit_server_gone(20)
        self.assertNotIn("token", main.edit_server_info())

    def test_every_end_of_watch_passes_here_once(self):
        for end in (None, KeyboardInterrupt, RuntimeError):
            order = mock.Mock()
            with mock.patch.object(instance, "claim", return_value=order.inst), mock.patch.object(main, "close_stats", order.close_stats), \
                    mock.patch.object(main, "_watch", side_effect=end):
                with self.assertRaises(end) if end else contextlib.nullcontext():
                    main.watch({}, False)
            self.assertEqual(order.mock_calls, [mock.call.close_stats(), mock.call.inst.close()])
        with mock.patch.object(instance, "claim", return_value=None), mock.patch.object(main, "already_running"), \
                mock.patch.object(main, "close_stats") as close:
            main.watch({}, False)               # 두 번째로 켠 프로그램은 켜져 있는 것의 창을 닫지 않는다
        close.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Windows 전용")
    def test_stats_still_running_does_not_open_a_window_afterwards(self):
        self.assertFalse(main.watch_has_quit())         # 직접 실행한 stats는 watch와 상관없다
        os.environ[menu.FROM_WATCH] = "1"
        inst = instance.claim(paths.data_dir())
        self.assertFalse(main.watch_has_quit())
        inst.close()
        self.assertTrue(main.watch_has_quit())
        Store(paths.path("db"), "Standard").db.close()
        with mock.patch.object(main, "start_edit_server") as start, mock.patch.object(sw, "show") as show:
            main.stats(settings.load(ROOT))
        self.assertEqual((start.call_count, show.call_count), (0, 0))

    def test_launcher_marks_its_commands(self):
        envs = []

        def popen(cmd, **kw):
            envs.append(kw["env"])
            return mock.Mock(wait=lambda: 0)
        done = threading.Event()
        menu.Launcher(ROOT, self.data, lambda *a: done.set(), popen=popen).start("stats", ("stats",))
        self.assertTrue(done.wait(5))
        self.assertEqual(envs[0][menu.FROM_WATCH], "1")


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("GITHUB_ACTIONS") == "true",
                     "진짜 Edge 창을 띄우므로 GitHub Actions에서만")
class RealEdge(unittest.TestCase):
    def test_app_window_is_closed_and_the_tab_stays(self):
        """제목이 같은 앱 창과 보통 탭(임시 프로필): 앱 창만 고르고, 닫기를 부치면 그 창만 닫힌다."""
        edge = sw.find_edge()
        if not edge:
            self.skipTest("Edge가 없음")
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        page = os.path.join(folder, "page.html")
        with open(page, "w", encoding="utf-8") as f:
            f.write(f"<!doctype html><meta charset=utf-8><title>요약 · {sw.TITLE}</title><p>시험")
        profile = f'--user-data-dir="{os.path.join(folder, "profile")}" --no-first-run'
        started = []

        def start(exe, _verb, args, cwd, _show):
            started.append(subprocess.Popen(f'"{exe}" {profile} {args}', cwd=cwd))

        def end():
            for process in started:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
        self.addCleanup(end)

        def until(test, seconds=60):
            limit = time.monotonic() + seconds
            while not test() and time.monotonic() < limit:
                time.sleep(0.2)
            return test()
        named = lambda: [w for w in sw.edge_windows() if sw.TITLE in w[1]]
        start(edge, "open", f'--new-window "{page}"', os.path.dirname(edge), 1)
        self.assertTrue(until(lambda: len(named()) == 1), sw.edge_windows())
        tab = named()[0]
        self.assertEqual(sw.our_windows(), [], ascii(tab))
        self.assertEqual(sw.show(page, start=start, edge=lambda: edge), "app")
        self.assertTrue(until(lambda: len(named()) == 2 and sw.our_windows()), ascii(sw.edge_windows()))
        print("Edge 창 제목:", ascii(named()))
        began = time.monotonic()
        self.assertEqual(sw.close_windows(), 1)
        self.assertTrue(until(lambda: len(named()) == 1, 20), ascii(named()))
        print(f"닫히기까지 {time.monotonic() - began:.2f}초")
        time.sleep(1)
        self.assertEqual([hwnd for hwnd, _ in named()], [tab[0]])


class NewCategoryWhileOpen(Base):
    """창을 열어 둔 동안 다른 프로세스(analyze-capture)가 새 분류의 보상을 적음: 진짜 stats-server 프로세스(창 없음)."""

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {paths.ENV: self.tmp})
        env.start()
        self.addCleanup(env.stop)
        self.db = sqlite3.connect(paths.path("db"), timeout=10)
        self.addCleanup(self.db.close)
        self.store.db.backup(self.db)

    def received(self, category, prices, at):
        """stats가 전에 받아 둔 시세 파일. at: 받은 때."""
        path = datastate.price_path(paths.path("gamedata"), "Standard", category)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(table(prices), f)
        at = time.mktime(time.strptime(at, "%Y-%m-%d %H:%M:%S"))
        os.utime(path, (at, at))

    def test_values_come_from_the_files_already_received(self):
        self.received("Currency", {"chaos": 0.2, "exalted": 0.01}, "2026-12-09 22:00:00")
        self.received("Ritual", {"omen": 0.5}, "2026-12-07 21:00:00")
        self.addCleanup(main.wait_edit_server_gone)
        self.addCleanup(main.stop_edit_server)
        with contextlib.redirect_stdout(io.StringIO()):
            url, _ = main.start_edit_server()

        def get(path):
            with urllib.request.urlopen(url + path, timeout=5) as res:
                return json.load(res)
        first = get("api/batches/1")
        self.assertEqual(first["prices"]["from"], first["prices"]["to"])
        cid = self.db.execute("SELECT MIN(id) FROM captures").fetchone()[0]
        for k, category in enumerate(("Ritual", "Abyss")):
            self.db.execute("INSERT INTO rewards (capture_id, row, col, item_id, category, name, count) VALUES (?, 5, ?, 'omen', ?, ?, 2)",
                            (cid, k, category, category))
            self.db.execute("UPDATE captures SET unknown = unknown + 1 WHERE id = ?", (cid,))
        self.db.commit()
        self.assertEqual(get("api/ping?look=1")["rev"], 1)
        now = get("api/batches/1")
        items = {i["category"]: (i["unit_divine"], i["divine"]) for i in now["items"]}
        self.assertEqual(items["Ritual"], (0.5, 1.0))
        self.assertEqual(items["Abyss"], (None, None))      # 받아 둔 파일이 없는 분류
        self.assertEqual((now["prices"]["from"], now["prices"]["to"], now["prices"]["missing_categories"]),
                         ("2026-12-07 21:00:00", "2026-12-09 22:00:00", ["Abyss"]))
        self.assertAlmostEqual(now["batch"]["divine"], first["batch"]["divine"] + 1.0)
        listed = get("api/batches?league=Standard")
        self.assertAlmostEqual(listed["batches"][0]["divine"], now["batch"]["divine"])


class ReceivedPricesInTheServer(ServerBase):
    """편집 서버가 받아 둔 시세를 다시 읽는 때: 기록의 분류나 시세 파일의 시각이 바뀌고 기록을 다시 읽을 때만."""

    def setUp(self):
        super().setUp()
        self.data = gamedata.GameData(os.path.join(self.tmp, "gamedata"))
        self.other = sqlite3.connect(os.path.join(self.tmp, "runs.sqlite"), timeout=10)
        self.addCleanup(self.other.close)
        self.write("Currency", {"chaos": 0.2, "exalted": 0.01, "divine": 1.0}, 1000)
        self.write("Ritual", {"omen": 0.5}, 500)
        categories = lambda: Store.reward_categories(mock.Mock(db=self.db))
        self.read = mock.patch.object(self.data, "cached_price_table", wraps=self.data.cached_price_table).start()
        self.asked = mock.patch.object(gamedata, "_get", side_effect=AssertionError("밖으로 요청함")).start()
        self.addCleanup(mock.patch.stopall)
        self.server.site.received = pricing.ReceivedPrices(categories, self.data)
        self.server.site.refresh()
        self.read.reset_mock()

    def write(self, category, prices, at):
        path = datastate.price_path(self.data.root, "Standard", category)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(table(prices), f)
        os.utime(path, (at, at))

    def look(self):
        return self.get(f"/api/ping?page={'a' * 24}&server={self.server.id}&look=1")[1]["rev"]

    def reward(self, category, item_id):
        cid = self.other.execute("SELECT MIN(id) FROM captures").fetchone()[0]
        self.other.execute("INSERT INTO rewards (capture_id, row, col, item_id, category, name, count) VALUES (?, 5, 0, ?, ?, 'x', 2)",
                           (cid, item_id, category))
        self.other.execute("UPDATE captures SET unknown = unknown + 1 WHERE id = ?", (cid,))
        self.other.commit()

    def units(self, bid=1):
        return {i["item_id"]: i["unit_divine"] for i in self.get(f"/api/batches/{bid}")[1]["items"]}

    def test_only_when_something_changed(self):
        self.write("Currency", {"chaos": 0.4, "exalted": 0.01}, 2000)
        self.assertEqual(self.look(), 0)                # 기록이 그대로면 파일도 보지 않는다
        self.assertEqual((self.units()["chaos"], self.read.call_count), (0.2, 0))
        self.reward("Currency", "divine")
        self.assertEqual(self.look(), 1)
        self.assertEqual((self.units()["chaos"], self.read.call_count), (0.4, 1))
        self.read.reset_mock()
        self.reward("Currency", "divine")               # 같은 분류, 같은 파일
        self.assertEqual((self.look(), self.read.call_count), (2, 0))
        self.reward("Ritual", "omen")
        self.assertEqual((self.look(), self.units()["omen"]), (3, 0.5))
        self.asked.assert_not_called()

    def test_every_view_uses_the_new_prices(self):
        """바뀐 묶음만이 아니라 목록·옵션 비교까지 같은 시세로."""
        self.get("/api/options?league=Standard")
        self.reward("Ritual", "omen")
        self.look()
        one = self.get("/api/batches?league=Standard")[1]
        self.assertAlmostEqual(one["batches"][0]["divine"], self.get("/api/batches/1")[1]["batch"]["divine"])
        spans = {(d["prices"]["from"], d["prices"]["to"]) for d in (one, self.get("/api/options?league=Standard")[1])}
        self.assertEqual(len(spans), 1)
        self.assertNotEqual(*spans.pop())

    def test_an_item_put_in_by_hand(self):
        """이 서버의 편집으로 새 분류가 생겨도 받아 둔 시세를 쓴다."""
        self.server.editor._items = lambda: ITEMS + [{"id": "omen", "category": "Ritual", "ko": "징조", "en": "Omen"}]
        run = self.get("/api/batches/1")[1]["runs"][0]["id"]
        status, _ = self.edit({"op": "reward.add", "run": run, "category": "Ritual", "item_id": "omen", "count": 1})
        self.assertEqual((status, self.units()["omen"]), (200, 0.5))
        self.asked.assert_not_called()


class Leaving(ServerBase):
    def ping(self, page, server=None, look=False):
        return self.get(f"/api/ping?page={page}&server={server or self.server.id}{'&look=1' if look else ''}")[1]

    def bye(self, page, token=True):
        hdrs = {"Origin": f"http://{self.host}"}
        if token:
            hdrs["X-Tracker-Token"] = self.server.token
        return self.request("POST", "/api/bye", {"page": page}, hdrs)[0]

    def test_stops_after_the_last_page_closes(self):
        self.server.leave_seconds = 0.2
        self.ping("a" * 24), self.ping("b" * 24)
        self.assertEqual(self.bye("a" * 24), 200)
        time.sleep(0.5)
        self.assertFalse(self.server.stopped.is_set())      # 다른 화면이 열려 있다
        self.assertEqual(self.bye("b" * 24), 200)
        self.assertTrue(self.server.stopped.wait(3))

    def test_reload_keeps_the_server(self):
        self.server.leave_seconds = 0.3
        self.ping("a" * 24)
        self.bye("a" * 24)
        self.request("GET", "/")
        time.sleep(0.7)
        self.assertFalse(self.server.stopped.is_set())

    def test_open_window_keeps_the_server(self):
        """오래 가려져 화면이 멈춘 창: ping이 없어도 창이 떠 있으면 끄지 않는다. 창이 없어지면 끈다."""
        now, there, asked = [0.0], [True], []
        self.server.clock = lambda: now[0]
        self.server.window_open = lambda: asked.append(1) or there[0]
        self.ping("a" * 24)
        watcher = threading.Thread(target=self.server.watch_idle, args=(0.01,), daemon=True)
        watcher.start()
        time.sleep(0.1)
        self.assertEqual(asked, [])                 # 10분이 지나기 전에는 창을 찾지 않는다
        now[0] = self.server.idle_seconds + 1
        time.sleep(0.2)
        self.assertEqual((len(asked), self.server.stopped.is_set()), (1, False))
        there[0] = False
        now[0] *= 2
        self.assertTrue(self.server.stopped.wait(3))
        watcher.join(3)

    def test_new_runs_show_up_without_opening_again(self):
        """창을 열어 둔 동안 watch가 적은 판: 보이는 화면의 ping에서만 보고, 바뀐 묶음만 다시 읽는다. 분석은 하지 않는다."""
        other = sqlite3.connect(os.path.join(self.tmp, "runs.sqlite"), timeout=10)
        self.addCleanup(other.close)
        runs = lambda: len(self.get("/api/batches/2")[1]["runs"])
        self.assertEqual(self.ping("a" * 24, look=True)["rev"], 0)
        other.execute("INSERT INTO state (key, value) VALUES ('x', '1')")       # 화면과 상관없는 쓰기
        other.commit()
        self.assertEqual(self.ping("a" * 24, look=True)["rev"], 0)
        summary = lambda: self.get("/api/batches?league=Standard")[1]["batches"][1]["unanalyzed_runs"]
        before, waiting = runs(), summary()
        other.execute("INSERT INTO runs (batch_id, area, seed, level, started_at, ended_at, seconds, status)"
                      " VALUES (2, 'MapNew', 9, 80, '2027-01-01 10:00:00', '2027-01-01 10:05:00', 300, 'completed')")
        rid = other.execute("SELECT MAX(id) FROM runs").fetchone()[0]
        other.execute("INSERT INTO captures (run_id, taken_at, image, grid) VALUES (?, '2027-01-01 10:06:00', 'x.png',"
                      " '{\"x\": 0, \"y\": 0, \"pitch\": 52, \"cols\": 2, \"rows\": 1}')", (rid,))
        other.commit()
        self.assertEqual(self.ping("a" * 24)["rev"], 0)             # 가려진 화면
        with mock.patch.object(self.server.site, "refresh", wraps=self.server.site.refresh) as refresh:
            self.assertEqual(self.ping("a" * 24, look=True)["rev"], 1)
        self.assertEqual(refresh.call_args.args, ({2},))
        self.assertEqual(self.ping("a" * 24, look=True)["rev"], 1)
        self.assertEqual(runs(), before + 1)
        self.assertEqual(self.get(f"/api/runs/{rid}")[0], 200)
        self.assertEqual(summary(), waiting + 1)
        self.assertIsNone(other.execute("SELECT analyzed_at FROM captures WHERE run_id = ?", (rid,)).fetchone()[0])

    def test_bye_needs_the_token(self):
        self.server.leave_seconds = 0.05
        self.assertEqual(self.bye("a" * 24, token=False), 403)
        time.sleep(0.3)
        self.assertFalse(self.server.stopped.is_set())

    def test_pages_of_another_server_are_not_counted(self):
        self.assertEqual(self.ping("a" * 24, "0" * 16)["server"], self.server.id)
        self.ping("<script>")
        self.assertEqual(self.server.pages, {})
        for n in range(editserver.MAX_PAGES + 5):
            self.ping(f"{n:08d}")
        self.assertEqual(len(self.server.pages), editserver.MAX_PAGES)

    def test_icon_and_server_mark(self):
        status, headers, raw = self.request("GET", "/icon.png")
        self.assertEqual((status, headers["Content-Type"], raw), (200, "image/png", tray.icon_png(64)))
        self.assertIn(f'<meta name="tracker-server" content="{self.server.id}">'.encode(), self.request("GET", "/")[2])

    def test_taken_port_falls_back_to_a_free_one(self):
        other = editserver.Server(None, None, "", "", port=self.server.port)
        self.addCleanup(other.server_close)
        self.assertNotEqual(other.port, self.server.port)


@unittest.skipUnless(shutil.which("node"), "node가 없음")
class Page(Base):
    def test_page_side(self):
        site = os.path.join(self.tmp, "stats")
        webdata.write_site(site, os.path.join(ROOT, "web"), self.builder(), "2026-12-24 10:00:00")
        with open(os.path.join(site, "index.html"), encoding="utf-8") as f:
            self.assertIn(f"<title>{sw.READ_ONLY_TITLE}</title>", f.read())
        run = subprocess.run(["node", os.path.join(ROOT, "tests", "stats_window_node.js"), os.path.join(ROOT, "web"), site],
                             capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout), {
            "first": [[1280, 800]], "second": [], "small": [[1093, 574]], "tab": [],
            "ping": True, "title": "요약 · poe2-tracker 통계", "same": 0, "dead": [0, False], "deadText": True,
            "changed": [1, "#/glyphs"], "badView": [1, "#/batch/3"],
            "bye": ["/api/bye", "POST", True, "t0k", True],
            "quiet": 0, "redrawn": ["reload"], "hidden": [1, "0"], "typing": 1, "after": 2, "glyphs": "forget", "back": 1,
            "staticSame": 0, "staticNew": 1})


if __name__ == "__main__":
    unittest.main()
