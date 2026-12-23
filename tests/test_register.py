"""서판·경로석 텍스트 해석과 등록 키.

견본(tests/fixtures/item-samples-made.txt)은 지어낸 경로석 3개와 서판 3개다. 줄의 모양(머리줄, 범위, 두 줄 옵션, 등급 없는 머리줄,
잔여 사용 횟수의 두 모양)은 게임이 복사한 텍스트와 같고, 이름·옵션 문구·수치는 게임의 것이 아니다.
"""
import json
import os
import re
import sqlite3
import tempfile
import unittest

from tracker import itemtext, report
from tracker.actions import ASK, FAIL, TABLET, WAYSTONE, Actions
from tracker.confirm import Confirm
from tracker.grid import Grid
from tracker.store import Store

from test_rewards import Game, Prices, area, cell, table

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
    LABELS = json.load(f)["item_text"]
with open(os.path.join(ROOT, "tests", "fixtures", "item-samples-made.txt"), encoding="utf-8") as f:
    SAMPLES = [b for b in f.read().split("\n\n") if b.strip()]
MAGIC_WAY, RARE_WAY, CORRUPT_WAY, MAGIC_TAB, RITUAL_TAB, MIRROR_TAB = SAMPLES


def parse(text):
    return itemtext.parse(text, LABELS)


def templates(item):
    return [m["template"] for m in item["mods"]]


class ParseWaystones(unittest.TestCase):
    def test_magic(self):
        w = parse(MAGIC_WAY)
        self.assertEqual((w["kind"], w["rarity"], w["name"], w["base"], w["tier"], w["item_level"], w["corrupted"]),
                         ("waystone", "magic", "시험용의 경로석 (15등급) - 가짜", "경로석 (15등급)", 15, 81, False))
        self.assertEqual(w["summary"], [["부활", 4, "4"], ["희귀도", 11, "+11%"], ["무리", 6, "+6%"],
                                        ["경로석", 20, "+20%"]])      # 몬스터 희귀도 줄이 없다
        self.assertEqual([(m["kind"], m["affix"], m["tier"]) for m in w["mods"]],
                         [("prefix", "시험용의", 1), ("suffix", "- 가짜", 1)])
        self.assertEqual(w["mods"][0]["template"], "가짜 옵션 하나 #% 증가")
        self.assertEqual((w["mods"][0]["values"], w["mods"][0]["ranges"]), ([36], [[30, 40]]))
        self.assertEqual(w["implicits"], [])

    def test_rare_with_reversed_range_and_numberless_mod(self):
        w = parse(RARE_WAY)
        self.assertEqual((w["name"], w["base"], w["tier"]), ("지어낸 이름 하나", "경로석 (15등급)", 15))
        self.assertEqual(len(w["summary"]), 5)
        plain, backward = w["mods"][1], w["mods"][2]
        self.assertEqual((plain["template"], plain["values"]), ("숫자가 없는 가짜 옵션", []))
        self.assertEqual((backward["template"], backward["values"], backward["ranges"]),
                         ("가짜 옵션 넷 #% 감소", [33], [[35, 30]]))
        self.assertEqual(backward["text"], "가짜 옵션 넷 33% 감소")

    def test_corrupted_with_two_line_mod_and_no_tier(self):
        w = parse(CORRUPT_WAY)
        self.assertTrue(w["corrupted"])
        self.assertEqual((w["tier"], w["item_level"]), (16, 80))
        first = w["mods"][0]
        self.assertEqual((first["affix"], first["tier"]), ("두 줄의", None))
        self.assertEqual(first["template"], "두 줄 가짜 옵션의 첫 줄 #% 증가\n두 줄 가짜 옵션의 둘째 줄 +#%")
        self.assertEqual(first["values"], [210, 22])
        self.assertEqual(len(w["mods"]), 6)
        self.assertEqual((w["mods"][-1]["affix"], w["mods"][-1]["template"]), ("줄표없음", "마지막 가짜 옵션 존재"))
        self.assertNotIn("타락", " ".join(templates(w)))
        self.assertNotIn("지어낸 경로석 안내문", " ".join(templates(w)))    # 안내문은 옵션이 아니다

    def test_label(self):
        self.assertEqual(itemtext.waystone_label(parse(RARE_WAY)),
                         "15등급 희귀 · 부활 2 희귀도 +13% 무리 +12% 몬스터 희귀도 +18% 경로석 +50%")


class ParseTablets(unittest.TestCase):
    def test_magic_with_uses_on_the_same_line(self):
        t = parse(MAGIC_TAB)
        self.assertEqual((t["kind"], t["rarity"], t["base"], t["item_level"]), ("tablet", "magic", "풍선 서판", 82))
        self.assertEqual((t["tablet_type"], t["tablet_key"], t["uses"]), ("지도에 가짜 풍선 추가", "지도에 가짜 풍선 추가", 10))
        self.assertEqual(templates(t), ["가짜 서판 옵션 하나 #% 증가"])
        self.assertEqual(itemtext.tablet_label(t), "풍선 서판")

    def test_rare_with_uses_on_its_own_line(self):
        t = parse(RITUAL_TAB)
        self.assertEqual((t["name"], t["base"], t["tablet_type"], t["uses"]), ("지어낸 서판 이름 하나", "종이배 서판", "지도에 가짜 종이배 추가", 10))
        self.assertEqual(len(t["mods"]), 4)
        self.assertEqual(t["mods"][3]["template"], "종이배가 다시 뜨는 가짜 시간 #% 가속")

    def test_type_with_a_number(self):
        t = parse(MIRROR_TAB)
        self.assertEqual((t["tablet_type"], t["tablet_key"], t["uses"]),
                         ("지도에 가짜 바람개비 1개 추가", "지도에 가짜 바람개비 #개 추가", 9))

    def test_same_key_ignores_remaining_uses(self):
        used = RITUAL_TAB.replace("잔여 사용 횟수 10회", "잔여 사용 횟수 9회")
        self.assertEqual(itemtext.same_key(RITUAL_TAB, LABELS), itemtext.same_key(used, LABELS))
        self.assertNotEqual(itemtext.same_key(RITUAL_TAB, LABELS), itemtext.same_key(MIRROR_TAB, LABELS))


class ParseOther(unittest.TestCase):
    def test_not_item_text(self):
        for text in ("", "안녕하세요\n비밀번호 1234", "아이템 종류 없음", None):
            self.assertIsNone(parse(text))

    def test_other_item_class(self):
        item = parse("아이템 종류: 화폐\n아이템 희귀도: 화폐\n카오스 오브\n--------\n중첩 개수: 3 / 20")
        self.assertIsNone(item["kind"])

    def test_windows_line_endings(self):
        self.assertEqual(parse(RARE_WAY.replace("\n", "\r\n")), parse(RARE_WAY))

    def test_without_headers_or_ranges_does_not_break(self):
        # 방어: 게임 설정이나 클라이언트에 따라 머리줄·범위가 없을 수 있어 깨지지 않게만 둔다(실제로 본 형식은 아니다)
        def strip(text):
            lines = [line for line in text.split("\n") if not line.startswith("{")]
            return re.sub(r"\((-?\d+)-(-?\d+)\)", "", "\n".join(lines))
        w = parse(strip(CORRUPT_WAY))
        self.assertEqual((w["kind"], w["tier"], w["corrupted"], len(w["summary"])), ("waystone", 16, True, 5))
        self.assertEqual(len(w["mods"]), 7)         # 두 줄 옵션이 두 옵션이 된다
        self.assertEqual(w["mods"][0]["template"], "두 줄 가짜 옵션의 첫 줄 #% 증가")
        self.assertIsNone(w["mods"][0]["kind"])
        t = parse(strip(RITUAL_TAB))
        self.assertEqual((t["tablet_type"], t["uses"], len(t["mods"])), ("지도에 가짜 종이배 추가", 10, 4))
        m = parse(strip(MAGIC_TAB))
        self.assertEqual((m["tablet_type"], m["base"]), ("지도에 가짜 풍선 추가", "예시의 풍선 서판"))

    def test_unknown_lines_are_kept(self):
        text = RARE_WAY.replace("숫자가 없는 가짜 옵션", "처음 보는 옵션 12(10-15)% 증가\n둘째 줄")
        text = text.replace("부활 횟수: 2 (augmented)", "부활 횟수: 2 (augmented)\n새 속성: +5% (augmented)")
        w = parse(text)
        self.assertEqual(w["mods"][1]["template"], "처음 보는 옵션 #% 증가\n둘째 줄")
        self.assertEqual(w["properties"]["새 속성"], "+5%")


class Clip:
    """가짜 클립보드. 읽은 횟수를 센다."""

    def __init__(self):
        self.text = ""
        self.reads = 0
        self.error = None

    def read(self):
        self.reads += 1
        if self.error:
            raise self.error
        return self.text


class Base(unittest.TestCase):
    league = "Standard"
    now = "2026-12-09 09:00:00"     # 등록 시각(시험의 판들은 이보다 뒤에 시작한다)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(":memory:", self.league)
        self.game = Game(self.store)
        self.clip = Clip()
        self.sounds, self.logs = [], []
        self.t = 0.0                    # 확인 대기에 쓰는 가짜 단조 시계(초)
        self.actions = Actions(lambda: self.store, Grid(0, 0, 53, 2, 2), lambda g: ([bytes(4 * 106)] * 106, g),
                               os.path.join(tmp.name, "cap"), 60.0, self.sounds.append, self.logs.append,
                               lambda: self.now, self.clip.read, LABELS, 4, Confirm(10, lambda: self.t), "F4",
                               "Ctrl+F3")
        self.actions.toggle_recording()         # 기록 켬(묶음 1, 09:00)
        self.sounds.clear()
        self.logs.clear()

    def toggle(self, now):
        self.now = now
        return self.actions.toggle_recording()

    def register(self, text):
        self.clip.text = text
        return self.actions.register()

    def runs(self):
        return self.store.db.execute("SELECT area, waystone FROM runs ORDER BY id").fetchall()

    def tablets(self):
        return self.store.db.execute("SELECT batch_id, league FROM tablets ORDER BY id").fetchall()


class RegisterKey(Base):
    def test_one_clipboard_read_per_press(self):
        for text in (RARE_WAY, "아무 글", RITUAL_TAB, ""):
            self.register(text)
        self.assertEqual(self.clip.reads, 4)

    def test_not_an_item_is_not_saved_or_printed(self):
        secret = "내 비밀번호는 hunter2"
        self.assertEqual(self.register(secret), FAIL)
        self.assertEqual(self.register("아이템 종류: 화폐\n아이템 희귀도: 화폐\n카오스 오브"), FAIL)
        self.assertEqual(self.sounds, [FAIL, FAIL])
        self.assertNotIn("hunter2", "\n".join(self.logs))
        self.assertEqual((self.tablets(), self.store.pending_waystone()), ([], None))

    def test_clipboard_error_is_not_retried(self):
        self.clip.error = OSError("busy")
        self.assertEqual(self.register(RARE_WAY), FAIL)
        self.assertEqual(self.clip.reads, 1)

    def test_sounds_differ(self):
        self.assertEqual(self.register(RARE_WAY), WAYSTONE)
        self.assertEqual(self.register(RITUAL_TAB), TABLET)
        self.assertEqual(self.sounds, [WAYSTONE, TABLET])


class Waystones(Base):
    def test_waits_for_the_next_run(self):
        self.register(RARE_WAY)
        self.assertIn("다음에 시작하는 판", self.logs[-1])
        self.game.play(area("20:00:00", "MapA", 1))
        self.assertEqual(self.runs()[0][1], itemtext.normalize(RARE_WAY))
        self.assertIsNone(self.store.pending_waystone())
        self.game.play(area("20:05:00", "HideoutTwisted", 1), area("20:06:00", "MapB", 2))
        self.assertIsNone(self.runs()[1][1])        # 등록하지 않은 판은 경로석 없음

    def test_registering_again_replaces_the_waiting_one(self):
        self.register(RARE_WAY)
        self.register(MAGIC_WAY)
        self.assertIn("바꿈", self.logs[-1])
        self.game.play(area("20:00:00", "MapA", 1))
        self.assertEqual(self.runs()[0][1], itemtext.normalize(MAGIC_WAY))

    def test_registered_in_map_goes_to_the_next_run(self):
        # 사용자 결정(2026-12-09): 경로석은 맵에 들어가면 소모되므로 맵 안의 판에는 붙이지 않는다
        self.game.play(area("20:00:00", "MapA", 1))
        self.register(RARE_WAY)
        self.assertIsNone(self.runs()[0][1])
        self.game.play(area("20:05:00", "HideoutTwisted", 1), area("20:06:00", "MapB", 2))
        self.assertEqual([r[1] for r in self.runs()], [None, itemtext.normalize(RARE_WAY)])

    def test_after_the_run_ended_it_waits_for_the_next(self):
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.register(RARE_WAY)
        self.assertIsNone(self.runs()[0][1])
        self.assertIsNotNone(self.store.pending_waystone())

    def test_replay_does_not_take_the_waiting_waystone(self):
        lines = [area("20:00:00", "MapA", 1), area("20:05:00", "HideoutTwisted", 1)]
        self.game.play(*lines)
        self.register(RARE_WAY)
        Game(self.store).play(*lines)               # --replay
        self.assertIsNotNone(self.store.pending_waystone())

    def test_replay_of_old_log_records_nothing_and_does_not_take_them(self):
        # 기록 구간(묶음 1은 09:00부터) 밖에 시작한 지난 판은 --replay로 읽어도 기록하지 않는다
        self.register(MIRROR_TAB)
        self.register(RARE_WAY)
        old = [area("20:00:00", "MapOldA", 1), area("20:05:00", "HideoutTwisted", 1),
               area("20:06:00", "MapOldB", 2), area("20:11:00", "HideoutTwisted", 1)]
        Game(self.store).play(*[line.replace("2026/12/09", "2026/12/01") for line in old])
        self.assertEqual(self.runs(), [])
        self.assertIsNotNone(self.store.pending_waystone())
        self.game.play(area("21:30:00", "MapNew", 3))       # 등록 뒤의 실제 판이 가져간다
        self.assertEqual(self.runs()[-1][1], itemtext.normalize(RARE_WAY))
        self.assertEqual(self.tablets(), [(1, "Standard")])

    def test_tablets_waiting_from_an_older_version_join_the_next_batch(self):
        # 기록 키 전의 버전에서 묶음 없이 등록해 둔 서판(batch_id NULL)은 다음에 여는 묶음에 붙는다
        self.toggle("2026-12-09 09:30:00")                  # 끔
        self.store.register_tablet(MIRROR_TAB, "k1", {}, "2026-12-09 09:31:00", 4)
        self.assertEqual(self.tablets(), [(None, "Standard")])
        self.assertEqual([len(self.store.waiting_tablets())], [1])
        self.toggle("2026-12-09 10:00:00")
        self.assertEqual(self.logs[-1], "기록 시작 · 묶음 2 (서판 1장)")
        self.assertEqual(self.tablets(), [(2, "Standard")])
        self.assertEqual(self.store.waiting_tablets(), [])

    def test_parsed_info_is_stored(self):
        self.register(RARE_WAY)
        self.game.play(area("20:00:00", "MapA", 1))
        info = json.loads(self.store.db.execute("SELECT waystone_info FROM runs").fetchone()[0])
        self.assertEqual(info["tier"], 15)


class Tablets(Base):
    def test_attaches_to_the_open_batch(self):
        self.register(RITUAL_TAB)
        self.assertEqual(self.tablets(), [(1, "Standard")])
        self.assertEqual(self.logs[-1], "[등록] 서판 종이배 서판 (1/4) → 묶음 #1")

    def test_attaches_before_the_first_run(self):
        # 사용 순서: 기록 키 -> 서판마다 Ctrl+C, F4 -> 맵
        self.register(RITUAL_TAB)
        self.register(MIRROR_TAB)
        self.assertEqual(self.tablets(), [(1, "Standard")] * 2)
        self.game.play(area("20:00:00", "MapA", 1))
        self.assertEqual(self.tablets(), [(1, "Standard")] * 2)

    def test_next_batch_gets_its_own_tablets(self):
        self.register(RITUAL_TAB)
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.actions.capture()
        self.toggle("2026-12-09 20:06:00")
        self.toggle("2026-12-09 20:50:00")
        self.register(MIRROR_TAB)
        self.game.play(area("21:00:00", "MapB", 2))
        self.assertEqual(self.tablets(), [(1, "Standard"), (2, "Standard")])

    # 같은 서판(사용자 결정 2026-12-09): 바로 거절하지 않고 묻는다. 10초 안에 다시 눌러 같은 서판이면 더한다

    def test_same_tablet_asks_then_adds_on_a_second_press(self):
        self.register(RITUAL_TAB)
        self.assertEqual(self.register(RITUAL_TAB.replace("10회", "9회")), ASK)     # 잔여 횟수만 달라도 같은 서판
        self.assertIn("10초 안에 F4을(를) 한 번 더 누르세요", self.logs[-1])
        self.assertEqual(len(self.tablets()), 1)
        self.t = 9.5
        self.assertEqual(self.register(RITUAL_TAB), TABLET)
        self.assertIn("(2/4)", self.logs[-1])
        self.assertIn("한 장 더", self.logs[-1])
        self.assertEqual(len(self.tablets()), 2)
        self.assertEqual(self.sounds, [TABLET, ASK, TABLET])
        self.assertEqual(self.clip.reads, 3)                    # 누를 때마다 한 번
        self.assertEqual(self.register(RITUAL_TAB), ASK)        # 세 번째 장도 다시 묻는다

    def test_too_late_asks_again(self):
        self.register(RITUAL_TAB)
        self.register(RITUAL_TAB)
        self.t = 10.5
        self.assertEqual(self.register(RITUAL_TAB), ASK)
        self.assertEqual(len(self.tablets()), 1)
        self.t = 12.0
        self.assertEqual(self.register(RITUAL_TAB), TABLET)     # 새로 물은 때부터 10초 안
        self.assertEqual(len(self.tablets()), 2)

    def test_something_else_cancels_the_question(self):
        for other, result in ((MIRROR_TAB, TABLET), (RARE_WAY, WAYSTONE), ("아무 글", FAIL)):
            self.store.clear_tablets()
            self.register(RITUAL_TAB)
            self.assertEqual(self.register(RITUAL_TAB), ASK)
            self.assertEqual(self.register(other), result)      # 다른 것은 평소대로 처리하고 묻던 것은 버린다
            self.assertEqual(self.register(RITUAL_TAB), ASK)
            self.assertEqual(self.store.db.execute(
                "SELECT COUNT(*) FROM tablets WHERE same_key=?",
                (itemtext.same_key(RITUAL_TAB, LABELS),)).fetchone()[0], 1)

    def test_clipboard_error_cancels_the_question(self):
        self.register(RITUAL_TAB)
        self.register(RITUAL_TAB)
        self.clip.error = OSError("busy")
        self.register(RITUAL_TAB)
        self.clip.error = None
        self.assertEqual(self.register(RITUAL_TAB), ASK)

    def test_no_timer_runs(self):
        # 시간 초과는 다음 누름 때 시각을 비교해서만 판단한다. 기다리는 동안 아무것도 실행되지 않는다
        import threading
        before = threading.active_count()
        self.register(RITUAL_TAB)
        self.register(RITUAL_TAB)
        self.assertEqual(threading.active_count(), before)
        self.assertTrue(self.actions.confirm.waiting)

    def test_four_slots_and_full_is_refused_without_asking(self):
        for t in (RITUAL_TAB, MIRROR_TAB, MAGIC_TAB):
            self.assertEqual(self.register(t), TABLET)
        self.register(RITUAL_TAB)
        self.assertNotIn("등록 완료", "".join(self.logs))
        self.assertEqual(self.register(RITUAL_TAB), TABLET)     # 같은 서판 두 장째로 4장
        self.assertIn("서판 4장 등록 완료", self.logs[-1])
        self.assertEqual(self.register(RITUAL_TAB.replace("지어낸 서판 이름 하나", "다른 서판")), FAIL)
        self.assertTrue(self.logs[-1].startswith("[안내]"), self.logs[-1])
        self.assertIn("최대 4장", self.logs[-1])
        self.assertIn("[묶음 고치기]", self.logs[-1])
        self.assertNotIn("python", self.logs[-1])               # 받는 사람은 명령을 치지 않는다
        self.assertEqual(self.register(RITUAL_TAB), FAIL)       # 다 찼으면 묻지 않고 거절
        self.assertEqual(len(self.tablets()), 4)

    def test_clear(self):
        self.register(RITUAL_TAB)
        self.register(MIRROR_TAB)
        self.assertEqual(self.store.clear_tablets(), 2)
        self.assertEqual(self.register(RITUAL_TAB), TABLET)

    def test_clear_leaves_closed_batches(self):
        self.register(RITUAL_TAB)
        self.game.run("20:00:00", "20:05:00", "MapA", 1)
        self.actions.capture()
        self.toggle("2026-12-09 20:06:00")
        self.toggle("2026-12-09 20:07:00")
        self.register(MIRROR_TAB)
        self.assertEqual(self.store.clear_tablets(), 1)        # 열린 묶음 2의 서판만
        self.assertEqual(self.tablets(), [(1, "Standard")])

    def test_leagues_are_separate(self):
        self.register(RITUAL_TAB)                   # Standard 묶음 1
        self.store.league = "Rise"
        self.assertEqual(self.register(MIRROR_TAB), FAIL)      # Rise에서는 기록을 켜지 않았다
        self.toggle("2026-12-09 09:10:00")
        self.game.play(area("20:00:00", "MapA", 1))
        self.assertEqual(self.tablets(), [(1, "Standard")])
        self.assertEqual(self.store.current_tablets(), (2, []))


class Stats(Base):
    def batch(self, start, tablets, name, minutes, chaos):
        if self.store.open_batch() is None:
            self.toggle(f"2026-12-09 {start}")                 # 기록 시작
        for t in tablets:
            self.register(t)
        end = f"{int(start[:2]) + minutes // 60:02d}:{minutes % 60:02d}:00"
        self.register(RARE_WAY)
        self.game.run(start, end, name, ord(name[-1]))
        self.actions.capture()
        self.toggle(f"2026-12-09 {end}")                       # 기록 끝
        for cid, _, _ in self.store.captures():
            self.store.save_rewards(cid, [cell(0, 0, "chaos", chaos)], "t")

    def test_report_shows_tablets_waystones_and_combos(self):
        self.batch("10:00:00", [RITUAL_TAB, MIRROR_TAB], "MapA", 30, 10)
        self.batch("11:00:00", [MIRROR_TAB, RITUAL_TAB], "MapB", 30, 20)     # 순서만 다른 같은 조합
        self.batch("12:00:00", [MAGIC_TAB], "MapC", 30, 5)
        prices = Prices({"Currency": table({"chaos": 0.1})})
        basis = prices.basis(self.store)
        leagues = report.collect(self.store.db, basis)
        batches = leagues["Standard"]
        self.assertEqual([len(b.tablets) for b in batches], [2, 2, 1])
        self.assertEqual(batches[0].runs[0].waystone["tier"], 15)
        groups = report.combos(batches)
        self.assertEqual([(c.label, len(c.batches), c.runs) for c in groups],
                         [("바람개비 서판 + 종이배 서판", 2, 2), ("풍선 서판", 1, 1)])
        self.assertAlmostEqual(groups[0].per_hour(groups[0].divine), 3.0)     # (1+2) div / 1시간
        out = report.text(leagues, basis)
        self.assertIn("서판: 종이배 서판 [가짜 서판 옵션 둘 12% 증가;", out)
        self.assertIn("경로석: MapA 15등급 희귀", out)
        self.assertIn("서판 조합별 비교", out)

    def test_batches_without_tablets_are_their_own_combo(self):
        # 사용자 결정(2026-12-09): 서판 0~4장. 서판을 넣지 않은 묶음도 기록하고 '서판 없음' 조합으로 비교한다
        self.batch("10:00:00", [], "MapA", 30, 10)
        self.batch("11:00:00", [RITUAL_TAB], "MapB", 30, 20)
        self.batch("12:00:00", [], "MapC", 30, 30)
        basis = Prices({"Currency": table({"chaos": 0.1})}).basis(self.store)
        leagues = report.collect(self.store.db, basis)
        self.assertEqual([(len(b.tablets), len(b.counted)) for b in leagues["Standard"]], [(0, 1), (1, 1), (0, 1)])
        groups = report.combos(leagues["Standard"])
        self.assertEqual([(c.label, len(c.batches), c.runs) for c in groups],
                         [("(서판 없음)", 2, 2), ("종이배 서판", 1, 1)])
        self.assertAlmostEqual(groups[0].per_hour(groups[0].divine), 4.0)     # (1+3) div / 1시간
        self.assertIn("(서판 없음) · 묶음 2 · 판 2", report.text(leagues, basis))

    def test_unanalyzed_runs_are_left_out_until_analyzed(self):
        # 사용자 결정(2026-12-09): 분석 전 캡처가 있는 판은 시간과 가치 모두 합계·시간당·조합에서 뺀다
        self.register(RITUAL_TAB)
        self.game.run("10:00:00", "10:30:00", "MapA", 1)
        self.actions.capture()
        self.game.run("11:00:00", "12:00:00", "MapB", 2)
        self.actions.capture()
        self.toggle("2026-12-09 12:01:00")
        first, second = [cid for cid, _, _ in self.store.captures()]
        self.store.save_rewards(first, [cell(0, 0, "chaos", 10)], "t")     # 두 번째는 분석 실패로 남았다고 친다
        basis = Prices({"Currency": table({"chaos": 0.1})}).basis(self.store)
        leagues = report.collect(self.store.db, basis)
        b = leagues["Standard"][0]
        self.assertEqual((len(b.runs), len(b.counted), b.unanalyzed, b.seconds), (2, 1, 1, 1800))
        self.assertAlmostEqual(b.per_hour(b.divine), 2.0)                  # 1 div / 30분
        combo = report.combos(leagues["Standard"])[0]
        self.assertEqual((combo.runs, combo.unanalyzed, combo.seconds), (1, 1, 1800))
        out = report.text(leagues, basis)
        self.assertIn("분석 전 판 1개 제외", out)
        self.store.save_rewards(second, [cell(0, 0, "chaos", 20)], "t")    # 분석되면 들어간다
        b = report.collect(self.store.db, basis)["Standard"][0]
        self.assertEqual((len(b.counted), b.unanalyzed, b.seconds), (2, 0, 5400))
        self.assertAlmostEqual(b.divine, 3.0)
        self.assertNotIn("분석 전 판", report.text(report.collect(self.store.db, basis), basis))

    def test_reparse_updates_derived_values(self):
        self.register(RITUAL_TAB)
        self.store.db.execute("UPDATE tablets SET info='{}'")
        self.assertEqual(self.store.reparse_items(parse), 1)
        self.assertEqual(self.store.reparse_items(parse), 0)
        self.assertEqual(self.store.current_tablets()[1][0]["uses"], 10)


class Migration(unittest.TestCase):
    def test_old_database_gets_the_new_table_and_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "runs.sqlite")
            old = sqlite3.connect(path)
            old.executescript("""
                CREATE TABLE batches (id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL, tablets TEXT);
                CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id INTEGER NOT NULL,
                    area TEXT NOT NULL, seed INTEGER NOT NULL, level INTEGER NOT NULL, started_at TEXT NOT NULL,
                    ended_at TEXT, seconds REAL NOT NULL DEFAULT 0, deaths INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL, waystone TEXT);
            """)
            old.close()
            s = Store(path, "Standard")
            self.assertIn("waystone_info", {r[1] for r in s.db.execute("PRAGMA table_info(runs)")})
            self.assertEqual(s.current_tablets(), (None, []))
            s.db.close()
