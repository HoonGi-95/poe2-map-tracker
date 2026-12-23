"""이름표에 아이콘 주소가 없는 시세 항목의 그림을 시세 목록의 주소에서 받기(사용자 결정 2026-12-23). 그림은 코드로 그린 가짜이고,
받기는 이 PC 안의 시험 서버(127.0.0.1)로만 한다."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from unittest import mock

import tracker.__main__ as M
from tracker import datastate, gamedata, menu, paths, webp
from tracker.png import encode_png

from test_exclude import CONFIG, ROOT, Server, row
from test_vision import CELL, disc, halves

GEMS = "LineageSupportGems"
WEBP = webp.PROBE + b"\0"       # 시험 서버가 주는 그림. 풀기는 fake_decode가 대신한다
BLUE = disc((60, 80, 220))


def no_icon(ref):
    r = row(ref, ref)
    del r["icon"]
    return r


ROWS = [row("Red Gem", "빨간 젬", "/i/red.png"), no_icon("Blue Gem"), no_icon("Sly's Gem"), no_icon("Far Gem"),
        no_icon("Bare Gem"), no_icon("Coin")]


class Codec(unittest.TestCase):
    def test_reads_a_small_picture(self):
        if not webp.available():
            self.skipTest("이 PC에 WebP 이미지 확장이 없음")
        w, h, rows = webp.decode(webp.PROBE)
        self.assertEqual((w, h, [len(r) for r in rows]), (2, 2, [8, 8]))
        for y in rows:
            self.assertEqual((y[3], y[7]), (128, 128))              # 알파
            self.assertGreater(y[0], y[2] + 100)                    # 붉은색(순서가 RGBA)
            self.assertLess(abs(y[0] - 200), 25)                    # 알파를 곱하지 않은 색

    def test_bad_data(self):
        for data in (b"", b"\x89PNG", b"RIFF\0\0\0\0WEBP", webp.PROBE[:40]):
            with self.subTest(data[:12]), self.assertRaises((OSError, ValueError)):
                webp.decode(data)

    def test_no_codec(self):
        with mock.patch.object(webp, "decode", side_effect=OSError(-2003292336, "COMPONENTNOTFOUND")):
            self.assertFalse(webp.available())

    def test_watch_does_not_load_it(self):
        code = "import sys, tracker.__main__, tracker.overlay, tracker.tray; print(sorted(sys.modules))"
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True).stdout
        self.assertIn("tracker.tray", out)
        self.assertNotIn("tracker.webp", out)
        self.assertNotIn("tracker.gamedata", out)


class Fetch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {paths.ENV: tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.root, self.block = paths.path("gamedata"), paths.path("update_block")
        self.server = Server(self, {"red": "red"}, ROWS, {})
        base = self.server.base
        self.listed = [
            {"id": "red", "name": "Red Gem", "image": base + "/n/Red.webp"},            # 이름표에 아이콘이 있다
            {"id": "blue", "name": "Blue Gem", "image": base + "/n/Blue Gem.webp"},     # 주소에 빈칸
            {"id": "sly", "name": "Sly's Gem", "image": base + "/n/Sly's.webp"},
            {"id": "far", "name": "Far Gem", "image": "http://127.0.0.1:1/n/Far.webp"},  # 설정에 없는 곳
            {"id": "bare", "name": "Bare Gem"},
            {"id": "new", "name": "Not In Table", "image": base + "/n/New.webp"}]
        self.server.pages["/p/" + GEMS] = json.dumps({"items": self.listed}).encode()
        self.server.pages["/p/Currency"] = json.dumps(
            {"items": [{"id": "coin", "name": "Coin", "image": base + "/n/Coin.webp"}]}).encode()       # 설정에 없는 항목
        self.server.pages.update({"/n/Blue%20Gem.webp": WEBP, "/n/Sly's.webp": WEBP})
        self.cfg = self.server.cfg
        self.cfg.update(price_categories=["Currency", GEMS], ninja_icons={"categories": [GEMS], "origin": base}, exclude_items=[])
        real = webp.decode
        decode = mock.patch.object(webp, "decode", lambda data: BLUE if data == WEBP else (2, 2, []) if data == webp.PROBE else real(data))
        decode.start()
        self.addCleanup(decode.stop)
        self.data = gamedata.GameData(self.root)
        self.lines = []

    NEW = ["/n/Blue%20Gem.webp", "/n/Sly's.webp"]

    def update(self, **kw):
        self.data.update(self.cfg, log=self.lines.append, **kw)
        return self.server.paths()

    def items(self):
        return {i["en"]: i for i in self.data.items()}

    def test_only_rows_without_an_icon_are_fetched(self):
        self.data.update(self.cfg, log=self.lines.append)
        self.assertEqual({ua for _, ua in self.server.calls}, {self.cfg["user_agent"]})
        self.assertEqual(sorted(self.server.paths()), sorted(["/names", "/p/Currency", "/p/" + GEMS, "/i/red.png", *self.NEW]))
        items = self.items()
        self.assertEqual([items[n]["icon"] for n in ("Far Gem", "Bare Gem", "Coin")], [None] * 3)
        self.assertEqual(items["Red Gem"]["icon_url"], self.server.base + "/i/red.png")
        key = items["Blue Gem"]["icon"]
        self.assertEqual(self.data.load_icon(key), BLUE)                        # PNG로 바꿔 둔다
        self.assertEqual(set(self.data.signatures(CELL)), {items[n]["icon"] for n in ("Red Gem", "Blue Gem", "Sly's Gem")})
        self.assertEqual(self.update(), ["/names"])                             # 있는 것은 다시 받지 않는다

    def test_origin_must_be_the_same(self):
        same = gamedata._same_origin
        self.assertTrue(same("https://a.b/x y.webp", "https://a.b"))
        for url in ("http://a.b/x", "https://a.b.evil/x", "https://a.b@evil/x", "https://a.b:8443/x", "file:///x", None, 3, "https://[x"):
            self.assertFalse(same(url, "https://a.b"), url)
        self.assertFalse(same("/x", ""))

    def test_redirect_elsewhere_is_not_followed(self):
        other = Server(self, {}, [], {})
        other.pages["/n/x.webp"] = WEBP
        handler = self.server.http.RequestHandlerClass
        get = handler.do_GET

        def do_get(h):
            if h.path != "/n/Sly's.webp":
                return get(h)
            h.send_response(302)
            h.send_header("Location", other.base + "/n/x.webp")
            h.end_headers()
        with mock.patch.object(handler, "do_GET", do_get):
            self.update()
        self.assertEqual(other.paths(), [])
        self.assertEqual(list(datastate.read_icon_failures(self.root)), [self.server.base + "/n/Sly's.webp"])

    def test_404_is_remembered_and_429_stops(self):
        self.server.codes["/n/Sly's.webp"] = 404
        self.update()
        self.assertNotIn("/n/Sly's.webp", self.update(retry_failed_icons=False))
        self.server.codes["/n/Sly's.webp"] = 429
        with self.assertRaises(urllib.error.HTTPError):
            self.update()

    def test_without_the_codec_nothing_is_asked(self):
        with mock.patch.object(webp, "available", lambda: False):
            self.assertEqual(sorted(self.update()), sorted(["/names", "/p/Currency", "/p/" + GEMS, "/i/red.png"]))
        self.assertIn("2개는 이 PC에 WebP를 여는 기능", self.lines[-1])
        self.assertEqual(len(self.data.signatures(CELL)), 1)
        self.assertIsNone(datastate.missing(self.root, self.cfg))               # 켤 때마다 다시 묻지 않는다
        self.assertEqual(self.update(), ["/names", *self.NEW])                  # 깔고 나서 update-data를 하면 받는다

    def test_broken_picture_stays_unknown(self):
        self.server.pages["/n/Sly's.webp"] = b"<html>"
        self.update()
        self.assertEqual(len(self.data.signatures(CELL)), 2)

    def test_empty_band_is_trimmed(self):
        self.cfg["ninja_icons"]["trim"] = 4
        self.update()
        w, h, rows = self.data.load_icon(self.items()["Blue Gem"]["icon"])
        self.assertEqual((w, h, rows), (60, 60, [r[:240] for r in BLUE[2][:60]]))
        with mock.patch.object(webp, "decode", lambda _: BLUE):
            self.assertEqual(gamedata.ninja_image(b"", 64), BLUE)               # 그림보다 크면 자르지 않는다

    def test_off_by_settings(self):
        self.cfg["ninja_icons"] = {"categories": [], "origin": self.server.base}
        self.assertNotIn("/n/Sly's.webp", self.update())
        self.assertIsNone(datastate.missing(self.root, self.cfg))

    def launch(self, manual=False, now=1e9):
        """watch를 한 번 켠 것과 같은 판단(test_exclude.AutoFetch.launch와 같다)."""
        block = datastate.blocked(datastate.read_block(self.block), self.cfg, manual, now)
        plan = menu.auto_update_plan(datastate.missing(self.root, self.cfg), True, False, block)
        if plan == "start":
            with redirect_stdout(io.StringIO()):
                try:
                    M.update_data(self.cfg, now=lambda: now, auto=not manual)
                except SystemExit:
                    plan = "failed"
        return plan, self.server.paths()

    def test_pc_with_old_data_gets_them_once(self):
        now = self.cfg.pop("ninja_icons")
        self.update()
        self.assertIsNone(datastate.missing(self.root, self.cfg))
        self.cfg["ninja_icons"] = now
        self.assertEqual(datastate.missing(self.root, self.cfg), datastate.NO_NINJA)
        self.server.codes["/names"] = 503
        self.assertEqual(self.launch()[0], "failed")
        self.assertEqual(self.launch(), ("blocked", []))                        # 5xx도 켤 때마다 다시 보내지 않는다
        self.server.codes.clear()
        self.assertEqual(self.launch(manual=True), ("start", ["/names", *self.NEW]))
        self.assertEqual(self.launch(), (None, []))

    def test_jewels_and_these_are_fetched_in_one_go(self):
        """경로석·서판까지만 받아 둔 PC: 뺄 종류(주얼)와 이 그림이 함께 없어도 받기는 한 번이다."""
        now = self.cfg.pop("ninja_icons")
        self.update()
        self.cfg.update(ninja_icons=now, exclude_items=CONFIG["exclude_items"])
        os.remove(os.path.join(self.root, datastate.EXCLUDED_KINDS))
        self.assertEqual(datastate.missing(self.root, self.cfg), datastate.NO_EXCLUDED)
        self.assertEqual(self.launch(), ("start", ["/names", *self.NEW]))
        self.assertEqual(self.launch(), (None, []))

    def test_new_price_category_on_a_pc_with_old_data(self):
        """Forgemarks(사용자 결정 2026-12-23): 앞 버전으로 받아 둔 PC는 그 목록과 새 아이콘만 한 번 더 받는다. 이름표에 아이콘이 없는
        줄은 poe.ninja 그림을 받지 않는다(혈통 젬만 허락받음)."""
        every = CONFIG["price_categories"]
        self.assertEqual(every[-1], "Forgemarks")
        base = self.server.base
        rows = [*ROWS, row("Ash Forgemark", "재 표식", "/i/red2.png"), no_icon("Bare Forgemark")]
        self.server.pages["/names"] = "\n".join(json.dumps(r).replace('"/i/', f'"{base}/i/') for r in rows).encode()
        self.server.pages["/i/red2.png"] = self.server.pages["/i/red.png"]
        for c in every:
            self.server.pages.setdefault("/p/" + c, b'{"items": []}')
        self.server.pages["/p/Forgemarks"] = json.dumps({"items": [
            {"id": "ash", "name": "Ash Forgemark", "image": base + "/n/Ash.webp"},
            {"id": "bare", "name": "Bare Forgemark", "image": base + "/n/Bare.webp"}]}).encode()
        for stale in (False, True):
            with self.subTest(stale=stale):
                self.cfg["price_categories"] = every[:-1]
                self.update()
                self.assertIsNone(datastate.missing(self.root, self.cfg))
                self.cfg["price_categories"] = every
                if stale:                                                       # 받은 지 60분이 넘은 목록은 조건부로 다시 묻는다
                    os.remove(datastate.price_path(self.root, self.cfg["league"], "Forgemarks"))
                    os.remove(self.data.icon_path(gamedata._icon_key(base + "/i/red2.png")))
                    for c in every[:-1]:
                        os.utime(datastate.price_path(self.root, self.cfg["league"], c), (1, 1))
                self.assertIn("시세 항목이 없습니다", datastate.missing(self.root, self.cfg))
                plan, sent = self.launch()
                old = ["/p/" + c for c in every[:-1]] if stale else []
                self.assertEqual((plan, sent), ("start", ["/names", *old, "/p/Forgemarks", "/i/red2.png"]))
                self.assertIsNone(self.items()["Bare Forgemark"]["icon"])       # 모름으로 남는다
                self.assertEqual(self.launch(), (None, []))

    def test_repository_setting_is_narrow(self):
        self.assertEqual(CONFIG["ninja_icons"], {"categories": [GEMS], "origin": "https://assets.poe.ninja", "trim": 4})


class Tool(unittest.TestCase):
    """tools/ninja_icon_match.py: 요청 없이 받아 둔 것만 견준다."""

    def test_compares_pairs(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        self.addCleanup(sys.path.remove, os.path.join(ROOT, "tools"))
        import ninja_icon_match as T
        origin = "https://assets.poe.ninja"
        art = {"red": disc((200, 40, 40)), "green": disc((40, 190, 60)), "two": halves((220, 200, 60), (60, 80, 220))}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {paths.ENV: tmp}), \
                mock.patch.object(gamedata, "_get", side_effect=AssertionError("요청함")), \
                mock.patch.object(gamedata, "_get_image", side_effect=AssertionError("요청함")):
            data = gamedata.GameData(paths.path("gamedata"))
            os.makedirs(data.icon_dir)
            os.makedirs(data.list_dir)
            for k, v in art.items():
                with open(data.icon_path(k), "wb") as f:
                    f.write(encode_png(*v))
            with open(data.items_path, "w", encoding="utf-8") as f:
                json.dump([{"id": k, "category": GEMS, "en": k, "ko": k, "icon": k,
                            "icon_url": f"{origin}/two.webp" if k == "two" else f"https://x/{k}.png"} for k in art], f)
            with open(datastate.price_path(data.root, CONFIG["league"], GEMS), "w", encoding="utf-8") as f:
                json.dump({"items": [{"id": k, "image": f"{origin}/a/{k}%27s.webp"} for k in art]}, f)
            data.build_signatures(CELL, lambda *_: None)
            folder = os.path.join(tmp, "w")
            os.makedirs(folder)
            for k in ("red", "green"):
                with open(os.path.join(folder, k + "'s.webp"), "wb") as f:
                    f.write(k.encode())

            def run(*args, shown=None):
                out = io.StringIO()
                with redirect_stdout(out), mock.patch.object(webp, "decode", lambda d: art[(shown or {}).get(d.decode(), d.decode())]):
                    T.main(list(args))
                return out.getvalue()
            self.assertEqual(run("--list", "9").splitlines(), [f"{GEMS}\t{k}\t{origin}/a/{k}%27s.webp" for k in ("red", "green")])
            self.assertIn("견준 아이템 2개 중 poe.ninja 그림으로 알아본 것 2개", run("--webp", folder))
            self.assertIn("견준 아이템 2개 중 poe.ninja 그림으로 알아본 것 1개", run("--webp", folder, shown={"red": "two"}))
            self.assertIn("two: 제 점수", run("--received"))


if __name__ == "__main__":
    unittest.main()
