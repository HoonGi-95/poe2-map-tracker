"""통계 화면의 메뉴 넷: 요약, 기록, 옵션 비교, 정리할 것(사용자 결정 2026-12-22, docs/web-api.md "화면 구성").

브라우저 없이 node와 가짜 DOM(tests/fake_dom.js)으로 진짜 화면 파일을 돌린다(tests/stats_views_node.js). 가짜 기록
(tests/options_fixture.py)으로 stats가 만드는 정적 화면을 만들고, 그 파일을 그대로(static) 또는 가짜 편집 서버(http)로 읽는다.
확인하는 것: 메뉴 이동, 막대·카드·판 줄 고르기(목록은 그대로), 예전 주소 잇기, 거르기·정렬, 접힌 영역, 옵션 비교의 칸과 점,
고치기 단추가 모두 있는지, 지운 뒤 갈 곳, 쓰기 뒤에는 새로 읽는지.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))

from tracker import webdata  # noqa: E402
from tracker.store import Store  # noqa: E402
import options_fixture as fx  # noqa: E402

BID, OPEN_BID = 3, 6


def make_site(out):
    """가짜 기록 묶음 6개(묶음당 판 10개). 묶음 6은 기록 중, 묶음 2의 첫 판은 캡처 없음(뺀 판), 묶음 3의 판 1은 손으로 추가,
    판 2는 수정됨. 판 37(묶음 4)은 분석 전. 묶음 3의 판 9는 캡처에서 경로석·주얼 두 칸과 장비 하나를 뺐다."""
    store = Store(":memory:", "Standard")
    db = store.db
    fx.synthetic(db, batches=6, runs_per_batch=10)
    db.execute("UPDATE batches SET closed_at = NULL WHERE id = ?", (OPEN_BID,))
    r2 = db.execute("SELECT MIN(id) FROM runs WHERE batch_id = 2").fetchone()[0]
    db.execute("DELETE FROM rewards WHERE capture_id IN (SELECT id FROM captures WHERE run_id = ?)", (r2,))
    db.execute("DELETE FROM captures WHERE run_id = ?", (r2,))
    db.execute("UPDATE runs SET status = 'skipped' WHERE id = ?", (r2,))
    r3 = db.execute("SELECT MIN(id) FROM runs WHERE batch_id = ?", (BID,)).fetchone()[0]
    db.execute("UPDATE runs SET source = 'manual', level = 0, seed = 0, waystone = NULL, waystone_info = NULL WHERE id = ?", (r3,))
    db.execute("UPDATE runs SET source = 'edited' WHERE id = ?", (r3 + 1,))
    db.execute("UPDATE captures SET excluded = ? WHERE run_id = ?", (json.dumps([[0, 1, "waystone"], [2, 3, "jewel"], [1, 5, "large", 3, 2]]), r3 + 8))
    # 맵 이름을 아는 지역 둘(하나는 손으로 추가한 판의 area와 같다). 나머지는 모름
    areas = [a for (a,) in db.execute("SELECT area FROM runs WHERE id IN (?, ?) ORDER BY id", (r3, r3 + 1))]
    db.executemany("INSERT INTO area_names (area, name) VALUES (?, ?)", [(areas[0], "예시 맵 가"), (areas[1], "예시 맵 나")])
    db.commit()
    builder = webdata.Builder(db, fx.basis(), "Standard", 0.0, out, "../captures/")
    webdata.write_site(os.path.join(out, "stats"), os.path.join(ROOT, "web"), builder, "2026-12-11 12:00:00")
    return os.path.join(out, "stats")


@unittest.skipUnless(shutil.which("node"), "node가 없음")
class StatsViews(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        site = make_site(tmp)
        got = subprocess.run(["node", os.path.join(ROOT, "tests", "stats_views_node.js"), os.path.join(ROOT, "web"), site,
                              str(BID), str(OPEN_BID)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        if got.returncode != 0:
            raise AssertionError(got.stderr)
        cls.out = json.loads(got.stdout)
        cls.batch = cls.read(os.path.join(site, f"batch-{BID}.js"), "] = ")["batch"]
        cls.runs = cls.read(os.path.join(site, f"batch-{BID}.js"), "] = ")["batch"]["runs"]
        cls.list = cls.read(os.path.join(site, "data.js"), "= ")["batches"]["Standard"]["batches"]
        cls.options = cls.read(os.path.join(site, "options.js"), "= ")

    @staticmethod
    def read(path, mark):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        return json.loads(text[text.index(mark) + len(mark):].strip().rstrip(";"))

    def test_batch_names(self):
        """이름이 있으면 묶음을 가리키는 곳마다 이름과 번호. 이름은 글자로만 들어간다."""
        n, name = self.out["names"], "<img src=x> 이름"
        both = f"{name} · 묶음 {BID}"
        self.assertEqual(n["bar"][0], name)
        self.assertTrue(n["bar"][1].startswith(f"{both}, 시간당 "), n["bar"][1])
        self.assertIn(name, n["home"])
        self.assertEqual((n["h2"], n["small"], n["card"], n["other"]), (f"{name} 묶음 {BID}", f"묶음 {BID}", f"{name} 묶음 {BID}", "묶음 1"))
        self.assertEqual(n["title"], f"{both} · 통계")
        self.assertEqual((n["search"], n["rename"], n["renameOpen"]), ([BID], True, True))
        self.assertIn(both, n["combos"])
        self.assertIn(f"묶음 {OPEN_BID}, {both}", n["unknown"])
        self.assertIn(f"{both} · 판 2", n["unknown"])
        self.assertEqual(n["imgs"], 0)

    def test_price_times_and_categories_not_received(self):
        p, todo = self.out["prices"], "아직 받지 않았습니다. 은신처에서 [통계]를 누르면 받습니다."
        self.assertEqual({k: v["label"] for k, v in p.items()}, {
            "same": "시세 12-25 00:20", "hours": "시세 12-25 09:10 ~ 14:20", "days": "시세 12-23 ~ 12-25",
            "missing": "일부 시세 없음 12-25 00:20", "failed": "일부 시세 없음 12-25 00:20", "none": "시세 없음"})
        self.assertIn("2026-12-23 21:10 ~ 2026-12-25 00:20", " ".join(p["days"]["more"]))
        self.assertIn("받은 때가 다릅니다", " ".join(p["days"]["more"]))
        self.assertNotIn("받은 때가 다릅니다", " ".join(p["same"]["more"]))
        for name, shown in (("same", False), ("missing", True), ("failed", False), ("none", True)):
            self.assertEqual((todo in " ".join(p[name]["more"]), todo in p[name]["items"]), (shown, shown), name)
        self.assertTrue(p["missing"]["told"])
        self.assertTrue(all(t and todo in t for t in p["missing"]["told"]))
        self.assertIn("network down", " ".join(p["failed"]["more"]))

    def test_other_leagues_only_when_they_have_records(self):
        o = self.out["leagues"]
        there = [["지난 리그 (묶음 2개)", "#/league/%EC%A7%80%EB%82%9C%20%EB%A6%AC%EA%B7%B8"]]
        self.assertEqual({k: v["links"] for k, v in o.items()}, {"one": [], "empty": [], "two": there, "fresh": there})
        self.assertTrue(all(v["select"] == 0 and v["note"] for v in o.values()))
        self.assertEqual((o["two"]["last"], o["fresh"]["last"]), ("other-leagues", "other-leagues"))
        self.assertIn("[다른 리그 기록 보기]에", o["fresh"]["body"])
        t = o["two"]["there"]
        self.assertEqual((t["asked"], t["hidden"], t["links"]), ("지난 리그", False, 0))
        self.assertIn("다른 리그의 기록을 보고 있습니다: 지난 리그", t["note"])
        self.assertTrue(all("%EC%A7%80%EB%82%9C" in href for href in t["menu"]), t["menu"])
        self.assertTrue(o["two"]["regexNote"][0].startswith("#/regex/"))
        self.assertTrue(o["two"]["regexNote"][1])           # 리그와 상관없는 화면에는 다른 리그 안내가 없다
        self.assertTrue(o["two"]["back"])

    def test_regexes(self):
        r = self.out["regex"]
        self.assertEqual(r["menu"], "정규식")
        self.assertEqual(r["rows"], ['<b>이름</b> 가12자"가|나: [0-9]"복사고치기▲▼삭제', "이름 나1자다복사고치기▲▼삭제"])
        self.assertEqual((r["before"], r["copied"]), (0, ['"가|나: [0-9]"']))
        self.assertIn("Ctrl+V", r["said"])
        self.assertEqual((r["error"], r["closed"]), ("안 됩니다", 0))
        self.assertEqual(r["posts"][1:], [
            {"op": "add", "kind": "tablet", "name": "", "text": "라"}, {"op": "lines", "kind": "tablet", "lines": "가\t나"},
            {"op": "move", "id": 2, "step": -1}, {"op": "delete", "id": 2}])
        self.assertIn("아직 없습니다", r["empty"])

    def test_answers(self):
        r = self.out["answers"]
        self.assertIn("기억해", r["card"])
        self.assertEqual(r["rows"], ["보상 아님답한 칸 2개지우기", "<b>가짜</b>답한 칸 1개지우기"])
        self.assertEqual((r["pic"], r["posts"]), ("/api/answers/7/image", [{"id": 7}, ["/api/answers/restore", {"id": 7}]]))
        self.assertEqual(r["back"], [2, "되돌렸습니다."])
        self.assertEqual(r["order"], [3, 2, 1, 9, 8])       # 엇갈린 것끼리 맨 앞에
        (said, n), = r["clash"]
        self.assertEqual(n, 3)
        self.assertIn("같은 그림에 답이 엇갈립니다: 나 / 보상 아님 / 라.", said)
        self.assertIn("틀린 쪽을 지우면", said)
        self.assertEqual(len(r["left"]), 1)
        self.assertIn("아직 없습니다", r["empty"])

    def test_server_off_says_the_same_everywhere(self):
        r = self.out["answers"]
        self.assertEqual((r["before"], r["locked"], r["open"]), ([False] * 4, [True] * 4, 0))
        off = "편집 서버가 꺼졌습니다. 오버레이의 [통계]로 다시 여세요."
        self.assertEqual(r["off"], [[off, False]] * 6)
        self.assertEqual(r["reloads"], [0, 1])
        self.assertEqual(r["said"], [False, False])     # 보던 화면에는 안내가 없으니 알림 줄로 알린다
        self.assertEqual(r["twice"], [0] * 6)           # 본문에 안내가 있으면 알림 줄은 감춘다
        self.assertTrue(r["foot"])                      # "닫으면 저절로 꺼집니다"는 이미 꺼졌으면 숨긴다

    def test_hidden_buttons_stay_hidden_when_disabled(self):
        """서버가 꺼지면 .btn:disabled의 반투명이 숨겨 둔 [삭제]를 드러내던 것."""
        with open(os.path.join(ROOT, "web", "style.css"), encoding="utf-8") as f:
            self.assertIn(".bcard .row-del:disabled { visibility: hidden; }", f.read())

    def test_deaths(self):
        self.assertEqual(self.out["deaths"]["menu"], "사망")
        r = self.out["deathsEdit"]
        for part in ("파티원의 죽음", "모두 20판 중 2판 사망 (10%)", "경로석 모름 8판 중 1판 사망", "나 #%", "5–9", "판 적음", "그 전의 판 7개는 뺐습니다", "죽었다 살아 나옴"):
            self.assertIn(part, r["text"])
        self.assertIn("<b>나</b> 5%", r["rows"][0])
        self.assertIn("분석 전이 기능 전의 판", r["rows"][1])
        self.assertIn("사망 표시 지우기", r["rows"][0])
        self.assertIn("경로석 모름(등록하지 않은 판)", r["rows"][1])
        self.assertNotIn("사망 표시 지우기", r["rows"][1])      # 기록 중인 묶음은 고치지 않는다
        self.assertIn("되돌릴 수 있습니다", r["asked"])
        self.assertEqual([(p["op"], p["run"], p.get("died")) for p in r["posts"]], [("run.died", 9, False), ("run.delete", 9, None)])

    def test_edit_log_has_only_close(self):
        self.assertEqual((self.out["leagues"]["two"]["log"], self.out["leagues"]["two"]["closed"]), (["닫기"], 0))

    def test_map_names(self):
        """맵 칸은 이름(지역 ID는 풍선말로), 모르면 지역 ID. 손으로 추가한 판은 적은 글 그대로."""
        shown = self.out["maps"]        # 처음에는 앞의 몇 판만 보인다
        want = [[r["area_name"] or r["area"], r["area"] if r["area_name"] else None] for r in self.runs]
        self.assertGreaterEqual(len(shown), 5)
        self.assertTrue(all(m in want for m in shown), shown)
        self.assertIn(["예시 맵 나", self.runs[1]["area"]], shown)
        first = self.runs[0]
        self.assertEqual((first["source"], first["area_name"]), ("manual", None))
        self.assertEqual({r["area_name"] for r in self.runs}, {None, "예시 맵 가", "예시 맵 나"})

    def test_home(self):
        o = self.out["home"]
        self.assertEqual(o["menus"], ["요약", "기록", "옵션 비교", "사망", "정규식", "정리할 것"])
        self.assertEqual(o["menu"], "요약")
        div = sum(b["divine"] for b in self.list)
        hours = sum(b["seconds"] for b in self.list) / 3600
        self.assertIn(f"{div / hours:.2f}", o["big"])
        self.assertEqual([b[0] for b in o["bars"]], [1, 2, 3, 4, 5, 6])
        self.assertTrue(all(href == f"#/batch/{bid}" for bid, href, _, _ in o["bars"]))
        ranked = sorted(self.list, key=lambda b: b["divine_per_hour"])
        marks = {bid: cls for bid, _, cls, _ in o["bars"]}
        self.assertIn("is-best", marks[ranked[-1]["id"]])
        self.assertIn("is-worst", marks[ranked[0]["id"]])
        self.assertIn("is-open", marks[OPEN_BID])
        self.assertIn("기록 중", o["bars"][-1][3])                   # 색만이 아니라 글로도
        self.assertIn(f"묶음 {ranked[-1]['id']}", o["best"])
        self.assertIn(f"묶음 {ranked[0]['id']}", o["worst"])
        self.assertIn("시세", o["price"])

    def test_waiting_captures_are_told_first(self):
        o = self.out["learn"]
        for name in ("waiting", "empty"):
            self.assertIn("캡처 7장의 값이 아직 없습니다", o[name]["card"], name)
            self.assertIn("숫자 알려 주기", o[name]["card"])
            self.assertEqual((o[name]["place"], o[name]["href"], o[name]["note"]), (1, "#/glyphs", False))     # 숨은 제목 바로 다음
            self.assertEqual((o[name]["todoCard"], o[name]["todoNote"]), (False, True))
        self.assertIn("숫자 2개만 더 알려 주세요", o["more"]["card"])      # 못 익힌 숫자가 캡처에 나왔다
        self.assertIn("8, 9", o["more"]["card"])
        for name in ("waiting", "more"):          # 묶음 이름도 같은 화면에 그대로
            self.assertRegex(o[name]["best"], r"지어낸 이름 (\d+) 묶음 \1")
        self.assertEqual((o["nothing"]["card"], o["nothing"]["note"]), (None, True))     # 미룬 것이 없으면 전처럼 작은 줄
        self.assertEqual((o["made"]["card"], o["made"]["note"]), (None, False))

    def test_teaching_digits_from_start_to_the_result(self):
        """[숫자 알려 주기]: 첫 화면, 한 칸씩, 되묻기, 끝. 모르는 모양이 많은 칸부터 묻고 0~9를 두 칸씩 보면 멈춘다."""
        t = self.out["teach"]
        self.assertIn("처음 한 번만", t["intro"])
        self.assertIn("칸 왼쪽 위에 찍힌 숫자가 어떻게 생겼는지 한 번만 알려 주세요", t["intro"])
        self.assertIn("캡처 7장이 계산을 기다리고 있습니다", t["intro"])
        self.assertTrue(t["frame"])
        for word in ("px", "기준 모양", "견본", "로마"):
            self.assertNotIn(word, t["intro"] + t["ask"] + t["doubt"] + t["done"])
        self.assertIn("px", t["details"])
        self.assertIn("값이 0으로 나옵니다", t["details"])
        self.assertIn("노란 테두리 안의 숫자는?", t["ask"])
        self.assertIn("1번째 칸", t["ask"])
        self.assertEqual(t["firstAsked"], "1023")                   # 모양이 가장 많은 칸부터
        self.assertEqual(t["known"], ["0", "1", "2", "3"])
        self.assertIn("4, 5, 6, 7, 8, 9가 남았습니다", t["second"])
        self.assertIn("보이는 숫자만", t["badInput"])
        self.assertEqual(t["back"], "1023")                         # 이전 칸은 친 것을 그대로 보인다
        self.assertEqual(t["asked"], 5)         # 셋이면 0~9가 다 나오고, 한 번만 나온 숫자를 볼 두 칸을 더. "1"은 묻지 않는다
        self.assertIn("4567이라고 치셨는데 4587처럼 보입니다. 맞게 치셨나요?", t["doubt"])
        self.assertEqual(t["buttons"], ["4567이 맞아요", "고칠게요"])
        self.assertEqual([[a["count"], a["sure"]] for a in t["posts"][1]["answers"]], [["1023", False], ["4567", True], ["89", False], ["12", False], ["4", False]])
        self.assertIn("다 됐습니다. 캡처 7장을 계산했습니다.", t["done"])
        self.assertIn("8, 9는 캡처에서 아직 찾지 못했습니다", t["done"])
        self.assertEqual(t["see"], ["#/", True])
        self.assertIn("은신처에서 [통계]를 누르면 계산합니다", t["inMap"])
        self.assertEqual([a["count"] for a in t["early"]], ["1023"])         # [여기까지만 하고 계산하기]

    def test_a_saved_answer_is_asked_again_with_its_picture_and_as_an_old_one(self):
        """전에 저장한 답을 되물을 때: 오래된 캡처라도 그림이 나오고, 방금 친 것처럼 묻지 않는다."""
        t = self.out["teach"]
        self.assertEqual(t["old"], [
            {"q": ["전에 41이라고 알려 주셨는데 411처럼 보입니다. 맞게 알려 주셨나요?", "칸 왼쪽 위의 숫자는?"], "src": "/old.png", "frame": False},
            {"q": ["전에 89라고 알려 주셨는데 88처럼 보입니다. 맞게 알려 주셨나요?", "노란 테두리 안의 숫자는?"], "src": "/x.png", "frame": True},
            {"q": ["1023이라고 치셨는데 1028처럼 보입니다. 맞게 치셨나요?", "노란 테두리 안의 숫자는?"], "src": "/x.png", "frame": True}])
        first, second = ({(a["capture_id"], a["col"]): (a["count"], a["sure"]) for a in p["answers"]} for p in t["oldPosts"])
        self.assertEqual(first, {(5, 3): ("41", False), (5, 4): ("12", True), (1, 3): ("89", False), (1, 1): ("1023", False)})
        self.assertEqual(second, {(5, 3): ("411", True), (5, 4): ("12", True), (1, 3): ("89", True), (1, 1): ("1023", True)})

    def test_a_wrong_number_of_digits_is_asked_without_a_reading(self):
        """모르는 숫자가 든 칸을 잘못 치면 읽은 값 대신 숫자가 몇 개로 보이는지 말한다. 쓰지 못한 칸이 있으면 캡처에 없다고 하지 않는다."""
        t = self.out["teach"]
        self.assertEqual(t["short"], ["1023이라고 치셨는데 숫자가 3개로 보입니다. 맞게 치셨나요?", "1023이라고 치셨는데 숫자가 더 많아 보입니다. 맞게 치셨나요?"])
        self.assertIn("8, 9는 아직 익히지 못했습니다", t["shortDone"])
        looks = ("1028처럼 보입니다.", "숫자가 3개로 보입니다.", "숫자가 더 많아 보입니다.")
        self.assertEqual(t["six"], [[f"전에 1023이라고 알려 주셨는데 {x}", "맞게 알려 주셨나요?"] for x in looks]
                         + [[f"1023이라고 치셨는데 {x}", "맞게 치셨나요?"] for x in looks])      # 줄은 두 문장 사이에서만 바뀐다

    def test_a_confirmed_typo_does_not_end_the_teaching(self):
        """411을 41로 치고 맞다고 해도 1이 든 다른 칸을 더 알려 줄 수 있고, 안내도 그렇게 말한다."""
        t = self.out["teach"]["typo"]
        self.assertEqual((t["cols"][0], t["known"]), (0, []))       # 41로 친 411은 4도 1도 가르치지 못한다
        self.assertIn("아직 익히지 못했습니다. 아직 묻지 않은 칸이 캡처에 있습니다. 그런 칸을 더 알려 주시면 익힙니다.", t["done"])
        self.assertNotIn("나중에 나오면", t["done"])
        self.assertEqual(set(t["cols"] + t["more"]) & {3, 4}, {3, 4})     # 1이 든 두 칸(14, 31)을 모두 물었다
        self.assertTrue(t["more"])
        self.assertIn(["41", True], t["sent"])
        self.assertIn("나중에 나오면", t["end"])            # 더 물을 칸이 없다

    def test_teaching_stops_when_the_missing_digit_is_not_there(self):
        """캡처에 없는 숫자를 찾으려고 숫자 없는 칸을 계속 묻지 않는다. 첫 화면의 칸 수와 묻는 수가 비슷하다."""
        t = self.out["teach"]
        self.assertEqual(t["noisy"].count("-"), 2, t["noisy"])      # 얻은 것 없이 두 번이면 의심스러운 칸은 그만
        self.assertEqual(set("".join(t["noisy"])) - {"-"}, set("012345689"))
        promised = int(re.search(r"칸 (\d+)개쯤", t["promised"])[1])
        self.assertLessEqual(abs(promised - len(t["noisy"])), 2, (promised, t["noisy"]))
        self.assertIn("7은 캡처에서 아직 찾지 못했습니다", t["noisyDone"])

    def test_best_is_never_below_average(self):
        """최고·최저는 평균에 들어간 묶음 중에서 고른다. 기록 중인 묶음도."""
        r = self.out["ranks"]
        for name, best, worst in (("openHigh", 3, 1), ("openLow", 2, 3), ("openMiddle", 2, 1), ("dense", 11, 1)):
            c = r[name]
            self.assertIn(f"묶음 {best}", c["best"], name)
            self.assertIn("평균보다 높음", c["best"], name)
            self.assertIn(f"묶음 {worst}", c["worst"], name)
            self.assertIn("평균보다 낮음", c["worst"], name)
            self.assertIn(c["avg"], c["big"], name)                 # 큰 수와 평균선은 같은 값
            self.assertIn("is-best", c["bars"][best - 1][0])
            self.assertIn("is-worst", c["bars"][worst - 1][0])
        self.assertIn("기록 중이라 바뀔 수 있음", r["openHigh"]["best"])
        self.assertNotIn("기록 중", r["openMiddle"]["best"] + r["openMiddle"]["worst"])
        self.assertIn("is-open", r["openHigh"]["bars"][2][0])
        self.assertIn("(기록 중 · 최고)", r["openHigh"]["bars"][2][1])
        self.assertIn("기록중최고", r["openHigh"]["cards"][0].replace(" ", ""))
        self.assertIn("최고", r["dense"]["bars"][10][2])

    def test_rank_with_nothing_to_compare(self):
        r = self.out["ranks"]
        for name in ("oneClosed", "onlyOpen", "openEmpty"):
            self.assertIn("묶음 1", r[name]["best"], name)
            self.assertIn("평균과 같음", r[name]["best"], name)
            self.assertIn("견줄 다른 묶음이 없습니다.", r[name]["worst"], name)
            self.assertNotIn("최고", "".join(r[name]["cards"]), name)
        for part in ("best", "worst"):
            self.assertIn("아직 가치를 낼 수 있는 묶음이 없습니다.", r["onlyOpenEmpty"][part])

    def test_home_does_not_wait_for_options(self):
        self.assertEqual(self.out["homeEarly"], {"card": True, "waiting": 1})
        self.assertEqual((len(self.out["home"]["value"]), len(self.out["home"]["time"])), (3, 3))
        self.assertTrue(all("+" in t for t in self.out["home"]["value"]))
        self.assertTrue(all("판당 +" in t for t in self.out["home"]["time"]))

    def test_badge_counts_kinds_of_work(self):
        self.assertEqual(self.out["home"]["badge"], "1")            # 분석 안 된 판만 있다
        self.assertIn("아직 분석 안 된 판 1판", self.out["home"]["badgeTitle"])
        self.assertIn("1판", self.out["home"]["todo"])

    def test_unanalyzed_card_says_what_to_do(self):
        card, = [t for t in self.out["todoStatic"] if t.startswith("아직 분석 안 된 판")]
        self.assertIn("[통계]를 다시 누르면 분석합니다", card)
        self.assertNotIn("숫자 알려 주기", card)

    def test_pick_batch_and_run_in_one_page(self):
        o = self.out
        self.assertEqual((o["fromBar"]["menu"], o["fromBar"]["hash"], o["fromBar"]["card"]), ("기록", f"#/batch/{BID}", [BID]))
        self.assertEqual(o["fromBar"]["run"], [self.batch["runs"][0]["id"]])        # 처음에는 첫 판
        self.assertEqual(len(o["cards"]), 6)
        self.assertEqual(len(o["figs"]), 4)
        self.assertEqual([t.rstrip("▲▼") for t in o["runHeads"]], ["판", "맵", "시간", "가치 (div)"])
        self.assertEqual(o["runRows"], [5, "나머지 5판 더 보기 ▾"])
        self.assertEqual((o["pickCard"]["card"], o["pickCard"]["title"], o["pickCard"]["sameList"]), ([1], "묶음 1", True))
        self.assertEqual(o["selecting"], "#/batch/1")
        run = o["pickRun"]
        self.assertEqual((run["hash"], run["run"], run["card"], run["sameList"]), (f"#/run/{run['row']}", [run["row"]], [1], True))
        self.assertTrue(run["box"].startswith("판 3 ·"))
        self.assertGreater(run["chips"], 0)
        self.assertEqual(o["moreRuns"], [10, True])
        self.assertEqual((o["farRun"]["run"], o["farRun"]["card"]), ([o["farRun"]["want"]], [BID]))

    def test_keys(self):
        self.assertEqual(self.out["nextRun"], [self.out["pickRun"]["row"] + 1])
        self.assertEqual(self.out["nextBatch"], "#/batch/3")
        self.assertEqual(self.out["slash"], "batch-search")

    def test_folds(self):
        o = self.out
        for part in ("캡처", "알아보지 못한 칸", "아이템", "지역 레벨", "시드"):
            self.assertIn(part, o["runMore"])
        for part in ("판당 시간", "판당 가치", "시세가 없는 칸", "캡처가 없어 뺀 판"):
            self.assertIn(part, o["numbers"])
        self.assertEqual(o["itemRows"], len(self.batch["items"]))
        self.assertEqual(sorted(o["foldsKept"]), ["items", "numbers", "run"])

    def test_excluded_waystones_and_tablets(self):
        o = self.out["excluded"]
        self.assertEqual(o["line"], "뺀 것 3: 경로석 1 · 주얼 1 · 장비 1")
        self.assertEqual(o["marks"], 3)      # 장비는 여러 칸이어도 상자 하나
        self.assertIn("점선은 뺀 경로석·주얼·장비", o["note"])
        self.assertEqual(o["none"], [None, 0, False])       # 뺀 칸이 없는 판에는 아무것도 보이지 않는다

    def test_filters(self):
        o = self.out
        self.assertEqual(o["search"], [4])
        self.assertEqual(o["openOnly"], [OPEN_BID])
        self.assertEqual(o["high"], [b["id"] for b in sorted(self.list, key=lambda b: -b["divine_per_hour"])])

    def test_old_addresses(self):
        r = self.out["routes"]
        self.assertEqual({r[h][0] for h in ("#/", "#/league/Standard")}, {"요약"})
        self.assertEqual({r[h][0] for h in ("#/options", "#/options/Standard")}, {"옵션 비교"})
        self.assertEqual({r[h][0].rstrip("1") for h in ("#/unknown", "#/unknown/Standard", "#/glyphs", "#/todo")}, {"정리할 것"})
        self.assertEqual(r["#/unknown"][1], "알아보지 못한 칸")
        self.assertEqual(r["#/glyphs"][1], "숫자 알려 주기")
        self.assertEqual(r["#/records"], ["기록", f"묶음 {OPEN_BID}", OPEN_BID])          # 가장 최근 묶음
        self.assertEqual(r["#/records/Standard"], r["#/records"])
        self.assertEqual(r[f"#/batch/{OPEN_BID}"][2], OPEN_BID)
        for bad in ("#/batch/abc", "#/run/99999", "#/%E0%A4%A", "#/nowhere"):
            self.assertEqual(r[bad][:2], [None, "찾는 기록이 없습니다."], bad)

    def test_options_columns_and_trust(self):
        o = self.out
        self.assertEqual(o["optionHeads"], ["옵션", "판당 시간", "시간당 가치", "믿을 만함", "판 수"])
        self.assertEqual(o["comboHeads"], ["서판 조합", "판당 시간", "시간당 가치", "판 수"])
        self.assertEqual(o["optionMore"][5:], ["판당 가치", "시간당 95% 구간", "수치 범위", "묶음"])
        self.assertTrue(o["optionDetail"])
        text = json.dumps(self.options, ensure_ascii=False)
        self.assertIn('"few"', text)
        by_id = {}

        def walk(v):
            if isinstance(v, dict):
                if "few" in v and "with" in v:
                    by_id.setdefault(str(v["id"]), v)
                for x in v.values():
                    walk(x)
            elif isinstance(v, list):
                for x in v:
                    walk(x)
        walk(self.options)
        self.assertTrue(o["dots"])
        for oid, dots, title in o["dots"]:
            x = by_id[oid]
            self.assertEqual(dots, 1 if x["few"] else 3 if x["clear"] else 2, oid)
            self.assertTrue(title)

    def test_edit_controls_are_all_there(self):
        o = self.out
        self.assertTrue(o["httpFirst"]["edit"])
        for name in ("묶음 추가", "판 추가", "서판 붙이기", "묶음 삭제", "떼기", "맵 시간 고치기", "다른 묶음으로", "판 삭제",
                     "보상 추가", "아이템 정하기", "개수", "삭제"):
            self.assertIn(name, o["editButtons"])
        self.assertEqual(sorted(o["cardDel"]), [1, 2, 3, 4, 5])      # 기록 중인 묶음에는 없다
        self.assertEqual(o["delOnly"], [f"#/batch/{BID}", "묶음 1 삭제 (1/2)"])

    def test_after_writes(self):
        o = self.out
        self.assertEqual(o["readOnce"], 1)
        d = o["runDeleted"]
        self.assertEqual((d["hash"], d["card"], d["gone"]), (f"#/batch/{BID}", [BID], True))
        self.assertGreater(d["reread"], 1)
        self.assertEqual(sorted(d["folds"]), ["edit", "run"])
        self.assertTrue(o["runUndone"])
        self.assertEqual((o["batchDeleted"]["hash"], o["batchDeleted"]["card"]), ("#/records", [OPEN_BID]))
        self.assertNotIn(BID, o["batchDeleted"]["cards"])
        u = o["unknownEdit"]
        self.assertEqual(u["op"], "rewards.count")
        self.assertAlmostEqual(u["after"] - u["before"], 5, places=1)
        self.assertIn("가짜 편집", o["todoEdits"])
        self.assertRegex(o["todoEdits"], r"묶음 1 단계 초반 → 후반\s*쓰지 않음")     # 뺀 기능의 옛 편집: 단추 없음
        self.assertEqual(o["todoUndo"], "undo")


if __name__ == "__main__":
    unittest.main()
