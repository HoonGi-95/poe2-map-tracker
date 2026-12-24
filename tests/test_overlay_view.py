"""오버레이에 보일 내용(overlay_view), 단축키 바꾸기 검사(keyspec), 게임 창에 따른 단축키 등록(hotkeys). 창 없이 시험한다."""
import unittest

from tracker import hotkeys, keyspec
from tracker import overlay_view as view

KEYS = {"toggle": "Ctrl+F3", "capture": "F3", "register": "F4"}


def status(**kw):
    base = {"recording": True, "batch_id": 3, "tablets": 2, "slots": 4, "runs": 0, "in_map": False, "at_home": True,
            "tablet_names": ["환영 서판", "균열 서판"], "recorded": 0, "last_run": None, "skipped": [],
            "waystone": None, "keys": dict(KEYS)}
    base.update(kw)
    return base


def run(state="completed", captures=0, occupied=None, area="MapA", started="2026-12-09 20:00:00"):
    return {"id": 1, "area": area, "started_at": started, "ended_at": None, "status": state,
            "captures": captures, "occupied": occupied}


class CaptureDue(unittest.TestCase):
    """알림 띠와 반짝임의 조건, 띠의 글과 자리."""

    def test_condition(self):
        ended = dict(run(), ended_at="2026-12-09 20:05:00")
        self.assertTrue(view.capture_due(status(last_run=ended)))
        self.assertFalse(view.capture_due(status()))
        self.assertFalse(view.capture_due(status(last_run=ended, recording=False)))
        self.assertFalse(view.capture_due(status(last_run=ended, in_map=True)))
        for state in ("active", "skipped", "abandoned"):
            self.assertFalse(view.capture_due(status(last_run=dict(ended, status=state))))
        # 켜기 전에 끝난 판은 캡처를 붙일 수 없다
        self.assertFalse(view.capture_due(status(last_run=ended, since="2026-12-09 20:06:00")))
        self.assertTrue(view.capture_due(status(last_run=ended, since="2026-12-09 20:05:00")))
        same = dict(ended, captures=1, captured_end="2026-12-09 20:05:00")
        self.assertFalse(view.capture_due(status(last_run=same)))
        again = dict(same, ended_at="2026-12-09 20:09:00")      # 캡처 뒤 다시 들어갔다 옴
        self.assertTrue(view.capture_due(status(last_run=again)))
        self.assertEqual(view.now_box(status(last_run=again), 10),
                         (view.NOW, "더 얻은 것이 있으면 캡처하세요", "먼저 캡처한 것은 보관함에 넣은 뒤 · F3"))

    def test_next_step_in_each_stage(self):
        step = lambda **kw: view.next_step(status(**kw), 10)
        self.assertEqual(step(), ("서판에 마우스를 올리고 [F4]", "서판 2/4 · 다 넣었으면 경로석에 [F4]"))
        self.assertIn("경로석에 마우스를 올리고 [F4]", step(tablets=4)[0])
        self.assertIn("경로석에 마우스를 올리고 [F4]", step(recorded=1, last_run=run(captures=1))[0])
        way = {"tier": 15, "rarity_text": "희귀"}
        self.assertEqual(step(tablets=4, waystone=way), ("경로석 등록됨 · 맵에 들어가세요", None))
        self.assertIn("서판 2/4", step(waystone=way)[1])
        self.assertIn("[Ctrl+F3]", step(runs=10, recorded=10, last_run=run(captures=1), waystone=way)[0])
        for quiet in (dict(recording=False), dict(in_map=True), dict(recorded=1, last_run=run()), dict(recorded=1, last_run=dict(run(), died=1))):
            self.assertIsNone(step(**quiet))
        self.assertIn("[Alt+F2]", step(keys=dict(KEYS, register="Alt+F2"))[0])

    def test_text_follows_the_key(self):
        s = status(keys=dict(KEYS, capture="Ctrl+F6"), last_run=run())
        self.assertEqual(view.banner_lines(s, False), ("보상 캡처 · 인벤토리를 열고 [Ctrl+F6]", None))
        self.assertEqual(view.banner_lines(s, True)[1], "또는 반짝이는 아이콘 오른쪽 클릭")
        died = dict(s, last_run=dict(run(), died=1))
        self.assertEqual(view.banner_lines(died, True), ("사망한 판 · 주운 것이 있으면 캡처 [Ctrl+F6]", "또는 반짝이는 아이콘 오른쪽 클릭"))
        self.assertIn("추가로", view.banner_lines(dict(s, last_run=dict(run(captures=1), died=1)), False)[0])
        again = dict(s, last_run=run(captures=1))       # 캡처한 판에 다시 들어갔다 나옴
        self.assertEqual(view.banner_lines(again, False),
                         ("추가로 가져온 것이 있으면 캡처 · [Ctrl+F6]", "먼저 캡처한 것은 보관함에 넣은 뒤"))
        self.assertEqual(view.banner_lines(again, True)[1],
                         "먼저 캡처한 것은 보관함에 넣은 뒤\n또는 반짝이는 아이콘 오른쪽 클릭")
        self.assertEqual(view.banner_lines(s, False, empty=True), ("아이템이 안 보임 · 다시 캡처 [Ctrl+F6]", "인벤토리를 연 채로"))

    def test_empty_capture(self):
        last = dict(run(captures=1, occupied=0), ended_at="2026-12-09 20:05:00", captured_end="2026-12-09 20:05:00")
        self.assertTrue(view.capture_empty(status(last_run=last)))
        for s in (status(last_run=dict(last, occupied=3)), status(last_run=last, in_map=True),
                  status(last_run=last, recording=False), status(last_run=None),
                  status(last_run=dict(last, ended_at="2026-12-09 20:09:00"))):     # 다시 들어갔다 옴
            self.assertFalse(view.capture_empty(s))

    def test_top_center_of_the_game_and_clear_of_the_cells(self):
        # 해상도, 창 위치, 21:9. 칸은 게임 화면 높이에 비례해 오른쪽 아래에 있다고 둔다
        for game in ((0, 0, 1920, 1080), (0, 0, 2560, 1440), (-2560, 200, 3440, 1440), (100, 50, 1280, 720),
                     (0, 0, 1024, 768)):
            gx, gy, gw, gh = game
            k = gh / 1080
            cells = (gx + gw - round(649 * k), gy + round(590 * k), round(632 * k), round(263 * k))
            size = (round(400 * k), round(70 * k))
            x, y = view.banner_origin(game, size, [cells])
            self.assertEqual(x, gx + (gw - size[0]) // 2)
            self.assertTrue(gy < y < gy + gh * 0.05)
            self.assertFalse(view.overlaps((x, y) + size, cells))
        self.assertEqual(view.banner_scale((0, 0, 1920, 1080)), (26, 14, 14))
        self.assertGreater(view.banner_scale((0, 0, 3840, 2160))[0], 50)

    def test_moves_aside(self):
        game, size = (0, 0, 1920, 1080), (400, 70)
        for avoid in ((900, 0, 700, 300), (500, 0, 600, 300), (0, 0, 1920, 300)):
            spot = view.banner_origin(game, size, [avoid]) + size
            self.assertFalse(view.overlaps(spot, avoid), avoid)
        self.assertEqual(view.banner_origin(game, size, [(0, 0, 1920, 1080)]), (760, 32))    # 비킬 곳이 없음


class Layout(unittest.TestCase):
    MON = (0, 0, 1920, 1080)

    def test_bottom_left_opens_up_and_right(self):
        # 플라스크 바로 위(왼쪽 아래)
        x, y, right, up = view.panel_origin((437, 900), (44, 44), (320, 300), self.MON)
        self.assertEqual((x, y, right, up), (437, 944 - 300, True, True))
        self.assertEqual(view.popup_origin((x, y, 320, 300), (250, 200), self.MON, right, up), (437 + 320 + 6, 744))

    def test_top_right_opens_down_and_left(self):
        x, y, right, up = view.panel_origin((1852, 160), (44, 44), (320, 300), self.MON)
        self.assertEqual((x, y, right, up), (1896 - 320, 160, False, False))
        self.assertEqual(view.popup_origin((x, y, 320, 300), (250, 200), self.MON, right, up),
                         (1576 - 6 - 250, 160))

    def test_stays_inside_the_monitor(self):
        x, y, right, up = view.panel_origin((0, 1036), (44, 44), (320, 1200), self.MON)
        self.assertEqual((x, y), (0, 0))
        # 안쪽에 자리가 없으면 반대쪽, 그래도 없으면 안으로 민다
        self.assertEqual(view.popup_origin((1500, 0, 320, 300), (250, 100), self.MON, True, False), (1244, 0))
        self.assertEqual(view.popup_origin((0, 0, 1900, 300), (250, 100), self.MON, True, False), (1670, 0))

    def test_second_monitor(self):
        mon = (-1920, 0, 1920, 1080)
        x, y, right, up = view.panel_origin((-1900, 1000), (44, 44), (320, 300), mon)
        self.assertEqual((x, right, up), (-1900, True, True))

    def test_anchor_from_settings(self):
        self.assertEqual(view.overlay_anchor({"x": 10, "y": 20}, (44, 44), (1, 2)), (10, 20, False))
        self.assertEqual(view.overlay_anchor({"x_right": 437, "y": 642}, (44, 44), (1, 2)), (393, 642, True))
        self.assertEqual(view.overlay_anchor({"x": 5, "y": 6, "x_right": 437}, (44, 44), (1, 2)), (5, 6, False))
        self.assertEqual(view.overlay_anchor({"x_right": None, "y": None}, (44, 44), (1, 2)), (1, 2, False))


class NowBox(unittest.TestCase):
    """펼친 창 가운데 상자는 지금 할 일 하나만 보인다(사용자 결정 2026-12-22)."""

    def box(self, empty=False, **kw):
        return view.now_box(status(**kw), 10, empty)

    def test_key_failures(self):
        fails = {"capture": "F3"}
        on = view.key_failure_items(status(), fails)
        self.assertIn("F3을(를) 다른 프로그램이", on[0])
        self.assertEqual(view.icon(status(), False, True), (view.COLORS["good"], view.COLORS["warn"], "!"))
        off = status(recording=False)
        self.assertEqual(view.key_failure_items(off, fails), [])        # 캡처 키는 기록 중에만 등록한다
        for action in ("toggle", "register"):                           # 이 둘은 늘(묶음 시작)
            self.assertEqual(len(view.key_failure_items(off, {action: "F4"})), 1)

    def test_off(self):
        s = status(recording=False, batch_id=None)
        self.assertIsNone(view.now_box(s, 10))
        self.assertEqual(view.icon(s, False), (view.COLORS["crit"], view.ICON_RING, ""))   # 빨강
        self.assertEqual((view.head(s)[0], view.sub_line(s)), ("기록 꺼짐", ""))
        self.assertEqual(view.details(s), [])

    def test_capture_pending_then_done(self):
        self.assertEqual(self.box(recorded=1, last_run=run()), (view.NOW, "보상을 캡처하세요", "인벤토리를 열고 F3"))
        self.assertEqual(view.icon(status(), True), (view.COLORS["good"], view.COLORS["warn"], ""))
        done = dict(recorded=1, runs=1, last_run=run(captures=1, occupied=7))
        self.assertEqual(self.box(**done), (view.OK, "캡처됨 · 7칸", "다음 경로석에 마우스를 올리고 F4 (선택)"))
        way = {"tier": 15, "rarity_text": "희귀"}
        self.assertEqual(self.box(**done, waystone=way)[2], "다음 경로석: 15등급 · 희귀 (등록됨)")
        self.assertIn("다음 경로석: ", view.next_waystone(status(waystone={"rarity_text": "희귀", "tier": 1})))
        empty = dict(done, last_run=run(captures=1, occupied=0))
        self.assertEqual(self.box(True, **empty), (view.NOW, "아이템이 보이지 않습니다", "인벤토리를 열고 다시 캡처하세요 · F3"))
        self.assertEqual(self.box(**empty)[:2], (view.CHECK, "아이템 없이 캡처됨"))      # 기다리는 시간이 지남
        self.assertIn("다시 캡처하면 바뀝니다 · F3", self.box(**empty)[2])
        self.assertEqual(view.BOX[view.CHECK], view.BOX[view.NOW])

    def test_run_that_ended_before_we_started_does_not_ask_for_a_capture(self):
        old = dict(run(), ended_at="2026-12-09 20:05:00")
        kind, title, note = self.box(recorded=1, last_run=old, since="2026-12-09 20:30:00")
        self.assertEqual((kind, title), (view.IDLE, "앞 판은 캡처할 수 없습니다"))
        self.assertIn("프로그램을 켜기 전에", note)

    def test_in_a_map(self):
        active = dict(in_map=True, recorded=4, runs=3, last_run=run("active"), waystone={"tier": 15})
        self.assertEqual(self.box(**active), (view.IDLE, "맵 안 · MapA", "나오면 인벤토리를 열고 F3"))
        self.assertEqual(view.sub_line(status(**active)), "묶음 3 · 4판째 · 서판 2장")
        # 나온 뒤에도 방금 판을 센다. 죽어서 끝난 판도 같다. 캡처하면 그대로 4판이고, 캡처할 수 없는 판은 세지 않는다
        out = dict(active, in_map=False, last_run=dict(run(), ended_at="2026-12-09 20:05:00"))
        self.assertEqual(view.sub_line(status(**out)), "묶음 3 · 4판(캡처 전) · 서판 2장")
        self.assertIn(" · 4판 · ", view.sub_line(status(**dict(out, runs=4, last_run=run(captures=1)))))
        self.assertIn(" · 4판(캡처 전) · ", view.sub_line(status(**dict(out, last_run=dict(out["last_run"], died=1)))))
        self.assertIn(" · 3판 · ", view.sub_line(status(**dict(out, since="2026-12-09 20:06:00"))))
        self.assertEqual(view.sub_line(status(runs=3)), "묶음 3 · 3판 · 서판 2장")
        self.assertEqual(view.sub_line(status(runs=3, batch_name="환영 셋")), "환영 셋 · 묶음 3 · 3판 · 서판 2장")
        self.assertEqual(view.sub_line(status(runs=3, batch_name="가" * 20)), "가" * 20 + " · 3판 · 서판 2장")     # 좁으면 번호를 뺀다
        long = view.sub_line(status(runs=3, batch_name="가" * 40))
        self.assertTrue(len(long) == 36 and long.endswith("가… · 3판 · 서판 2장"), long)
        for last in (None, run(captures=1)):        # 기록을 켜기 전에 들어간 맵
            self.assertIn("기록하지 않는 판", self.box(in_map=True, last_run=last)[1])

    def test_notice_line_leaves_out_developer_lines(self):
        for text in ("[단축키] F3 받음", "[상태 알림 오류] ValueError()",
                     "[등록] 게임에 Ctrl+C를 한 번 보냈습니다(복사까지 20ms)."):
            self.assertIsNone(view.user_notice(text), text)
        self.assertEqual(view.user_notice("기록 끝 · 통계는 오버레이의 [통계](또는 python -m tracker stats)"),
                         "기록 끝 · 통계는 오버레이의 [통계]")
        self.assertEqual(view.user_notice("[캡처] #12 저장했습니다."), "[캡처] 저장했습니다.")
        self.assertEqual(view.user_notice("[안내] 맵 안입니다."), "[안내] 맵 안입니다.")

    def test_guides_are_not_red_and_the_end_is_told(self):
        guide = view.guide_popup("맵 안입니다.", 6)
        self.assertEqual((guide.title, guide.tone), ("안내", "gold"))
        self.assertEqual(view.message_popup("x", 6, "crit").title, "실패")
        end = {"batch": 3, "runs": 5, "skipped": 0, "more": False}
        self.assertEqual(view.ended_popup(end, 6).lines, ["묶음 3 끝 · 판 5개"])
        self.assertEqual(view.ended_popup(dict(end, skipped=1, more=True), 6).lines,
                         ["묶음 3 끝 · 판 5개", "캡처가 없는 판 1개는 통계에서 뺐습니다.", view.MORE_LEFT])
        ask = {"kind": "switch", "batch": 3, "item": {}, "seconds": 10, "key": "F4"}
        self.assertNotIn(view.MORE_LEFT, view.ask_popup(ask).lines)
        self.assertIn(view.MORE_LEFT, view.ask_popup(dict(ask, more=True)).lines)

    def test_panel_opens_away_from_the_cells(self):
        icon, size, monitor, cells = (44, 44), (280, 330), (0, 0, 1920, 1080), (1271, 590, 526, 263)
        opens = lambda anchor, size=size, avoid=cells: view.panel_direction(anchor, icon, size, monitor, avoid)
        self.assertEqual(opens((1852, 160)), (False, False))                # 겹치지 않으면 평소대로
        self.assertEqual(opens((1700, 400), avoid=None), (False, False))
        self.assertEqual(opens((1700, 400)), (False, True))                 # 아래로 펼치면 칸을 덮으므로 위로
        self.assertEqual(opens((1230, 700)), (False, True))                 # 칸의 왼쪽은 왼쪽으로 펼쳐 겹치지 않는다
        self.assertEqual(opens((1852, 160), (280, 1000)), (False, False))   # 어느 쪽도 안 되면 평소대로

    def test_before_the_first_run(self):
        self.assertEqual(self.box()[:2], (view.IDLE, "서판을 등록하세요 · 2/4"))
        self.assertIn("F4", self.box()[2])
        self.assertEqual(self.box(tablets=4)[:2], (view.OK, "서판 4장 등록 완료"))

    def test_other_ends(self):
        self.assertEqual(self.box(recorded=1, last_run=dict(run(), died=1)), (view.NOW, "사망한 판 · 주운 것이 있으면 캡처", "인벤토리를 열고 F3"))
        self.assertEqual(self.box(recorded=1, last_run=dict(run(captures=1), died=1))[0], view.OK)
        self.assertEqual(self.box(recorded=1, last_run=run("skipped"))[1], "다음 맵으로 가세요")

    def test_batch_end_reminder(self):
        s = status(runs=10, recorded=10, last_run=run(captures=1))
        self.assertEqual(view.now_box(s, 10), (view.NOW, "판 10개를 채웠습니다", "묶음을 끝내려면 Ctrl+F3"))
        self.assertEqual(view.now_box(s, 0)[0], view.OK)        # 0이면 알리지 않음
        self.assertEqual(view.now_box(dict(s, last_run=run()), 10)[1], "보상을 캡처하세요")     # 캡처가 먼저

    def test_changed_keys_show_up(self):
        keys = {"toggle": "Ctrl+F7", "capture": "F6", "register": "Alt+F2"}
        self.assertIn("F6", self.box(keys=keys, recorded=1, last_run=run())[2])
        self.assertIn("Alt+F2", self.box(keys=keys)[2])
        p = view.help_popup(keys)
        help_text = " ".join(str(x) for x in (p.lines, p.keys, p.more))
        self.assertIn("Ctrl+F7", help_text)
        self.assertNotIn("F4", help_text)

    def test_details_and_warning_line(self):
        s = status(waystone={"tier": 15, "summary": [("희귀도", 13, "+13%")]}, last_run=run(captures=1))
        self.assertEqual(view.details(s), ["서판: 환영 서판, 균열 서판", "경로석 15등급 · 희귀도 +13%", "마지막 판: MapA · 20:00 시작"])
        self.assertEqual(view.warning_line([], []), "")
        self.assertEqual(view.warning_line(["가"], ["나", "다"]), "가 (외 2)")
        self.assertLessEqual(len(view.warning_line([], ["긴 경고 " * 30])), 36)


class Popups(unittest.TestCase):
    def test_tablet(self):
        item = {"base": "환영 서판", "rarity_text": "희귀", "uses": 9,
                "mods": [{"text": "몬스터 무리 규모 15% 증가"}, {"text": "x" * 80}]}
        p = view.registration_popup({"kind": "tablet", "item": item, "count": 2, "slots": 4,
                                     "undo": {"kind": "tablet", "id": 5}}, 6)
        self.assertEqual(p.title, "환영 서판 · 희귀 · 잔여 9회")
        self.assertEqual(p.lines[0], "몬스터 무리 규모 15% 증가")
        self.assertLessEqual(len(p.lines[1]), view.MOD_WIDTH)
        self.assertEqual(p.lines[-1], "서판 2/4 등록됨")
        self.assertEqual((p.buttons, p.seconds, p.payload), ([("취소", "cancel")], 6, {"kind": "tablet", "id": 5}))

    def test_waystone(self):
        item = {"tier": 15, "rarity_text": "희귀", "summary": [("희귀도", 13, "+13%"), ("무리 규모", 20, "+20%")],
                "mods": [{"text": f"옵션 {n}"} for n in range(9)]}
        p = view.registration_popup({"kind": "waystone", "item": item, "replaced": True, "undo": {}}, 6)
        self.assertEqual(p.title, "경로석 15등급 · 희귀")
        self.assertEqual(p.lines[0], "희귀도 +13%  무리 규모 +20%")
        self.assertEqual(p.lines[-2], "외 4줄")       # 옵션은 6줄까지
        self.assertEqual(p.lines[-1], "다음 판에 붙음 (기다리던 경로석을 바꿈)")

    def test_ask_uses_the_register_key(self):
        p = view.ask_popup({"kind": "same", "item": {"base": "환영 서판"}, "seconds": 10, "key": "Alt+F2"})
        self.assertEqual(p.buttons, [("예", "yes"), ("아니오", "no")])
        self.assertIn("Alt+F2를 한 번 더", p.lines[1])
        self.assertEqual(p.seconds, 10)

    def test_ask_to_start_or_switch(self):
        p = view.ask_popup({"kind": "start", "in_map": False, "seconds": 10, "key": "F4", "batch": None})
        self.assertEqual((p.title, len(p.lines)), ("새 묶음을 시작할까요?", 1))
        self.assertIn("[F4]를 한 번 더", p.lines[0])
        self.assertIn("다음 판부터", view.ask_popup({"kind": "start", "in_map": True, "seconds": 10}).lines[1])
        ev = {"kind": "switch", "item": {"base": "의식 서판"}, "seconds": 10, "key": "F4", "batch": 3, "uncaptured": False}
        p = view.ask_popup(ev)
        self.assertEqual(p.title, "지금 묶음(3)을 끝내고 새 묶음을 시작할까요?")
        self.assertEqual((p.lines[0], len(p.lines)), ("의식 서판", 2))
        self.assertIn("통계에서 빠집니다", view.ask_popup(dict(ev, uncaptured=True)).lines[-1])

    def test_last_tablet(self):
        p = view.registration_popup({"kind": "tablet", "item": {"base": "의식 서판"}, "count": 4, "slots": 4,
                                     "note": "묶음 1 끝 · 묶음 2 시작", "undo": {}}, 6)
        self.assertEqual(p.lines, ["묶음 1 끝 · 묶음 2 시작", "서판 4장 등록 완료"])

    def test_help_can_be_dismissed_for_good(self):
        self.assertIn(("다시 보지 않기", "never"), view.help_popup(KEYS).buttons)
        self.assertIsNone(view.help_popup(KEYS).seconds)

    def test_help_is_two_keys_and_one_line(self):
        p = view.help_popup(KEYS)
        self.assertEqual([k[:2] for k in p.keys], [("F4", "맵에 들어가기 전"), ("F3", "맵에서 나온 뒤")])
        self.assertEqual(len(p.lines), 1)
        self.assertTrue(all(len(text) <= 40 for _, text in p.more))


class QuitQuestion(unittest.TestCase):
    """[끝내기]: 끝내면 잃는 것(Ctrl+C로 끌 때와 같은 동작 기준)이 있을 때만 묻는다."""

    def ask(self, **kw):
        return view.quit_question(status(**kw))

    def test_nothing_lost_means_no_question(self):
        self.assertIsNone(view.quit_question(None))
        self.assertIsNone(self.ask(recording=False, in_map=True, last_run=run("active")))   # 기록하지 않는 판
        self.assertIsNone(self.ask(last_run=None))                                       # 열린 묶음, 판 없음
        self.assertIsNone(self.ask(last_run=run("completed", captures=1)))               # 캡처까지 끝남
        self.assertIsNone(self.ask(last_run=run("abandoned")))

    def test_in_map_run_would_be_dropped(self):
        q = self.ask(in_map=True, last_run=run("active", area="MapB"))
        self.assertIn("맵 안입니다(MapB)", q)
        self.assertIn("통계에서 빠집니다", q)
        q = self.ask(in_map=True, last_run=run("active", captures=1))     # 캡처 뒤 다시 들어간 판
        self.assertIn("마지막 캡처 때까지만", q)

    def test_uncaptured_run_of_this_session(self):
        last = dict(run("completed"), ended_at="2026-12-09 20:10:00")
        self.assertIn("아직 캡처하지 않았습니다", self.ask(last_run=last, since="2026-12-09 20:00:00"))
        self.assertIn("아직 캡처하지 않았습니다", self.ask(last_run=last))           # 켠 시각을 모르면 묻는다
        # 켜기 전에 끝난 판은 지금도 캡처할 수 없다: 끝내도 달라지지 않는다
        self.assertIsNone(self.ask(last_run=last, since="2026-12-09 21:00:00"))

    def test_died_run_would_not_continue(self):
        last = dict(run(captures=1), died=1, ended_at="2026-12-09 20:10:00")
        q = self.ask(last_run=last, since="2026-12-09 20:00:00")            # 캡처했어도 묻는다
        self.assertIn("이어지지 않습니다", q)
        self.assertNotIn("캡처하지 않았습니다", q)
        q = self.ask(last_run=dict(last, captures=0))
        self.assertIn("아직 캡처하지 않았습니다", q)
        self.assertIn("이어지지 않습니다", q)
        self.assertIsNone(self.ask(last_run=last, since="2026-12-09 21:00:00"))     # 켜기 전에 끝난 판은 지금도 이어지지 않는다
        self.assertIsNone(self.ask(last_run=dict(last, status="skipped")))

    def test_popup_has_quit_and_keep(self):
        p = view.quit_popup("맵 안입니다(MapA).", 12)
        self.assertEqual(p.buttons, [("끝내기", "quit"), ("그대로 두기", "close")])
        self.assertEqual((p.kind, p.seconds), ("quit", 12))
        self.assertIn("다시 켜면 이어서", p.lines[-1])


class RemindersOnce(unittest.TestCase):
    def test_each_reminder_once_per_batch(self):
        r = view.Reminders(3)
        self.assertEqual(r.update(status(tablets=0)), [])     # 처음 본 묶음은 알리지 않는다
        s = status(tablets=0, recorded=1, last_run=run("active"))
        self.assertEqual(r.update(s), ["묶음 3 시작 · 서판 0장"])
        self.assertEqual(r.update(s), [])
        s = status(tablets=0, recorded=2, skipped=[(1, "MapA")], runs=0)
        self.assertEqual(r.update(s), ["판 1(MapA)은 캡처가 없어 통계에서 뺐습니다."])
        self.assertEqual(r.update(s), [])
        s = status(tablets=0, recorded=4, skipped=[(1, "MapA")], runs=3)
        self.assertEqual(r.update(s), ["판 3개. 묶음을 끝내려면 은신처에서 Ctrl+F3."])
        self.assertEqual(r.update(s), [])

    def test_first_run_tells_what_is_attached(self):
        masters = [{"id": "jado", "name": "자도"}]
        for master, text in (("jado", "대가 자도"), (None, "대가 정하지 않음")):
            r = view.Reminders(10)
            r.update(status(masters=masters, master=master))
            s = status(recorded=1, last_run=run("active"), masters=masters, master=master)
            self.assertEqual(r.update(s), [f"묶음 3 시작 · 서판 2장 · {text}"])
            self.assertEqual(r.update(s), [])

    def test_restart_does_not_repeat_old_news(self):
        r = view.Reminders(3)
        self.assertEqual(r.update(status(tablets=0, recorded=5, runs=4, skipped=[(1, "MapA")])), [])
        self.assertEqual(r.update(status(tablets=0, recorded=5, runs=4, skipped=[(1, "MapA")])), [])

    def test_off_says_nothing(self):
        self.assertEqual(view.Reminders(3).update(status(recording=False, batch_id=None)), [])

    def test_overlaps(self):
        self.assertTrue(view.overlaps((0, 0, 10, 10), (9, 9, 5, 5)))
        self.assertFalse(view.overlaps((0, 0, 10, 10), (10, 0, 5, 5)))


class KeySpecs(unittest.TestCase):
    CURRENT = {"기록": "Ctrl+F3", "캡처": "F3", "등록": "F4"}
    RESERVED = {"Alt+E": "가격 검색 오버레이(Alt+E)와 겹칩니다.", "Alt+F4": "창을 닫는 키",
                "Ctrl+C": "복사 키", "Ctrl+V": "붙여넣기 키"}

    def test_combo(self):
        self.assertEqual(keyspec.combo("F5", set()), ("F5", None))
        self.assertEqual(keyspec.combo("F5", {"Shift", "Ctrl"}), ("Ctrl+Shift+F5", None))
        self.assertEqual(keyspec.combo("e", {"Alt"}), ("Alt+E", None))
        self.assertEqual(keyspec.combo("KP_7", set()), ("Num7", None))
        self.assertEqual(keyspec.combo("Prior", {"Ctrl"}), ("Ctrl+PageUp", None))
        self.assertEqual(keyspec.combo("Control_L", {"Ctrl"}), (None, None))    # 수정 키만: 다음 키를 기다림
        for keysym in ("Escape", "Return", "Tab", "BackSpace", "Win_L"):
            spec, message = keyspec.combo(keysym, set())
            self.assertIsNone(spec)
            self.assertTrue(message)

    def test_state_bits(self):
        self.assertEqual(keyspec.state_modifiers(0x0004 | 0x20000), {"Ctrl", "Alt"})
        self.assertEqual(keyspec.state_modifiers(0x0008), set())       # Num Lock 등은 무시

    def test_combo_specs_parse(self):
        for keysym, mods in (("F24", {"Alt"}), ("Pause", set()), ("space", {"Ctrl"}), ("9", {"Ctrl"}),
                             ("Next", set()), ("Insert", {"Shift"})):
            spec, _ = keyspec.combo(keysym, mods)
            hotkeys.parse_key(spec)

    def check(self, spec, action="캡처"):
        return keyspec.check(spec, action, self.CURRENT, self.RESERVED)

    def test_check(self):
        self.assertTrue(self.check("F6")[0])
        self.assertTrue(self.check("Ctrl+Shift+F9")[0])
        self.assertTrue(self.check("f3")[0])                    # 지금 자기 키(같은지 확인은 창에서)
        ok, message = self.check("F4")
        self.assertFalse(ok)
        self.assertIn("등록", message)
        self.assertFalse(self.check("ctrl+f3")[0])              # 대소문자가 달라도 같은 키
        for spec in ("Alt+E", "alt+e", "Alt+F4", "Ctrl+C", "Ctrl+V"):
            ok, message = self.check(spec)
            self.assertFalse(ok, spec)
        self.assertIn("가격 검색", self.check("Alt+E")[1])
        self.assertFalse(self.check("E")[0])                    # 글자 하나는 채팅·게임과 겹친다
        self.assertFalse(self.check("Space")[0])
        self.assertTrue(self.check("Ctrl+E")[0])
        self.assertFalse(self.check("Ctrl+")[0])
        self.assertFalse(self.check("Hyper+F5")[0])


class FakeUser32:
    """가짜 RegisterHotKey. busy: 다른 프로그램이 잡고 있는 키(바꿀 수 있다). held: 우리가 등록한 키."""

    def __init__(self, busy=()):
        self.busy = {hotkeys.parse_key(s) for s in busy}
        self.held = {}
        self.last_error = 0

    def take(self, spec, on=True):
        (self.busy.add if on else self.busy.discard)(hotkeys.parse_key(spec))

    def RegisterHotKey(self, hwnd, n, mods, vk):
        if (mods & ~hotkeys.MOD_NOREPEAT, vk) in self.busy:
            self.last_error = hotkeys.ERROR_HOTKEY_ALREADY_REGISTERED
            return 0
        self.held[n] = vk
        return 1

    def UnregisterHotKey(self, hwnd, n):
        self.held.pop(n, None)
        return 1


class Gating(unittest.TestCase):
    """게임 창이 맨 앞일 때만, 캡처·등록은 기록 중에만 등록한다. 실제로 Windows에 등록하지 않고 가짜로."""

    def loop(self, busy=(), fails=None, fronts=None, logs=None, reports=None):
        bindings = [("기록", "Ctrl+F3", lambda: None), ("캡처", "F3", lambda: None, "recording"),
                    ("등록", "F4", lambda: None, "recording")]
        loop = hotkeys.HotkeyLoop(bindings, log=(logs.append if logs is not None else lambda text: None),
                                  game_class="POEWindowClass",
                                  on_keys=reports.append if reports is not None else None,
                                  on_front=(fronts.append if fronts is not None else None),
                                  on_fail=(lambda name, spec, text: fails.append(spec)) if fails is not None else None)
        loop._user32 = FakeUser32(busy)
        loop.thread = type("T", (), {"ident": __import__("threading").get_ident()})()     # 이 스레드를 단축키 스레드로
        return loop

    def names(self, loop):
        return sorted(name for name, _ in loop.registered)

    def test_wanted(self):
        self.assertTrue(hotkeys.wanted(None, True, set()))
        self.assertFalse(hotkeys.wanted(None, False, set()))
        self.assertTrue(hotkeys.wanted(None, None, set()))                 # 게임을 따지지 않음
        self.assertFalse(hotkeys.wanted("recording", True, set()))
        self.assertTrue(hotkeys.wanted("recording", True, {"recording"}))
        self.assertFalse(hotkeys.wanted("recording", False, {"recording"}))
        self.assertFalse(hotkeys.wanted(None, True, set(), suspended=True))

    def test_front_after(self):
        self.assertTrue(hotkeys.front_after("POEWindowClass", False, "POEWindowClass", False))
        self.assertFalse(hotkeys.front_after("Chrome_WidgetWin_1", False, "POEWindowClass", True))
        self.assertFalse(hotkeys.front_after("POE2_Launcher", False, "POEWindowClass", True))   # 런처는 게임이 아님
        self.assertTrue(hotkeys.front_after("TkTopLevel", True, "POEWindowClass", True))       # 우리 창: 그대로
        self.assertFalse(hotkeys.front_after("TkTopLevel", True, "POEWindowClass", False))

    def test_switching(self):
        fronts = []
        loop = self.loop(fronts=fronts)
        classes = {1: ("POEWindowClass", False), 2: ("Chrome_WidgetWin_1", False), 3: ("TkTopLevel", True)}
        real = hotkeys.window_class, hotkeys.own_window
        hotkeys.window_class = lambda h: classes[h][0]
        hotkeys.own_window = lambda h: classes[h][1]
        try:
            loop._sync()
            self.assertEqual(self.names(loop), [])                  # 처음: 게임이 앞에 없음
            loop.foreground_changed(1)
            self.assertEqual(self.names(loop), ["기록"])
            loop.set_group("recording", True)
            self.assertEqual(self.names(loop), ["기록", "등록", "캡처"])
            loop.foreground_changed(3)                              # 오버레이를 눌러도 그대로
            self.assertEqual(self.names(loop), ["기록", "등록", "캡처"])
            loop.foreground_changed(2)
            self.assertEqual(self.names(loop), [])
            self.assertEqual(loop._user32.held, {})
            loop.foreground_changed(2)                              # 같은 상태는 다시 알리지 않는다
            loop.foreground_changed(1)
            self.assertEqual(self.names(loop), ["기록", "등록", "캡처"])
            self.assertEqual(fronts, [True, False, True])
            self.assertEqual(loop.switches, 3)
        finally:
            hotkeys.window_class, hotkeys.own_window = real

    def test_failure_reported_each_time_the_state_changes(self):
        fails = []
        loop = self.loop(busy=["F4"], fails=fails)
        loop.game_front = True
        loop.groups_on = {"recording"}
        for _ in range(3):
            loop.game_front = True
            loop._sync()
            loop.game_front = False
            loop._sync()
        self.assertEqual(fails, ["F4"] * 3)       # 실패할 때마다(상태가 바뀔 때마다) 알린다. 같은 상태는 다시 안 알림
        self.assertIn("등록", loop.failed)

    def front(self, loop, on):
        loop.game_front = on
        loop._sync()

    def held_specs(self, loop):
        return sorted(spec for name, spec in loop.registered)

    def test_both_orders_register_capture_and_register_keys(self):
        # 실제 게임: 게임을 앞에 둔 뒤 기록을 켜거나, 기록을 켠 뒤 게임으로 돌아가거나. 둘 다 F3·F4가 등록돼야 한다
        for order in ("front first", "record first"):
            loop = self.loop()
            if order == "front first":
                self.front(loop, True)
                loop.set_group("recording", True)
            else:
                loop.set_group("recording", True)
                self.front(loop, True)
            self.assertEqual(self.held_specs(loop), ["Ctrl+F3", "F3", "F4"], order)
            self.assertEqual(sorted(loop._user32.held.values()),
                             sorted(hotkeys.parse_key(k)[1] for k in ("Ctrl+F3", "F3", "F4")))

    def test_other_program_holding_f3_while_the_game_is_in_front(self):
        # 가설: 가격 검색 오버레이가 게임이 앞일 때만 F3을 잡는다. 기록을 켜는 순간 이미 잡혀 있으면 우리는 실패한다
        logs, reports = [], []
        loop = self.loop(logs=logs, reports=reports)
        loop._user32.take("F3")                     # 게임이 앞에 오자 다른 프로그램이 먼저 잡음
        self.front(loop, True)
        loop.set_group("recording", True)           # Ctrl+F3
        self.assertEqual(self.held_specs(loop), ["Ctrl+F3", "F4"])
        self.assertEqual(reports[-1]["캡처"], ("F3", False, hotkeys.ERROR_HOTKEY_ALREADY_REGISTERED))
        self.assertIn("[단축키] 등록된 키: Ctrl+F3, F4 / 등록 못 함: F3 (게임 앞 · 기록 중)", logs)
        self.assertTrue(any("F3을(를) 다른 프로그램이 쓰고 있어" in t and "오류 1409" in t for t in logs))
        # 게임 뒤로 가면 쉬는 줄, 다시 앞으로 오면 같은 결과를 다시 남긴다(바뀔 때마다 한 줄)
        self.front(loop, False)
        self.assertEqual(logs[-1], "[단축키] 등록된 키: 없음 (게임이 앞에 없어 단축키를 쉬고 있습니다)")
        self.assertEqual(reports[-1]["캡처"], ("F3", None, 0))
        count = len(logs)
        loop._sync()                                # 바뀐 것이 없으면 찍지 않는다
        self.assertEqual(len(logs), count)
        self.front(loop, True)
        # 다른 프로그램이 놓으면 다음 전환 때 잡고, 바뀐 상태를 알린다(오버레이의 실패 표시가 지워진다)
        loop._user32.take("F3", False)
        self.front(loop, False)
        self.front(loop, True)
        self.assertEqual(self.held_specs(loop), ["Ctrl+F3", "F3", "F4"])
        self.assertEqual(reports[-1]["캡처"], ("F3", True, 0))
        self.assertEqual(logs[-1], "[단축키] 등록된 키: Ctrl+F3, F3, F4 (게임 앞 · 기록 중)")

    def test_we_keep_f3_if_we_registered_first(self):
        loop = self.loop()
        loop.set_group("recording", True)
        self.front(loop, True)
        loop._user32.take("F3")                     # 다른 프로그램은 뒤늦게 잡으려다 실패(가짜에서는 표시만)
        loop._sync()
        self.assertIn("F3", self.held_specs(loop))

    def test_recording_off_clears_the_failure(self):
        reports = []
        loop = self.loop(busy=["F4"], reports=reports)
        self.front(loop, True)
        loop.set_group("recording", True)
        self.assertFalse(reports[-1]["등록"][1])
        loop.set_group("recording", False)
        self.assertEqual(reports[-1]["등록"], ("F4", None, 0))   # 기록이 꺼지면 F4는 쉰다(실패 표시가 지워짐)

    def test_log_lines_are_limited(self):
        logs = []
        loop = self.loop(logs=logs)
        loop.set_group("recording", True)
        self.front(loop, True)
        for n in range(60):                         # 다른 프로그램이 F3을 잡았다 놓았다 하며 결과가 계속 바뀜
            loop._user32.take("F3", n % 2 == 0)
            self.front(loop, False)
            self.front(loop, True)
        state_lines = [t for t in logs if t.startswith("[단축키] 등록된 키")]
        self.assertEqual(len(state_lines), hotkeys.LOG_LIMIT[0])
        self.assertEqual(sum(t.startswith("[단축키] 등록 상태가 자주 바뀌어") for t in logs), 1)

    def limited(self):
        """리뷰 #17 재현: 기록 중에 게임 앞·뒤를 22번 오가 줄 수 제한에 걸린 뒤, F3을 다른 프로그램이 잡는다."""
        logs, now = [], [1000.0]
        loop = self.loop(logs=logs)
        loop.clock = lambda: now[0]
        loop.set_group("recording", True)
        self.front(loop, True)
        for n in range(22):
            self.front(loop, n % 2 == 1)
        loop._user32.take("F3")
        self.front(loop, False)
        self.front(loop, True)
        self.assertFalse(any("등록 못 함: F3" in t for t in logs))     # 제한 때문에 아직 못 찍음
        self.assertEqual(loop.results["캡처"], ("F3", False, hotkeys.ERROR_HOTKEY_ALREADY_REGISTERED))
        return loop, logs, now

    def test_state_held_back_by_the_limit_is_logged_at_the_next_chance(self):
        loop, logs, now = self.limited()
        count = len(logs)
        loop._sync()                                # 아직 1분이 지나지 않음: 찍지 않는다
        self.assertEqual(len(logs), count)
        now[0] += 61                                # 타이머는 없다. 1분 뒤의 첫 기회(여기서는 다시 맞춰 볼 때)
        loop._sync()
        self.assertEqual(logs[count:count + 2][0], "[단축키] 등록된 키: Ctrl+F3, F4 / 등록 못 함: F3 (게임 앞 · 기록 중)")
        self.assertIn("오류 1409", logs[count + 1])
        count = len(logs)
        loop._sync()                                # 한 번 찍었으면 바뀌기 전까지 다시 찍지 않는다
        self.assertEqual(len(logs), count)

    def test_state_held_back_by_the_limit_is_logged_when_a_key_arrives(self):
        loop, logs, now = self.limited()
        now[0] += 61
        loop._handle(1)                             # Ctrl+F3을 받음
        self.assertIn("등록 못 함: F3", logs[-3])
        self.assertEqual(logs[-1], "[단축키] Ctrl+F3 받음")

    def test_suspend_and_rebind(self):
        loop = self.loop()
        loop.game_front = True
        loop._sync()
        loop.suspend(True)
        self.assertEqual(loop._user32.held, {})                     # 키를 바꾸는 창이 열려 있는 동안
        loop.rebind("기록", "Ctrl+F7")
        self.assertEqual(loop._user32.held, {})
        loop.suspend(False)
        self.assertEqual(loop.registered, [("기록", "Ctrl+F7")])
        self.assertEqual(list(loop._user32.held.values()), [hotkeys.parse_key("F7")[1]])


if __name__ == "__main__":
    unittest.main()
