"""편집 서버(tracker/editserver.py). 임시 포트(127.0.0.1, 운영체제가 고름)에서 켜고 시험마다 반드시 끈다.
사용자의 data/가 아니라 임시 폴더의 사본 DB와 가짜 시세를 쓴다. 밖으로 요청하지 않는다."""
import http.client
import json
import os
import socket
import sqlite3
import threading
import time
import unittest

from tracker import editserver, options_report, webdata
from tracker.edits import Editor

from test_edits import ITEMS
from test_webdata import ROOT, Base


class ServerBase(Base):
    REQUEST_TIMEOUT = editserver.REQUEST_TIMEOUT

    def setUp(self):
        super().setUp()
        path = os.path.join(self.tmp, "runs.sqlite")
        self.db = sqlite3.connect(path, timeout=10, check_same_thread=False)    # 서버 스레드에서 쓴다
        self.store.db.backup(self.db)
        self.addCleanup(self.db.close)
        builder = editserver.Builder(self.db, self.basis, "Standard", 0.0, self.world.image_dir, "", editable=True)
        self.logs = []
        self.server = editserver.Server(editserver.Site(self.db, builder, "2026-12-10 10:00:00"),
                                        Editor(self.db, lambda: "2026-12-10 10:00:00", items=lambda: ITEMS),
                                        os.path.join(ROOT, "web"), self.world.image_dir, log=self.logs.append,
                                        request_timeout=self.REQUEST_TIMEOUT)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)
        self.host = f"127.0.0.1:{self.server.port}"

    def stop(self):
        self.server.stop()
        self.thread.join(5)
        self.server.server_close()
        self.assertFalse(self.thread.is_alive())

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=5)
        try:
            hdrs = {"Host": self.host}
            hdrs.update(headers or {})
            data = json.dumps(body).encode("utf-8") if body is not None else None
            if data is not None:
                hdrs.setdefault("Content-Type", "application/json")
            conn.request(method, path, body=data, headers=hdrs)
            res = conn.getresponse()
            raw = res.read()
            return res.status, dict(res.getheaders()), raw
        finally:
            conn.close()

    def get(self, path, **kw):
        status, _, raw = self.request("GET", path, **kw)
        return status, json.loads(raw) if raw.startswith(b"{") else raw

    def edit(self, body, origin=True, token=True, headers=None):
        hdrs = {}
        if origin:
            hdrs["Origin"] = f"http://{self.host}"
        if token:
            hdrs["X-Tracker-Token"] = self.server.token if token is True else token
        hdrs.update(headers or {})
        status, _, raw = self.request("POST", "/api/edit", body, hdrs)
        return status, json.loads(raw)


class Reading(ServerBase):
    def test_lists_and_details(self):
        status, leagues = self.get("/api/leagues")
        self.assertEqual((status, leagues["current"]), (200, "Standard"))
        status, res = self.get("/api/batches?league=Standard")
        self.assertEqual([b["id"] for b in res["batches"]], [1, 2])
        status, res = self.get("/api/batches/1")
        run_id = res["runs"][0]["id"]
        status, run = self.get(f"/api/runs/{run_id}")
        self.assertEqual(status, 200)
        self.assertEqual(len(run["rewards"]), 3)                 # 편집 화면용 보상 줄
        cap = run["captures"][0]
        self.assertEqual(cap["image_url"], f"/api/captures/{cap['id']}/image")
        status, headers, raw = self.request("GET", cap["image_url"])
        self.assertEqual((status, headers["Content-Type"], raw[:4]), (200, "image/png", b"\x89PNG"))
        self.assertEqual(self.get("/api/runs/99999")[0], 404)
        self.assertEqual(self.get("/api/captures/99999/image")[0], 404)
        self.assertEqual(self.get("/api/captures/..%2f..%2fx/image")[0], 404)
        self.assertEqual(self.get("/api/batches/abc")[0], 404)

    def test_page_has_token_and_no_mock_data(self):
        status, headers, raw = self.request("GET", "/")
        page = raw.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn(f'<meta name="tracker-edit-token" content="{self.server.token}">', page)
        self.assertIn('<script src="edit.js"></script>', page)
        self.assertNotIn("mock-data.js", page)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertEqual(self.request("GET", "/mock-data.js")[0], 404)       # 모의 데이터는 내주지 않는다
        self.assertEqual(self.request("GET", "/../config.json")[0], 404)

    def test_other_host_is_refused(self):
        for host in ("evil.example:80", f"evil.example:{self.server.port}", "127.0.0.1"):
            status, _, _ = self.request("GET", "/api/leagues", headers={"Host": host})
            self.assertEqual(status, 403, host)
        self.assertEqual(self.request("GET", "/api/leagues", headers={"Host": f"localhost:{self.server.port}"})[0], 200)

    def test_one_request_per_connection(self):
        """keep-alive를 청해도 응답 뒤 바로 닫는다(HTTP/1.0). 그래서 시간 제한은 요청 하나를 받고 답하는 동안에만 걸리고,
        응답 뒤 쉬는 연결이 서버를 붙잡지 않는다."""
        with socket.create_connection(("127.0.0.1", self.server.port), timeout=5) as s:
            s.sendall(f"GET /api/ping HTTP/1.1\r\nHost: {self.host}\r\nConnection: keep-alive\r\n\r\n".encode("ascii"))
            started = time.monotonic()
            got = b""
            while chunk := s.recv(65536):
                got += chunk
            self.assertLess(time.monotonic() - started, 1)          # 시간 제한(5초)을 기다리지 않고 닫았다
        self.assertTrue(got.startswith(b"HTTP/1.0 200 "), got[:40])
        self.assertNotIn(b"keep-alive", got.lower())

    def test_items_search(self):
        status, res = self.get("/api/items?q=%EC%98%A4%EB%B8%8C")      # "오브"
        self.assertEqual([i["id"] for i in res["items"]], ["chaos", "exalted", "divine"])


class Pages(ServerBase):
    def test_serves_every_static_screen_file(self):
        """정적 화면이 복사하는 파일은 편집 서버도 모두 내준다(리뷰 #36: 옵션 분석 파일이 빠져 404였다)."""
        for name in webdata.WEB_FILES + ("edit.js",):
            status, headers, raw = self.request("GET", "/" + name)
            self.assertEqual(status, 200, name)
            with open(os.path.join(ROOT, "web", name), "rb") as f:
                self.assertEqual(raw, f.read(), name)
        page = self.request("GET", "/")[2].decode("utf-8")
        for src in ("options.css", "options-view.js"):
            self.assertIn(src, page)            # index.html이 부르는 옵션 분석 파일
            self.assertEqual(self.request("GET", "/" + src)[0], 200)

    def test_options_analysis_like_static_file(self):
        status, res = self.get("/api/options?league=Standard")
        self.assertEqual(status, 200)
        want = options_report.build(self.db, self.basis, 0.0)["Standard"]
        self.assertEqual(json.loads(json.dumps(want, ensure_ascii=False))["options"], res["options"])
        self.assertEqual(res["all"], json.loads(json.dumps(want["all"])))
        self.assertEqual((res["league"], res["settings"], res["generated_at"]),
                         ("Standard", options_report.settings(), "2026-12-10 10:00:00"))
        self.assertEqual(res["prices"], self.get("/api/batches?league=Standard")[1]["prices"])
        self.assertEqual(self.get("/api/options")[1]["league"], "Standard")      # 리그를 빼면 지금 리그
        empty = self.get("/api/options?league=Nope")[1]
        self.assertEqual((empty["options"], empty["all"]), ([], None))

    def test_options_recomputed_after_edit_only(self):
        before = self.get("/api/options?league=Standard")[1]["all"]
        cached = self.server.site._options
        self.get("/api/options?league=Standard")
        self.assertIs(self.server.site._options, cached)         # 편집이 없으면 다시 계산하지 않는다
        run_id = self.get("/api/batches/1")[1]["runs"][0]["id"]
        status, res = self.edit({"op": "run.seconds", "run": run_id, "seconds": 900})
        self.assertEqual(status, 200, res)
        after = self.get("/api/options?league=Standard")[1]["all"]
        self.assertNotEqual(before, after)
        self.assertEqual(after, json.loads(json.dumps(options_report.build(self.db, self.basis, 0.0)["Standard"]["all"])))


class Writing(ServerBase):
    def test_edit_refreshes_lists(self):
        run_id = self.get("/api/batches/1")[1]["runs"][0]["id"]
        status, res = self.edit({"op": "run.seconds", "run": run_id, "seconds": 900})
        self.assertEqual(status, 200, res)
        self.assertIn("ms", res)
        b = self.get("/api/batches?league=Standard")[1]["batches"][0]
        self.assertEqual(b["seconds"], 900)
        status, res = self.edit({"op": "undo", "edit": res["edit"]})
        self.assertEqual(status, 200, res)
        self.assertEqual(self.get("/api/batches?league=Standard")[1]["batches"][0]["seconds"], 1800)
        self.assertEqual(len(self.get("/api/edits")[1]["edits"]), 1)

    def test_delete_batch_removes_it_from_lists(self):
        status, res = self.edit({"op": "batch.delete", "batch": 1})
        self.assertEqual(status, 200, res)
        self.assertEqual([b["id"] for b in self.get("/api/batches?league=Standard")[1]["batches"]], [2])
        self.assertEqual(self.get("/api/batches/1")[0], 404)

    def test_batch_name(self):
        body = {"op": "batch.name", "batch": 1, "name": "<b>이름</b>"}
        self.assertEqual(self.edit(body, token=False)[0], 403)
        self.assertEqual(self.edit(body, origin=False)[0], 403)
        self.assertEqual(self.edit({"op": "batch.name", "batch": 1})[0], 400)        # 빠진 것은 '지우기'가 아니다
        status, res = self.edit(body)
        self.assertEqual(status, 200, res)
        name = lambda: (self.get("/api/batches/1")[1]["batch"]["name"], self.get("/api/batches?league=Standard")[1]["batches"][0]["name"])
        self.assertEqual(name(), ("<b>이름</b>",) * 2)
        combos = self.get("/api/options?league=Standard")[1]["combos"]
        self.assertIn("<b>이름</b>", [n for c in combos for n in c["batch_names"]])
        self.assertEqual(self.get("/api/unknown?league=Standard")[1]["batch_names"].get("1", "<b>이름</b>"), "<b>이름</b>")
        self.assertEqual(self.edit({"op": "batch.name", "batch": 1, "name": "가\n나"})[0], 409)
        self.assertEqual(self.edit({"op": "undo", "edit": res["edit"]})[0], 200)
        self.assertEqual(name(), (None, None))

    def test_refused_edit_is_409_with_message(self):
        status, res = self.edit({"op": "batch.delete", "batch": 2})       # 기록 중인 묶음
        self.assertEqual(status, 409)
        self.assertIn("진행 중", res["error"])
        self.assertEqual(self.edit({"op": "drop.table"})[0], 400)
        self.assertEqual(self.edit({"op": "run.delete", "run": "1; DROP TABLE runs"})[0], 409)

    def test_cross_site_writes_are_refused(self):
        body = {"op": "batch.delete", "batch": 1}
        cases = [
            dict(token=False),                                              # 토큰 없음
            dict(token="wrong"),
            dict(origin=False),                                             # Origin도 Sec-Fetch-Site도 없음
            dict(origin=False, headers={"Origin": "http://evil.example"}),
            dict(origin=False, headers={"Origin": "null"}),
            dict(origin=False, headers={"Sec-Fetch-Site": "cross-site"}),
            dict(headers={"Host": "evil.example"}),
        ]
        for case in cases:
            status, res = self.edit(body, **case)
            self.assertEqual(status, 403, case)
        status, res = self.edit(body, origin=False, headers={"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(status, 200, res)
        status, _, _ = self.request("POST", "/api/edit", None, {"Origin": f"http://{self.host}",
                                                                 "X-Tracker-Token": self.server.token,
                                                                 "Content-Type": "text/plain"})
        self.assertEqual(status, 415)

    def test_shutdown_needs_token(self):
        status, _, _ = self.request("POST", "/api/shutdown", {}, {"Origin": f"http://{self.host}"})
        self.assertEqual(status, 403)
        self.assertFalse(self.server.stopped.is_set())
        status, _, _ = self.request("POST", "/api/shutdown", {}, {"Origin": f"http://{self.host}",
                                                                  "X-Tracker-Token": self.server.token})
        self.assertEqual(status, 200)
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive())

    def test_answer_survives_a_late_body(self):
        """본문이 머리보다 늦게 와도 응답이 사라지지 않는다. 서버가 본문을 읽지 않고 답한 뒤 닫으면 Windows는 늦게 온
        본문에 RST를 보내고, 받는 쪽은 이미 온 응답까지 잃었다(ConnectionAbortedError, WinError 10053).
        http.client는 머리와 본문을 send() 두 번으로 보내므로 전체 시험을 한 프로세스로 돌릴 때 가끔 일어났다."""
        cases = [("/api/edit", False, 403), ("/api/nothing", True, 404), ("/api/shutdown", True, 200)]   # 끄기는 마지막
        for path, token, want in cases:
            lines = [f"POST {path} HTTP/1.1", f"Host: {self.host}", f"Origin: http://{self.host}",
                     "Content-Type: application/json", "Content-Length: 2"]
            if token:
                lines.append(f"X-Tracker-Token: {self.server.token}")
            with socket.create_connection(("127.0.0.1", self.server.port), timeout=5) as s:
                s.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("ascii"))
                time.sleep(0.2)                 # 본문을 읽지 않는 서버라면 이 사이에 답하고 닫는다
                s.sendall(b"{}")
                got = b""
                while chunk := s.recv(65536):
                    got += chunk
            self.assertTrue(got.startswith(f"HTTP/1.0 {want} ".encode("ascii")), (path, got[:60]))
            self.assertTrue(got.endswith(b"}"), path)          # 본문까지 다 왔다
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive())


STALLS = {     # 보내다 멈춘 연결: 이만큼 보내고 더 보내지 않는다
    "연결만": "",
    "머리만(끝 빈 줄 없음)": "GET /api/ping HTTP/1.1\r\nHost: {host}\r\n",
    "본문이 Content-Length보다 적음(토큰 없음)": "POST /api/edit HTTP/1.1\r\nHost: {host}\r\n"
                                          "Content-Type: application/json\r\nContent-Length: 100\r\n\r\n{{\"op\":",
}


class Stalled(ServerBase):
    """이 PC의 다른 프로그램(또는 쓰지 않은 브라우저 예비 연결)이 연결만 하고 요청을 보내다 멈춰도 다음 요청과 저절로
    꺼짐이 계속된다. 고치기 전에는 서버가 그 연결을 끝없이 기다려 다른 요청이 답을 받지 못하고, 10분 꺼짐도
    serve_forever가 그 요청에 묶여 끝나지 않았다. 시험에서는 시간 제한을 0.3초로 줄인다."""

    REQUEST_TIMEOUT = 0.3

    def stall(self, data):
        s = socket.create_connection(("127.0.0.1", self.server.port), timeout=5)
        self.addCleanup(s.close)
        s.sendall(data.format(host=self.host).encode("ascii"))
        return s

    def closed_by_server(self, s):
        try:
            return s.recv(100) == b""       # 응답 없이 닫았다
        except ConnectionError:
            return True

    def test_other_requests_are_answered(self):
        for name, data in STALLS.items():
            with self.subTest(name):
                s = self.stall(data)
                started = time.monotonic()
                status, res = self.get("/api/ping")             # 멈춘 연결 뒤에 줄 서 있다가 답을 받는다
                waited = time.monotonic() - started
                self.assertEqual((status, res["ok"]), (200, True))
                self.assertGreater(waited, self.REQUEST_TIMEOUT - 0.05)
                self.assertLess(waited, self.REQUEST_TIMEOUT + 2)
                self.assertTrue(self.closed_by_server(s))

    def test_idle_stop_is_not_held_by_stalled_connections(self):
        now = [0.0]
        self.server.clock = lambda: now[0]
        self.server.last_seen = 0.0
        stalled = [self.stall(data) for data in STALLS.values()]       # 셋 다 열어 둔 채로
        watcher = threading.Thread(target=self.server.watch_idle, args=(0.01,), daemon=True)
        watcher.start()
        now[0] = self.server.idle_seconds + 1
        self.thread.join(len(STALLS) * self.REQUEST_TIMEOUT + 3)
        self.assertFalse(self.thread.is_alive())                       # 붙잡고 있던 연결을 끊고 꺼졌다
        self.assertIn("요청이 없어", self.logs[-1])
        self.assertTrue(self.closed_by_server(stalled[0]))
        # 나머지는 받지 않은 채 대기열에 있다가 서버를 닫을 때(server_close) 함께 끊긴다

    def test_pause_shorter_than_the_limit_is_answered(self):
        """시간 제한은 다음 데이터가 올 때까지의 시간이다. 머리와 본문 사이가 그보다 짧으면 정상으로 답한다."""
        lines = ["POST /api/nothing HTTP/1.1", f"Host: {self.host}", f"Origin: http://{self.host}",
                 f"X-Tracker-Token: {self.server.token}", "Content-Type: application/json", "Content-Length: 2"]
        with socket.create_connection(("127.0.0.1", self.server.port), timeout=5) as s:
            s.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("ascii"))
            time.sleep(self.REQUEST_TIMEOUT / 3)
            s.sendall(b"{}")
            got = b""
            while chunk := s.recv(65536):
                got += chunk
        self.assertTrue(got.startswith(b"HTTP/1.0 404 "), got[:60])
        self.assertTrue(got.endswith(b"}"))


class Idle(ServerBase):
    def test_stops_when_no_requests(self):
        now = [0.0]
        self.server.clock = lambda: now[0]
        self.server.last_seen = 0.0
        self.get("/api/ping")
        watcher = threading.Thread(target=self.server.watch_idle, args=(0.01,), daemon=True)
        watcher.start()
        now[0] = self.server.idle_seconds - 1
        watcher.join(0.1)
        self.assertFalse(self.server.stopped.is_set())       # 아직
        now[0] = self.server.idle_seconds + 1
        watcher.join(5)
        self.assertTrue(self.server.stopped.is_set())
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive())
        self.assertIn("요청이 없어", self.logs[-1])


if __name__ == "__main__":
    unittest.main()
