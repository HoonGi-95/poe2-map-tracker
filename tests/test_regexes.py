"""정규식 목록(tracker/regexes.py), 편집 서버의 /api/regexes, 클립보드에 쓰기(가짜 Windows 함수). 실제 클립보드와 사용자의 폴더는
건드리지 않는다. 정규식은 모두 지어낸 글이다."""
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tracker import clipboard, regexes, webdata
from tracker.regexes import Book, RegexError, parse_lines

from test_editserver import ServerBase
from test_webdata import ROOT, Base

ODD = '"가가: [0-9]+|나나|!다다" \'라\''        # 나누는 글자로 쓰지 않는 것들이 든 정규식


class Lines(unittest.TestCase):
    def test_forms(self):
        text = f"\ufeff{ODD}\r\n\r\n이름 가\t{ODD}\n경로석\t이름 나\t{ODD}\r서판\t\t마마\n  이름 다 \t 바 바 \n\t사사"
        self.assertEqual(parse_lines(text, "tablet"), [
            ("tablet", "", ODD), ("tablet", "이름 가", ODD), ("waystone", "이름 나", ODD), ("tablet", "", "마마"),
            ("tablet", "이름 다", "바 바"), ("tablet", "", "사사")])
        self.assertEqual(parse_lines("가\n나", "waystone"), [("waystone", "", "가"), ("waystone", "", "나")])

    def test_a_bad_line_stops_everything(self):
        for text, part in (("가\n주얼\t이름\t나", "2번째 줄: 첫 칸은"), ("가\t나\t다\t라", "1번째 줄: 탭이"), ("이름\t", "1번째 줄: 정규식을"),
                           ("가" * 41 + "\t나", "40자"), ("가" * 2001, "2000자"), ("가\u200b", "보이지 않는")):
            with self.subTest(text=text[:20]), self.assertRaises(RegexError) as e:
                parse_lines(text, "tablet")
            self.assertIn(part, str(e.exception))


class Books(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "새 폴더", "regexes.json")
        self.book = Book(self.path)

    def names(self, kind=None):
        return [i["name"] for i in self.book.items() if kind in (None, i["kind"])]

    def test_starts_empty_and_reading_does_not_write(self):
        self.assertEqual(self.book.items(), [])
        self.assertFalse(os.path.exists(self.path))

    def test_add_change_move_delete(self):
        b = self.book
        b.add("tablet", "", "가")
        b.add("waystone", "이름", "나")
        b.add("tablet", None, ODD)
        self.assertEqual(self.names(), ["서판 1", "이름", "서판 2"])
        one, way, two = (i["id"] for i in b.items())
        b.move(two, -1)
        self.assertEqual((self.names("tablet"), self.names("waystone")), (["서판 2", "서판 1"], ["이름"]))
        b.move(two, -1)         # 이미 맨 위
        self.assertEqual(self.names("tablet"), ["서판 2", "서판 1"])
        b.update(one, "waystone", "", "다")
        self.assertEqual(self.names("waystone"), ["이름", "경로석 1"])
        b.delete(way)
        self.assertEqual([i["id"] for i in b.items()], [two, one])
        self.assertEqual(b.items()[0]["text"], ODD)
        for bad in (lambda: b.delete(way), lambda: b.delete(True), lambda: b.move(one, 2), lambda: b.add("x", "", "가"), lambda: b.add("tablet", "", " "),
                    lambda: b.update(one, "tablet", "a\nb", "가"), lambda: b.add("tablet", "", None)):
            self.assertRaises(RegexError, bad)

    def test_the_same_lines_twice(self):
        text = "이름\t가\n경로석\t이름\t가\n가"
        self.assertEqual(self.book.add_lines(text, "tablet"), "2개를 추가했습니다. 이미 있는 정규식 1개는 건너뛰었습니다.")
        self.assertTrue(self.book.add_lines(text, "tablet").startswith("0개"))
        self.assertEqual(len(self.book.items()), 2)
        self.assertRaises(RegexError, self.book.add_lines, "\n \n", "tablet")
        self.assertRaises(RegexError, self.book.add_lines, "\n".join(f"나{n}" for n in range(regexes.MAX_ITEMS)), "tablet")
        self.assertEqual(len(self.book.items()), 2)         # 반만 넣지 않는다

    def test_a_broken_file_is_not_overwritten(self):
        os.makedirs(os.path.dirname(self.path))
        for text in ("{", "[]", '{"items": [{"id": 1}]}'):
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(text)
            self.assertRaises(RegexError, self.book.add, "tablet", "", "가")
            self.assertEqual(open(self.path, encoding="utf-8").read(), text)


    def test_unknown_kinds_survive_saving(self):
        other = {"id": 7, "kind": "나중 종류", "name": "이름", "text": "가", "more": [1]}
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"items": [other, {"id": 2, "kind": "tablet", "name": "이름", "text": "나"}]}, f)
        self.assertEqual([i["id"] for i in self.book.items()], [2])
        self.book.add("tablet", "", "다")
        self.book.move(2, 1)
        self.book.delete(2)
        self.assertEqual([i["id"] for i in self.book.items()], [8])         # 보이지 않는 줄의 번호도 피한다
        self.assertIn(other, json.load(open(self.path, encoding="utf-8"))["items"])

    def test_hand_edited_file_is_checked(self):
        os.makedirs(os.path.dirname(self.path))
        for name, text in (("이름", "가\n나"), ("이름", "가" * 2001), ("가" * 41, "가"), ("이름", " "), (None, "가")):
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"items": [{"id": 1, "kind": "tablet", "name": name, "text": text}]}, f)
            self.assertRaises(RegexError, self.book.items)

    def test_a_file_in_use(self):
        self.book.add("tablet", "", "가")
        real, tries = os.replace, []

        def busy(times):
            def replace(a, b):
                tries.append(1)
                if len(tries) <= times:
                    raise PermissionError(13, "쓰는 중")
                return real(a, b)
            return replace
        with mock.patch.object(regexes, "WAIT", 0), mock.patch.object(regexes.os, "replace", busy(2)):
            self.book.add("tablet", "", "나")
        self.assertEqual((len(tries), len(self.book.items())), (3, 2))
        tries.clear()
        with mock.patch.object(regexes, "WAIT", 0), mock.patch.object(regexes.os, "replace", busy(99)), self.assertRaises(RegexError) as e:
            self.book.add("tablet", "", "다")
        self.assertIn("저장하지 못했습니다", str(e.exception))
        self.assertEqual((len(tries), len(self.book.items()), os.listdir(os.path.dirname(self.path))), (3, 2, ["regexes.json"]))


class OnTheServer(ServerBase):
    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.tmp, "regexes.json")
        self.server.regexes = Book(self.path)

    def post(self, body, token=True):
        hdrs = {"Origin": f"http://{self.host}"}
        if token:
            hdrs["X-Tracker-Token"] = self.server.token
        status, _, raw = self.request("POST", "/api/regexes", body, hdrs)
        return status, json.loads(raw)

    def test_edit_and_read(self):
        self.assertEqual(self.get("/api/regexes"), (200, {"items": []}))
        status, res = self.post({"op": "lines", "kind": "waystone", "lines": f"서판\t이름\t{ODD}\n가"})
        self.assertEqual((status, [i["name"] for i in res["items"]]), (200, ["이름", "경로석 1"]))
        self.assertEqual(self.get("/api/regexes")[1]["items"], res["items"])
        self.assertEqual(self.post({"op": "move", "id": 2, "step": 1})[0], 200)
        self.assertEqual(self.post({"op": "delete", "id": 1})[1]["items"][0]["id"], 2)
        for bad in ({"op": "x"}, [], {"op": "add"}, {"op": "delete", "id": "2"}, {"op": "delete", "id": 9}):
            self.assertEqual(self.post(bad)[0], 409, bad)
        self.assertEqual(self.post({"op": "delete", "id": 2}, token=False)[0], 403)
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{")
        self.assertEqual(self.get("/api/regexes")[0], 500)
        os.remove(self.path)
        full = "\n".join(f"{n:03d}" + "가" * 1997 for n in range(300))      # 한도를 꽉 채운 글을 한 번에(\\uXXXX로 적혀 약 3.6MB)
        status, res = self.post({"op": "lines", "kind": "tablet", "lines": full})
        self.assertEqual((status, len(res["items"])), (200, 300))
        status, _, raw = self.request("POST", "/api/regexes", None, {"Origin": f"http://{self.host}", "X-Tracker-Token": self.server.token,
                                      "Content-Type": "application/json", "Content-Length": str(regexes.MAX_BODY + 1)})
        self.assertEqual(status, 413)
        self.assertIn("나눠서", json.loads(raw)["error"])
        self.server.regexes = None
        self.assertEqual((self.get("/api/regexes"), self.post({"op": "delete", "id": 2})[0]), ((200, {"items": []}), 404))


class ReadOnlyPage(Base):
    def test_the_list_is_in_the_page(self):
        b = self.builder()
        b.regexes = [{"id": 1, "kind": "tablet", "name": "이름 가", "text": ODD}]
        webdata.write_site(self.out, os.path.join(ROOT, "web"), b, "2026-12-25 10:00:00")
        text = open(os.path.join(self.out, "data.js"), encoding="utf-8").read()
        self.assertEqual(json.loads(text[text.index("TRACKER_DATA = ") + 15:].strip().rstrip(";"))["regexes"], b.regexes)


class FakeWindows:
    """클립보드와 메모리의 가짜 함수. 부른 차례를 적는다."""

    def __init__(self, fail=None):
        self.fail, self.calls, self.memory, self.put = fail, [], None, None

    def __getattr__(self, name):
        def call(*args):
            self.calls.append(name)
            if name == self.fail:
                return 0
            if name == "GlobalAlloc":
                self.memory = ctypes.create_string_buffer(args[1])
            if name == "SetClipboardData":
                self.put = self.memory.raw
            return ctypes.addressof(self.memory) if name == "GlobalLock" else 1
        return call


class Writing(unittest.TestCase):
    def test_writes_once_and_never_reads(self):
        w = FakeWindows()
        clipboard.write_text(ODD + "😀", 77, api=lambda: (w, w))
        self.assertEqual(w.put.decode("utf-16-le"), ODD + "😀\0")
        self.assertEqual(w.calls, ["GlobalAlloc", "GlobalLock", "GlobalUnlock", "OpenClipboard", "EmptyClipboard", "SetClipboardData", "CloseClipboard"])

    def test_failures_free_the_memory_and_close(self):
        for fail, opened in (("GlobalLock", False), ("OpenClipboard", False), ("EmptyClipboard", True), ("SetClipboardData", True)):
            w = FakeWindows(fail)
            with self.subTest(fail=fail), self.assertRaises(clipboard.ClipboardError):
                clipboard.write_text("가", 77, api=lambda: (w, w))
            self.assertEqual((w.calls.count("GlobalFree"), "CloseClipboard" in w.calls, w.calls.count(fail)), (1, opened, 1))
            if not opened:
                self.assertNotIn("EmptyClipboard", w.calls)      # 있던 내용은 그대로


class LightInWatch(unittest.TestCase):
    def test_no_heavy_modules(self):
        code = "import sys; import tracker.regexes; print([m for m in ('sqlite3','http','tkinter','tracker.vision','tracker.pricing') if m in sys.modules])"
        got = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(got.stdout.strip(), "[]", got.stderr)


if __name__ == "__main__":
    unittest.main()
