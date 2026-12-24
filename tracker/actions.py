"""단축키가 눌렸을 때 하는 일: 기록 켜기·끄기, 보상 캡처, 서판·경로석 등록. 모두 가볍다. 분석은 여기서 하지 않는다(따로 띄운 프로세스).

화면 복사, 소리, 시계는 밖에서 넣어 준다(시험에서 가짜로 바꿔 끼운다).
- 캡처 키: 가장 최근에 끝난 판이 있을 때만 화면을 한 번 복사해 이미지로 저장한다. 인식은 하지 않는다.
  붙일 판이 없으면 화면을 복사하지 않는다. 실패해도 다시 복사하지 않는다.
  복사 직후 밝기로 아이템이 있는 칸만 대충 세어(1ms 안팎), 0칸이면 다른 소리로 알린다.
- 기록 키(toggle_recording): 기록이 꺼져 있으면 새 묶음을 열어 켜고, 켜져 있으면 묶음을 닫아 끈다.
  단축키와 오버레이 버튼이 같은 함수를 부른다. 상태가 바뀌면 listeners에 status()를 알린다(publish).
- 오버레이에 보낼 일(등록 요약, 확인할 것, 실패 문구)은 on_event(dict)로 알린다. 오버레이의 취소·예·아니오는
  cancel_registration, accept, decline이다. 모두 이 객체의 DB 연결을 쓰므로 단축키 스레드에서 부른다.
- 하지 않은 까닭은 둘로 가른다: _guide는 안내(아직 때가 아님, 복사된 것이 없음 등), _fail은 진짜 오류(복사·저장 실패).
- 등록 키가 묻는 것(_ask)은 셋이고 하나만 묻는다. 정한 시간 안에 등록 키를 한 번 더 누르거나 [예]를 누르면 '맞다'다.
  start: 기록이 꺼져 있을 때. 묻는 누름은 게임에 보내지도 클립보드를 읽지도 않는다. '맞다' 누름이 묶음을 열고 평소처럼 등록한다.
  switch: 판이 있는 묶음에 서판을 등록할 때. '맞다'면 묶음을 닫고 새로 열어, 묻기 전에 읽어 둔 그 서판을 붙인다(다시 보내거나
  읽지 않는다). same: 같은 서판이 이미 있을 때(사용자 결정 2026-12-09, 앞의 둘은 2026-12-22).
- 캡처는 screen_guard(grid) 안에서 화면을 복사한다. 오버레이가 보상 칸과 겹치면 그동안 숨기는 데 쓴다.
- "저장할까요?"(ask_capture, 사용자 결정 2026-12-22): 캡처 키·[캡처] 단추·반짝이는 아이콘 오른쪽 클릭 모두 한 번 복사해 바로
  저장하고, 오버레이가 저장할지 묻게 한다. [저장](keep_capture)은 묻던 것을 닫을 뿐이고 [버리기](discard_capture)는 그 캡처를
  지운다(같은 귀환의 캡처를 덮어쓴 것이면 앞 캡처로 되돌린다). 둘 다 화면을 읽지 않는다. 먼저 저장해 두므로 답이 없거나
  프로그램이 꺼져도 캡처를 잃지 않는다.
- 캡처 키는 기록 중일 때만 동작한다(사용자 결정 2026-12-09). 꺼져 있는 동안은 Windows에 등록하지도 않지만(hotkeys의 묶음),
  불렸을 때도 거절한다. 등록 키는 묶음을 시작하는 데도 쓰므로 늘 등록한다(2026-12-22).
- 등록 키(register(send=True)): 게임에 Ctrl+C를 한 번 보내고(send_copy, 사용자 결정 2026-12-22), 클립보드 순번이 바뀌면
  한 번 읽는다. 바뀌지 않으면 읽지 않고 알린다(옛 내용을 등록하지 않게). 다시 보내지 않는다. 보내지 않는 설정이면 예전처럼
  바로 읽는다. 오버레이의 [등록] 단추(register())는 보내지 않고 이미 복사된 것을 읽는다(마우스가 단추 위에 있으므로).
- 등록: 클립보드를 한 번 읽는다. 게임이 복사한 아이템 텍스트가
  경로석이나 서판이면 등록한다. 그 밖이면 저장하지 않는다. 클립보드 내용은 콘솔에 찍지 않는다(다른 프로그램에서
  복사한 개인 정보일 수 있다). 해석 모듈(itemtext)은 이 키를 처음 눌렀을 때 불러온다.
이 모듈과 이 모듈이 불러오는 것은 watch에서 쓰이므로 인식 모듈(vision, marks, inventory)을 불러오지 않는다.
"""
import contextlib
import os
from datetime import datetime, timedelta

from .grid import count_occupied
from .png import encode_png
from .confirm import Confirm
from .masters import UNSET, current, name_of
from .store import NoTarget, SameTablet

OK, EMPTY, FAIL = "ok", "empty", "fail"
# 게임에 Ctrl+C를 보내지 못한 까닭(copykey의 결과, hotkeys.HotkeyLoop.send_copy) -> 알릴 글
COPY_SENT = "sent"
COPY_FAILURES = {
    "front": "게임 창이 맨 앞이 아니라 Ctrl+C를 보내지 않았습니다.",
    "keys": "Ctrl·Shift·Alt 같은 키가 눌려 있어 Ctrl+C를 보내지 않았습니다. 키를 떼고 다시 누르세요.",
    "refused": "방금 누른 등록 키를 확인하지 못해 Ctrl+C를 보내지 않았습니다. 다시 누르세요.",
    "blocked": "Windows가 막아 Ctrl+C를 보내지 못했습니다.",
    "lost": "단축키 도우미가 답하지 않아 Ctrl+C를 보내지 못했습니다.",
}
COPY_GUIDES = ("front", "keys")     # 오류가 아니라 다시 누르면 되는 것
WAYSTONE, TABLET, ASK = "waystone", "tablet", "ask"
ON, OFF = "on", "off"


def beep(kind):
    """소리로 알린다. 성공: 높은 음 한 번, 아이템 0칸: 높은 음 뒤 낮은 음, 실패: 낮은 음 길게,
    경로석 등록: 높은 음 짧게 두 번, 서판 등록: 낮은 음 뒤 높은 음, 확인 필요: 아주 높은 음 짧게 세 번,
    기록 시작: 올라가는 세 음, 기록 끝: 내려가는 세 음."""
    import winsound
    if kind == OK:
        winsound.Beep(1000, 120)
    elif kind == EMPTY:
        winsound.Beep(1000, 100)
        winsound.Beep(600, 220)
    elif kind == WAYSTONE:
        winsound.Beep(1400, 70)
        winsound.Beep(1400, 70)
    elif kind == TABLET:
        winsound.Beep(700, 90)
        winsound.Beep(1100, 120)
    elif kind == ASK:
        for _ in range(3):
            winsound.Beep(1600, 60)
    elif kind in (ON, OFF):
        notes = (660, 880, 1320) if kind == ON else (1320, 880, 660)
        for hz in notes:
            winsound.Beep(hz, 90)
    else:
        winsound.Beep(300, 450)


def now_text():
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def grid_dict(grid):
    return {"x": grid.x, "y": grid.y, "pitch": grid.pitch, "cols": grid.cols, "rows": grid.rows,
            "left": getattr(grid, "left", 0), "top": getattr(grid, "top", 0)}


def write_atomic(path, data):
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


class Actions:
    def __init__(self, open_store, grid, grab, image_dir, empty_below=60.0, sound=beep, log=print, clock=now_text,
                 read_clipboard=None, item_labels=None, tablet_slots=4, confirm=None, register_key="등록 키",
                 toggle_key="기록 키", in_map=lambda: False, since=None, capture_key="캡처 키",
                 on_event=None, screen_guard=None, sequence=lambda: 0, wait_copied=lambda before: None,
                 masters=()):
        """open_store() -> Store(단축키 스레드에서 처음 쓸 때 연다)
        grid: 보상을 읽을 칸(화면 좌표). grab(grid) -> (RGBA 행 목록, 그 행 목록 기준의 grid)
        image_dir: 캡처 이미지를 둘 폴더.
        read_clipboard() -> 클립보드 글자. item_labels: config의 item_text. tablet_slots: 묶음당 서판 수.
        confirm: 같은 서판을 한 장 더 등록할지 묻는 것(confirm.Confirm). register_key, toggle_key: 안내에 쓸 키 이름.
        in_map() -> 지금 맵 안인지(로그를 읽는 쪽이 안다). since: 이번에 watch를 켠 시각(그 전에 끝난 판은 캡처하지 않음).
        on_event(dict): 오버레이에 알릴 일. screen_guard(grid): 화면을 복사하는 동안 쓸 context manager.
        sequence() -> 클립보드 순번, wait_copied(순번) -> 바뀌기까지 걸린 초 또는 None(clipboard.py).
        masters: 고를 수 있는 아틀라스 대가 [{id, name}](masters.choices)."""
        self.masters = list(masters)
        self.grid_problem = lambda: None    # 보상을 읽을 칸을 정하지 않아 캡처할 수 없는 까닭(settings.grid_problem) 또는 None
        self.sequence, self.wait_copied = sequence, wait_copied
        # 게임에 Ctrl+C를 한 번 보내고 COPY_SENT나 못 보낸 까닭을 돌려준다. None: 보내지 않는 방식(이미 복사된 것을 읽는다)
        self.send_copy = lambda: None
        self.capture_key = capture_key
        self.on_event = on_event or (lambda event: None)
        self.screen_guard = screen_guard or (lambda grid: contextlib.nullcontext())
        self._asked = None      # 묻는 중인 것 {kind, key(Confirm의 키), batch(물을 때의 묶음), tablet(원문, 같은 서판 키, 해석 결과)}
        self.ask_capture = False    # 캡처한 뒤 "저장할까요?"를 물을지(오버레이가 있고 설정 overlay.capture_confirm이 켜졌을 때)
        self._unconfirmed = None    # "저장할까요?"를 묻는 중인 캡처 id
        self._previous = None       # 그 캡처가 덮어쓴 앞 캡처 (Store.capture_snapshot, 이미지 바이트). [버리기]면 되돌린다
        self.since = since
        self.toggle_key = toggle_key
        self.in_map = in_map
        self.away = lambda: None        # 마지막 판이 끝난 뒤 들어간 판이 아닌 지역의 이름(로그를 읽는 쪽이 안다). 없으면 None
        self.at_home = lambda: None     # 지금 은신처인지(로그를 읽는 쪽이 안다). 모르면 None
        self.listeners = []     # 기록 상태가 바뀌면 listener(status())를 부른다(단축키 켜고 끄기, 나중의 오버레이)
        self.confirm = confirm or Confirm()
        self.register_key = register_key
        self.read_clipboard = read_clipboard
        self.item_labels = item_labels
        self.tablet_slots = tablet_slots
        self.open_store = open_store
        self.grid = grid
        self.grab = grab
        self.image_dir = image_dir
        self.empty_below = empty_below
        self.sound = sound
        self.log = log
        self.clock = clock
        self._store = None

    @property
    def store(self):
        if self._store is None:
            self._store = self.open_store()
        return self._store

    # ---- 기록 켜기·끄기 (단축키와 오버레이 버튼이 같이 쓴다)
    # Actions의 DB 연결은 처음 쓴 스레드(지금은 단축키 스레드)에 묶인다. 다른 스레드(오버레이 창 등)에서 부를 때는
    # 그 스레드에서 직접 부르지 말고 단축키 스레드로 넘겨 부르게 한다.

    def status(self):
        """지금 상태. recording, batch_id, batch_name(사용자가 붙인 이름 또는 None), tablets(수), slots, runs(캡처가 있는 완료 판 수), in_map이 기본이고,
        오버레이용으로 at_home(은신처인지, 모르면 None), tablet_names, recorded(기록된 판 수), last_run, skipped([(묶음 안 순번, 맵 이름이나 지역 ID)]),
        unconfirmed("저장할까요?"를 묻는 중인 캡처 id), waystone(다음 판을 기다리는 경로석의 해석 결과), keys, since(이번에 watch를 켠 시각, [끝내기] 확인용)가 있다."""
        bid = self.store.open_batch()
        runs = self.store.batch_runs(bid) if bid else []
        names = [t.get("base") or t.get("name") or "?" for t in self.store.current_tablets()[1]] if bid else []
        pending = self.store.pending_waystone()
        in_run = bool(self.in_map()) and bool(runs) and runs[-1]["status"] == "active"
        import json
        return {"recording": bid is not None, "batch_id": bid,
                "batch_name": self.store.batch_name(bid) if bid else None, "tablets": len(names), "slots": self.tablet_slots,
                # 대가: master는 지금 대가(None이면 정하지 않음), run_master는 맵 안에 있는 기록 중인 판에 적힌 대가
                # (in_run일 때만 뜻이 있다. None이면 모름)
                "masters": self.masters, "master": current(self.store, self.masters), "in_run": in_run,
                "run_master": self.store.run_master(runs[-1]["id"]) if in_run else None,
                "runs": sum(1 for r in runs if r["status"] == "completed" and r["captures"]),
                "in_map": bool(self.in_map()), "at_home": self.at_home(),
                "tablet_names": names, "recorded": len(runs), "last_run": runs[-1] if runs else None,
                "skipped": [(n, r["area_name"] or r["area"]) for n, r in enumerate(runs, 1) if r["status"] == "skipped"],
                "waystone": json.loads(pending["info"]) if pending else None,
                "keys": {"toggle": self.toggle_key, "capture": self.capture_key, "register": self.register_key},
                "since": self.since, "unconfirmed": self._unconfirmed}

    def set_keys(self, toggle=None, capture=None, register=None):
        """키를 바꾼 뒤 안내 문구에 쓸 키 이름을 바꾼다."""
        self.toggle_key = toggle or self.toggle_key
        self.capture_key = capture or self.capture_key
        self.register_key = register or self.register_key

    def publish(self):
        """지금 상태를 listeners에 알린다(로그에서 판이 시작·끝났을 때 watch가 부른다)."""
        self._changed()

    def _changed(self):
        self._drop_stale()
        if self._unconfirmed is not None and not self._can_discard():
            # 답이 없는 채로 다음 판이 시작되거나 기록이 꺼졌다: 저장으로 본다(이미 저장돼 있다)
            self.log(f"[캡처] #{self._unconfirmed} 답이 없어 저장으로 두었습니다.")
            self._unconfirmed = self._previous = None
        state = self.status()
        for listener in self.listeners:
            try:
                listener(state)
            except Exception as err:
                self.log(f"[상태 알림 오류] {err!r}")

    def _start_batch(self):
        """새 묶음을 열고 알린다. 대가를 정하지 않았으면 골라 달라고 한다(정해져 있으면 알리지 않는다, 사용자 결정 2026-12-22)."""
        bid, tablets = self.store.start_recording(self.clock())
        note = (" · 맵 안에서 켰습니다: 지금 판은 기록하지 않고 다음 판부터 기록합니다" if self.in_map() else "")
        self.log(f"기록 시작 · 묶음 {bid} (서판 {tablets}장){note}")
        self._changed()
        if self.masters and current(self.store, self.masters) is None:
            self.on_event({"type": "pick_master", "masters": self.masters})
        return bid

    def _close_batch(self):
        """열린 묶음을 닫고 (그 id, 판 수, 캡처가 없어 뺀 판 수). 닫을 수 없으면 NoTarget."""
        closed, runs, skipped = self.store.close_batch(self.clock())
        note = f", 캡처가 없어 뺀 판 {skipped}" if skipped else ""
        self.log(f"기록 끝 · 묶음 {closed} 닫음 (판 {runs}{note}) · 통계는 오버레이의 [통계](또는 python -m tracker stats)")
        return closed, runs, skipped

    def toggle_recording(self):
        if self.store.open_batch() is None:
            self._start_batch()
            self.sound(ON)
            return ON
        if self.in_map():       # 기록하지 않는 판(켜기 전에 들어간 맵)이어도 맵 안이면 닫지 않는다
            return self._guide("맵 안입니다. 은신처에서 누르세요.")
        more = self._more_to_capture()
        try:
            closed, runs, skipped = self._close_batch()
        except NoTarget as err:
            return self._guide(str(err))
        self.sound(OFF)
        self._changed()
        self.on_event({"type": "ended", "batch": closed, "runs": runs, "skipped": skipped, "more": more})
        return OFF

    # ---- 묻기 (등록 키를 한 번 더, 또는 옆 창의 [예]·[아니오])

    def _ask(self, kind, question, key=None, tablet=None, **event):
        """묻기 시작한다. 이전에 묻던 것은 버린다. 시간이 지났는지는 다음 누름 때 비교한다(타이머 없음)."""
        key = (kind, key)
        self.confirm.ask(key)
        self._asked = {"kind": kind, "key": key, "batch": self.store.open_batch(), "tablet": tablet}
        self.log(f"[확인] {question} 맞으면 {self.confirm.seconds:g}초 안에 {self.register_key}을(를) 한 번 더 누르세요."
                 " (아니면 그냥 두세요)")
        self.sound(ASK)
        self.on_event({"type": "ask", "kind": kind, "seconds": self.confirm.seconds, "key": self.register_key,
                       "batch": self._asked["batch"], **event})
        return ASK

    def _take(self, kind, key=None):
        """이번 누름이 묻던 kind에 대한 '맞다'면 묻던 것, 아니면 None. 맞든 아니든 묻던 것은 버린다."""
        asked, self._asked = self._asked, None
        return asked if self.confirm.take((kind, key)) else None

    def _drop_stale(self):
        """묻는 사이에 기록 상태가 달라졌으면(묶음을 켜거나 끔, 맵에 들어감) 묻던 것과 읽어 둔 텍스트를 버린다."""
        asked = self._asked
        if asked and (asked["batch"] != self.store.open_batch() or (asked["kind"] == "switch" and self.in_map())
                      or (asked["kind"] == "same" and self._recorded())):
            self._drop_question()

    def _drop_question(self):
        self.confirm.take(None)
        if self._asked:
            self._asked = None
            self.on_event({"type": "answered"})

    def _recorded(self):
        """열린 묶음에 기록된 판들(진행 중 포함). 죽어서 돌아온 판은 잃은 판이라 세지 않는다."""
        bid = self.store.open_batch()
        return [r for r in self.store.batch_runs(bid) if r["status"] != "died"] if bid else []

    def _more_to_capture(self):
        """마지막 판을 캡처한 뒤 같은 맵에 다시 들어갔다 왔는데 그 뒤로 캡처하지 않았는지. 앞 캡처가 있어 판은 빠지지 않는다."""
        runs = self._recorded()
        last = runs[-1] if runs else None
        return bool(last and last["status"] == "completed" and last["captures"]
                    and last["captured_end"] != last["ended_at"])

    def accept(self):
        """확인 창의 [예]. 게임에 보내지도 클립보드를 읽지도 않는다(마우스가 단추 위에 있다). start는 묶음만 연다."""
        self._drop_stale()
        asked = self._asked and self._take(*self._asked["key"])
        if not asked:
            return self._guide(f"확인할 것이 없거나 시간이 지났습니다. {self.register_key}를 다시 누르세요.")
        if asked["kind"] == "start":
            self._start_batch()
            self.sound(ON)
            return ON
        if asked["kind"] == "switch":
            return self._switch_batch(asked["tablet"])
        return self._add_tablet(*asked["tablet"], confirmed=True)

    def decline(self):
        """확인 창의 [아니오]: 묻던 것을 버린다."""
        self._asked = None
        self.confirm.take(None)
        self.log("[확인] 하지 않았습니다.")

    def _switch_batch(self, tablet):
        """지금 묶음을 닫고 새 묶음을 열어, 읽어 둔 서판을 붙인다."""
        try:
            closed = self._close_batch()[0]
        except NoTarget as err:
            return self._guide(str(err))
        bid = self._start_batch()
        result = self._add_tablet(*tablet, confirmed=True, note=f"묶음 {closed} 끝 · 묶음 {bid} 시작")
        self.sound(ON)
        return result

    def set_master(self, master):
        """지금 쓰는 아틀라스 대가를 정한다(오버레이의 대가 이름, 클릭 1번 = 1번. None이면 정하지 않음). 맵 안이면 진행 중인
        그 판에도 바로 적고(까먹고 들어간 뒤 고르는 경우), 그 뒤에 시작하는 판에 적힌다. 은신처에서 바꾸면 이미 끝난 판은
        그대로다(사용자 결정 2026-12-22). 화면·클립보드를 읽지 않고 DB만 쓴다."""
        if master is not None and master not in {m["id"] for m in self.masters}:
            return self._fail("설정(atlas_masters)에 없는 대가입니다.")
        run = self.store.active_run()
        if master != self.store.master() or (run and self.store.run_master(run) != master):
            # 지금 대가를 먼저 쓰고 진행 중인 판을 찾는다. 그 사이 새 판이 시작돼도 옛 값이 남지 않는다(__main__의 on_new)
            self.store.set_master(master)
            run = self.store.active_run()
            if run:
                self.store.set_run_master(run, master)
            self.log(f"대가: {name_of(self.masters, master, UNSET)} · "
                     + ("지금 판부터" if run else "다음에 시작하는 판부터"))
        self._changed()
        return master

    def _off(self):
        """기록이 꺼져 있으면 거절하고 True."""
        if self.store.open_batch() is None:
            self._guide(f"기록이 꺼져 있습니다. {self.toggle_key}으로 묶음을 시작하세요.")
            return True
        return False

    def _fail(self, message):
        """진짜 오류(화면 복사, 저장, 클립보드 읽기 실패 등). 오버레이에 붉게 보인다."""
        self.log(f"[실패] {message}")
        self.sound(FAIL)
        self.on_event({"type": "fail", "text": message})
        return FAIL

    def _guide(self, message, kind=FAIL):
        """하지 않은 까닭을 안내한다(사용자가 잘못한 것이 아님). kind: 소리와 돌려주는 값. 보통은 실패와 같고 오버레이의 제목과
        색만 다르다."""
        self.log(f"[안내] {message}")
        self.sound(kind)
        self.on_event({"type": "guide", "text": message})
        return kind

    def area_notice(self, text, ids):
        """판으로 세지 않는 지역에 들어갔다(로그). 지역 ID는 콘솔과 watch.log에 남겨 나중에 접두사를 더할 근거로 쓴다."""
        self.log(f"[지역] {text} ({ids})")
        self.on_event({"type": "area", "text": text})

    def capture_from_icon(self):
        """반짝이는 아이콘을 오른쪽 클릭(클릭 1번 = 화면 복사 1번). 이번 귀환에서 이미 아이템이 보이는 캡처를 했으면
        화면을 읽지 않고 거절한다(두 번 누른 것이 앞 캡처를 덮어쓰지 않게)."""
        try:
            return self.capture(icon=True)
        except Exception as err:        # 오버레이가 결과를 기다리므로 실패도 꼭 알린다
            return self._fail(f"캡처하지 못했습니다: {err!r}")

    def _can_discard(self):
        """묻는 중인 캡처가 아직 이번 귀환의 마지막 캡처인지(다음 판, 재입장, 기록 끝이면 아니다)."""
        try:
            replace = self.store.capture_target(self.since)[2]
        except NoTarget:
            return False
        return bool(replace) and replace[0] == self._unconfirmed

    def _overwritten(self, cid, path):
        """덮어쓸 앞 캡처를 떠 둔다. 아이템이 보이지 않던 캡처(되돌릴 까닭이 없음)이거나 읽지 못하면 None."""
        snapshot = self.store.capture_snapshot(cid)
        if not snapshot or not snapshot["captures"][0]["occupied"]:
            return None
        try:
            with open(path, "rb") as f:
                return snapshot, f.read()
        except OSError:
            return None

    def _later(self, before):
        """지금 시각. 덮어쓸 앞 캡처의 taken_at과 같은 초면(또는 시계가 뒤로 갔으면) 그보다 1초 뒤로 적는다: 분석이 다시 찍은 것을
        taken_at으로 알아보므로(store.save_rewards) 달라야 한다."""
        now = self.clock()
        if not before or now > before:
            return now
        return (datetime.strptime(before, "%Y-%m-%d %H:%M:%S") + timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S")

    def capture(self, icon=False):
        """화면을 한 번 복사해 저장한다. icon: 아이콘 오른쪽 클릭으로 불렀다. ask_capture면 저장한 뒤 오버레이가 묻는다.
        같은 귀환의 앞 캡처를 덮어쓰지 않는 때가 둘 있다: 판으로 세지 않는 지역에 다녀온 뒤(다른 곳의 전리품일 수 있어 화면도
        읽지 않는다), 아이템이 보이던 앞 캡처가 있는데 새 화면에는 하나도 보이지 않을 때(인벤토리를 닫은 채 누름)."""
        if self._off():
            return FAIL
        try:
            run_id, run_ended_at, replace = self.store.capture_target(self.since)
        except NoTarget as err:
            return self._guide(str(err))
        away = self.away()
        if away and replace:
            return self._guide(f"판으로 세지 않는 지역({away})에 다녀온 뒤라 앞 판의 캡처를 바꾸지 않았습니다. 다음 판부터 캡처하세요.")
        problem = self.grid_problem()
        if problem:                 # 엉뚱한 자리를 찍어 보상으로 남기지 않게, 화면을 읽기 전에 알린다
            return self._guide(problem)
        self._drop_question()       # 캡처의 옆 창이 묻던 창을 덮는다. 안 보이는 질문에 답이 되지 않게
        seen = replace and self.store.capture_snapshot(replace[0])["captures"][0]["occupied"]    # 앞 캡처의 아이템 칸 수
        if icon and seen:
            return self._guide(f"이미 캡처했습니다. 다시 찍으려면 {self.capture_key}를 누르세요.")
        taken_at = self._later(replace and self.store.capture_source(replace[0])[0])
        try:
            with self.screen_guard(self.grid):      # 오버레이가 칸과 겹치면 그동안 숨긴다
                rows, grid = self.grab(self.grid)   # 화면 복사: 이 키 입력에 한 번
        except Exception as err:
            return self._fail(f"화면을 복사하지 못했습니다: {err}")
        occupied = count_occupied(rows, grid, self.empty_below)
        if seen and not occupied:
            return self._guide("아이템이 보이지 않아 앞 캡처를 그대로 두었습니다. 다시 찍으려면 인벤토리를 연 채로 "
                               f"{self.capture_key}를 누르세요.", EMPTY)
        if replace:
            image = replace[1]
        else:
            image = f"run{run_id}_{self.store.capture_count(run_id) + 1}.png"
        path = os.path.join(self.image_dir, image)
        previous = self._overwritten(replace[0], path) if replace and self.ask_capture else None
        try:
            os.makedirs(self.image_dir, exist_ok=True)
            write_atomic(path, encode_png(len(rows[0]) // 4, len(rows), rows))
        except OSError as err:
            return self._fail(f"캡처 이미지를 저장하지 못했습니다: {err}")
        cid = self.store.save_capture(run_id, run_ended_at, replace and replace[0], taken_at, image,
                                      grid_dict(grid), occupied)
        ask = self.ask_capture
        self._unconfirmed, self._previous = (cid, previous) if ask else (None, None)
        added = self.store.capture_count(run_id) > 1
        if replace:
            what = "같은 귀환에서 다시 찍어 덮어씀"
        elif added:
            what = "다시 들어갔다 온 판이라 캡처를 하나 더 붙임(보상은 캡처들의 합)"
        else:
            what = "저장"
        found = (f"아이템이 있어 보이는 칸 약 {occupied}개." if occupied else
                 "아이템이 있는 칸이 보이지 않습니다. 인벤토리를 열고 다시 캡처하세요(이 캡처를 덮어씁니다).")
        self.log(f"[캡처] #{cid} {what}: {found}" + (" 저장할지 묻는 중(답이 없으면 저장)." if ask else ""))
        note = (f"판으로 세지 않는 지역({away})에 다녀온 뒤의 캡처입니다. 그곳에서 얻은 것도 이 판의 보상에 들어갈 수 있습니다."
                if away else None)
        if note:
            self.log(f"[캡처] {note}")
        self.sound(OK if occupied else EMPTY)
        self.on_event({"type": "captured", "id": cid, "taken_at": taken_at, "occupied": occupied, "added": added and not replace,
                       "replaced": previous is not None, "ask": ask, "key": self.capture_key, "note": note})
        self._changed()
        return OK if occupied else EMPTY

    def _copy_from_game(self):
        """등록 키: 게임에 Ctrl+C를 한 번 보내고 복사되기를 기다린다. (보냈는지, 못 했으면 (알리는 함수, 글))."""
        before = self.sequence()        # 보내기 전의 순번
        how = self.send_copy()
        if how is None:
            return False, None
        if how != COPY_SENT:
            text = COPY_FAILURES.get(how, f"Ctrl+C를 보내지 못했습니다({how}).") + " (저장하지 않았습니다)"
            return False, (self._guide if how in COPY_GUIDES else self._fail, text)
        took = self.wait_copied(before)
        if took is None:
            return True, (self._guide, f"복사된 아이템이 없습니다. 아이템에 마우스를 올리고 {self.register_key}를 누르세요. "
                                       "(저장하지 않았습니다)")
        self.log(f"[등록] 게임에 Ctrl+C를 한 번 보냈습니다(복사까지 {took * 1000:.0f}ms).")
        return True, None

    def register(self, send=False):
        """send: 등록 키로 불렀다(게임에 Ctrl+C를 먼저 보낸다). 단추는 보내지 않는다."""
        self._drop_stale()
        if self.store.open_batch() is None:
            if not send:
                self._off()
                return FAIL
            if not self._take("start"):
                return self._ask("start", "새 묶음을 시작할까요?", in_map=bool(self.in_map()))
            bid = self._start_batch()
            result = self._register(send, f"묶음 {bid} 시작")       # '맞다'고 한 이 누름으로 평소의 등록
            self.sound(ON)
            return result
        if self._asked and self._asked["kind"] == "switch":
            asked = self._take("switch")
            if asked:       # 이 누름은 보내지도 읽지도 않는다. 시간이 지났으면 보통 등록으로 본다
                return self._switch_batch(asked["tablet"])
        return self._register(send)

    def _register(self, send, note=None):
        """게임에 Ctrl+C 한 번(send일 때), 클립보드 읽기 한 번. note: 알림에 붙일 글."""
        sent, problem = self._copy_from_game() if send else (False, None)
        if problem:
            self._take(None)                        # 묻던 것은 버린다
            tell, text = problem
            return tell(text)
        try:
            text = self.read_clipboard()            # 클립보드 읽기: 이 키 입력에 한 번
        except Exception as err:
            self._take(None)
            return self._fail(f"클립보드를 읽지 못했습니다({type(err).__name__}: {err}). 다시 누르세요.")
        if not (text or "").strip():
            # 가격 검색 오버레이(Alt+E 등)는 검색이 끝나면 클립보드를 비운다(사용자 PC에서 0.13초 뒤)
            self._take(None)
            how = "아이템에 마우스를 올리고 " if sent else "아이템에 Ctrl+C를 누른 뒤 바로 "
            return self._guide(f"클립보드가 비어 있습니다. {how}{self.register_key}를 누르세요. (저장하지 않았습니다)")
        from . import itemtext
        labels = self.item_labels
        item = itemtext.parse(text, labels)
        tablet = item is not None and item["kind"] == itemtext.TABLET
        key = itemtext.same_key(text, labels) if tablet else None
        confirmed = bool(self._take("same", key))   # 묻던 같은 서판에 대한 '맞다'인지(아니면 묻던 것을 버림)
        if item is None or item["kind"] not in (itemtext.WAYSTONE, itemtext.TABLET):
            if sent:
                return self._guide("경로석이나 서판이 아닙니다. (저장하지 않았습니다)")
            return self._guide("클립보드에 경로석이나 서판의 아이템 텍스트가 없습니다. 게임에서 아이템에 마우스를 올리고 "
                              "Ctrl+C를 누른 뒤 다시 누르세요. (저장하지 않았습니다)")
        text = itemtext.normalize(text)
        now = self.clock()
        if item["kind"] == itemtext.WAYSTONE:
            previous = self.store.pending_waystone()
            replaced = self.store.register_waystone(text, item, now)
            place = "다음에 시작하는 판" + (" (기다리던 경로석을 바꿈)" if replaced else "")
            self.log(f"[등록] 경로석 {itemtext.waystone_label(item)} → {place}")
            self.sound(WAYSTONE)
            self.on_event({"type": "registered", "kind": "waystone", "item": item, "replaced": replaced, "note": note,
                           "undo": {"kind": "waystone", "registered": self.store.pending_waystone(),
                                    "previous": previous}})
            self._changed()
            return WAYSTONE
        runs = self._recorded()
        if not runs:
            return self._add_tablet(text, key, item, confirmed, note)
        # 판이 있는 묶음에 서판: 다음 묶음의 첫 서판으로 본다(사용자 결정 2026-12-22)
        bid = self.store.open_batch()
        if self.in_map():
            return self._guide(f"맵 안에서는 묶음을 바꾸지 않습니다. 묶음 {bid}에 이미 판이 있어 서판을 더하지 않았습니다. "
                              "은신처에서 등록하면 새 묶음을 시작할지 묻습니다.")
        uncaptured = runs[-1]["status"] == "completed" and not runs[-1]["captures"]
        warning = " 마지막 판을 캡처하지 않아, 바꾸면 그 판은 통계에서 빠집니다." if uncaptured else ""
        more = self._more_to_capture()
        return self._ask("switch", f"지금 묶음({bid})을 끝내고 새 묶음을 시작할까요?{warning}", tablet=(text, key, item),
                         item=item, uncaptured=uncaptured, more=more)

    def _add_tablet(self, text, key, item, confirmed, note=None):
        """note: 묶음을 시작하거나 바꾸며 등록할 때 알림에 붙일 글."""
        from . import itemtext
        try:
            bid, count, tid = self.store.register_tablet(text, key, item, self.clock(), self.tablet_slots,
                                                         allow_same=confirmed)
        except SameTablet as err:
            return self._ask("same", f"{err} 한 장 더 등록할까요?", key, (text, key, item), item=item)
        except NoTarget as err:
            return self._guide(str(err))
        place = f"묶음 #{bid}" if bid else "다음 묶음"
        more = f" · {note}" if note else " · 같은 서판 한 장 더" if confirmed else ""
        full = f" · 서판 {count}장 등록 완료" if count >= self.tablet_slots else ""
        self.log(f"[등록] 서판 {itemtext.tablet_label(item)} ({count}/{self.tablet_slots}) → {place}{more}{full}")
        self.sound(TABLET)
        self.on_event({"type": "registered", "kind": "tablet", "item": item, "count": count,
                       "slots": self.tablet_slots, "note": note, "undo": {"kind": "tablet", "id": tid}})
        self._changed()
        return TABLET

    # ---- 오버레이의 단추 (클릭 1번 = 동작 1번. 화면·클립보드를 읽지 않는다)

    def keep_capture(self, cid):
        """"저장할까요?"의 [저장]. 이미 저장돼 있으므로 묻던 것만 닫는다. 화면을 읽지 않는다."""
        if cid == self._unconfirmed:
            self._unconfirmed = self._previous = None
            self.log(f"[캡처] #{cid} 저장했습니다.")
        self._changed()

    def discard_capture(self, cid):
        """"저장할까요?"의 [버리기]. 그 캡처를 지워 캡처하기 전으로 되돌린다(앞 캡처를 덮어쓴 것이면 앞 캡처로).
        화면을 읽지 않는다."""
        if cid != self._unconfirmed or not self._can_discard():
            self._guide("이미 저장된 캡처라 버리지 못했습니다(다음 판이 시작됐거나, 기록을 껐거나, 다시 캡처함).")
            self._changed()
            return FAIL
        previous, self._unconfirmed, self._previous = self._previous, None, None
        if previous:
            snapshot, png = previous
            try:
                write_atomic(os.path.join(self.image_dir, snapshot["captures"][0]["image"]), png)
            except OSError as err:
                self._fail(f"앞 캡처로 되돌리지 못해 새 캡처를 그대로 두었습니다: {err}")
                self._changed()
                return FAIL
            self.store.restore_capture(snapshot)
            self.log(f"[캡처] #{cid} 새로 찍은 것을 버리고 앞 캡처로 되돌렸습니다.")
        else:
            image = self.store.discard_capture(cid)
            try:
                os.remove(os.path.join(self.image_dir, image))
            except OSError as err:      # 남아도 기록에는 없다. 같은 이름으로 다시 찍으면 덮인다
                self.log(f"[캡처] 버린 이미지를 지우지 못했습니다: {err}")
            self.log(f"[캡처] #{cid} 버렸습니다. 이 판은 아직 캡처하지 않은 것으로 돌아갑니다.")
        back = previous and snapshot["captures"][0]
        self.sound(OFF)
        self.on_event({"type": "discarded", "id": cid, "taken_at": back["taken_at"] if back else None,     # 되돌아온 앞 캡처의 것
                       "occupied": back["occupied"] if back else None})
        self._changed()
        return OK

    def cancel_registration(self, undo):
        """등록 요약 창의 [취소]: 그 등록을 되돌린다."""
        if undo["kind"] == "tablet":
            done = self.store.remove_tablet(undo["id"])
        else:
            done = self.store.undo_waystone(undo["registered"], undo["previous"])
        if not done:
            return self._guide("되돌릴 수 없습니다(이미 판이 시작됐거나 묶음이 닫힘).")
        self.log("[취소] 방금 등록을 되돌렸습니다.")
        self.sound(OFF)
        self.on_event({"type": "cancelled", "kind": undo["kind"]})
        self._changed()
        return OK
