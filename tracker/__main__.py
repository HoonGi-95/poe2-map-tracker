"""사용법:
    python -m tracker watch            게임 로그를 따라가며, 기록이 켜져 있는 동안(묶음이 열려 있는 동안) 판을 기록
                                       기록 키(Ctrl+F3): 기록 켜기·끄기(묶음 열기·닫기)
                                       캡처 키(F3): 기록 중에만 동작. 등록 키(F4): 꺼져 있으면 묶음을 시작할지 묻는다
                                       게임 위에 작은 오버레이 창을 띄운다(--no-overlay로 끔)
    python -m tracker watch --replay   로그를 처음부터 다시 읽어, 기록이 켜져 있던 구간의 판을 다시 계산한 뒤 계속 따라감
    python -m tracker stats            분석하지 않은 캡처를 분석하고, 지금 시세로 통계 화면(데이터 폴더의 stats/)을 만들어 연다
    python -m tracker stats --reanalyze  저장된 캡처를 모두 다시 분석한다
    python -m tracker update-data      아이템 이름표·시세 항목·아이콘을 내려받아 갱신
    python -m tracker scan --image F   스크린샷 파일에서 인벤토리의 아이템을 알아본다

설정과 기록은 데이터 폴더(%LOCALAPPDATA%\\poe2-tracker, tracker/paths.py)에 둔다. 개발·시험용으로 환경 변수
POE2_TRACKER_DATA에 다른 폴더를 줄 수 있다.
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime

from . import datastate, masters, paths
from .mapnames import NameReader
from .parser import AreaEvent, LogParser, SceneEvent
from .runs import RunTracker, COMPLETED, ACTIVE, ABANDONED
from .store import Store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # 프로그램 폴더(config.json, web/, assets/)
LAST_AREA_BYTES = 1024 * 1024   # 켤 때 마지막 지역을 찾아 로그 끝에서 거꾸로 볼 크기
READ_CHUNK = 256 * 1024     # 로그를 한 번에 읽는 최대 크기. 메모리 사용량이 로그 크기와 무관해진다


def fmt(seconds):
    if seconds is None:
        return "-"
    m, s = divmod(int(seconds), 60)
    return f"{m}:{s:02d}"


def start_offset(path, replay):
    """어디서부터 읽을지 정한다.

    - --replay: 처음부터(기록 구간 안에 시작한 판만 다시 계산한다).
    - 그 밖에는 켤 때마다 파일 끝부터. 꺼져 있던 동안 쌓인 줄은 따라잡지 않는다(사용자 결정 2026-12-09:
      기록이 꺼져 있던 동안의 판은 기록하지 않는다. 열린 묶음을 이어 가도 그 사이의 판은 빠진다).
    """
    if replay:
        return 0
    try:
        return os.path.getsize(path)
    except OSError:
        return 0  # 로그가 아직 없다: 생기면 처음부터 읽는다


def last_area(path, end, parser, limit=LAST_AREA_BYTES):
    """로그의 end 앞 limit 바이트에서 마지막 지역 ID. 없으면 None. watch를 켤 때 한 번, 지금 은신처인지 알려고 읽는다."""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, end - limit))
            tail = f.read(min(end, limit))
    except OSError:
        return None
    for raw in reversed(tail.split(b"\n")):
        if b"Generating level" in raw:
            event = parser.parse(raw.decode("utf-8", errors="replace").rstrip("\r"))
            if isinstance(event, AreaEvent):
                return event.area
    return None


def follow(path, pos, chunk_size=READ_CHUNK):
    """pos부터 로그에 추가되는 줄을 (줄 목록, 그 줄들까지 읽은 위치)로 계속 내보낸다.

    밀린 분량이 많아도 chunk_size씩 끊어 읽어, 로그 전체를 메모리에 올리지 않는다.
    파일이 새로 만들어지면 처음부터 다시 읽는다. 전보다 작아졌거나 파일 번호(st_ino)가 바뀐 것으로 안다. 만든 시각은 쓰지
    않는다: Windows는 지우고 바로 같은 이름으로 만든 파일에 옛 파일의 만든 시각을 물려준다(docs/run-tracking.md).
    """
    buf, known = b"", 0
    while True:
        try:
            info = os.stat(path)
        except OSError:
            time.sleep(1)
            continue
        size = info.st_size
        # 파일 번호를 얻지 못하면 0이다. 그때는 크기로만 안다
        if size < pos or (known and info.st_ino and info.st_ino != known):
            pos, buf = 0, b""
        known = info.st_ino or known
        if size > pos:
            with open(path, "rb") as f:
                f.seek(pos)
                data = f.read(chunk_size)
            if not data:    # 크기를 잰 뒤 파일이 줄어든 경우
                time.sleep(0.5)
                continue
            pos += len(data)
            buf += data
            *lines, buf = buf.split(b"\n")
            if lines:
                # 줄 중간에서 끊긴 나머지(buf)는 읽지 않은 것으로 친다
                yield [raw.decode("utf-8", errors="replace") for raw in lines], pos - len(buf)
        else:
            time.sleep(0.5)


def db_path():
    return paths.path("db")


def image_dir():
    return paths.path("captures")


# 오버레이와 설정에서 쓰는 동작 이름 -> (config의 hotkeys 이름, 단축키 이름)
ACTION_KEYS = {
    "toggle": ("toggle_batch", "기록 켜기·끄기(묶음 시작·끝)"),
    "capture": ("capture", "캡처(판이 끝나고 인벤토리를 연 채로)"),
    "register": ("register", "서판·경로석 등록(게임에서 아이템에 마우스를 올리고)"),
}


WATCH_LOG = "watch.log"     # 데이터 폴더의 logs/ 안. 단축키 진단 줄(filelog.FileLog)


def current_keys(cfg):
    return {action: cfg["hotkeys"][name] for action, (name, _) in ACTION_KEYS.items()}


def start_helper(cfg, log, image=None, elevated=None, start=None):
    """관리자 권한 단축키 도우미를 띄운다(사용자 결정 2026-12-10, tracker/hotkey_helper.py). (Link 또는 None, 방식 글,
    알릴 글 또는 None). 이미 관리자 권한이거나 설정 hotkey_helper가 꺼져 있거나 시험용(image)이면 띄우지 않는다."""
    from . import hotkey_helper as hh
    if image:
        return None, "이 프로세스", None
    if (elevated or hh.is_elevated)():
        return None, "이 프로세스(관리자 권한)", None
    if not cfg.get("hotkey_helper", True):
        return None, "이 프로세스(일반 권한)", "단축키 도우미가 꺼져 있어 게임 안에서 F3·F4가 안 될 수 있습니다"
    link, why = (start or hh.Link.start)(ROOT, log=log)
    if link is None:
        return None, "이 프로세스(일반 권한)", f"{why}. 이 프로그램이 직접 단축키를 받습니다. 게임 안에서 F3·F4가 안 될 수 있습니다"
    return link, "관리자 권한 도우미", None


def start_hotkeys(cfg, image=None, in_map=lambda: False, recording=False, since=None, log=print,
                  on_event=None, screen_guard=None, on_front=None, on_fail=None, on_keys=None, on_warn=None,
                  helper=start_helper):
    """기록 키, 캡처 키, 등록 키를 등록하고 단축키 스레드를 띄운다. 인식 모듈은 불러오지 않는다. (HotkeyLoop, Actions).
    캡처 키는 기록 중일 때만, 모든 키는 게임 창이 맨 앞일 때만 Windows에 등록한다(game_window_class).
    image: 화면 대신 이 스크린샷 파일에서 같은 영역을 잘라 쓴다(시험용). 그때도 키를 누를 때만 읽는다."""
    from . import capture, clipboard
    from .actions import Actions
    from .confirm import Confirm
    from .filelog import FileLog
    from .grid import Grid
    from .hotkeys import HotkeyLoop

    g = cfg["inventory_grid"]
    grid = Grid(g["x"], g["y"], g["pitch"], g["cols"], g["rows"])

    if image:
        def grab(grid):
            from .png import read_png
            width, height, rows = read_png(image)
            left, top, w, h = capture.region_for(grid, (0, 0, width, height))
            return [r[4 * left:4 * (left + w)] for r in rows[top:top + h]], capture.local_grid(grid, left, top)
    else:
        grab = capture.grab_grid

    keys = cfg["hotkeys"]
    # 단축키 진단 줄(등록 상태가 바뀔 때, 받은 키, 등록 실패)과 키·단추로 한 일의 결과를 파일에도 남긴다.
    # 줄이 생길 때만 쓴다(docs/overlay.md "단축키가 안 먹을 때")
    diag = FileLog(os.path.join(paths.path("logs"), WATCH_LOG))
    screen_log = log

    def log(text):
        screen_log(text)
        diag.write(text)
    game_class = cfg.get("game_window_class") or None
    link, how, note = helper(cfg, log, image)
    diag.write(f"--- watch 시작 · 게임 창 class {game_class or '(따지지 않음)'} · 키: "
               + ", ".join(f"{keys[ACTION_KEYS[a][0]]}" for a in ("toggle", "capture", "register"))
               + (" · 기록 중" if recording else " · 기록 꺼짐") + f" · 등록: {how}")
    warn = on_warn or (lambda text: None)
    if note:
        # 설정 키 이름은 콘솔과 watch.log에만 적고, 오버레이의 경고에는 넣지 않는다
        log(f"[단축키] {note}" + ("" if cfg.get("hotkey_helper", True) else " (설정 hotkey_helper)"))
        warn(note)
    actions = Actions(lambda: Store(db_path(), cfg["league"]), grid, grab, image_dir(),
                      cfg["match"]["empty_below"], read_clipboard=clipboard.read_text,
                      item_labels=cfg["item_text"], tablet_slots=cfg["tablet_slots"],
                      confirm=Confirm(cfg["tablet_confirm_seconds"]), register_key=keys["register"],
                      toggle_key=keys["toggle_batch"], capture_key=keys["capture"], in_map=in_map, since=since,
                      log=log, on_event=on_event, screen_guard=screen_guard,
                      sequence=clipboard.sequence, wait_copied=clipboard.wait_copied,
                      masters=masters.choices(cfg))
    # 키를 더할 때는 ACTION_KEYS와 여기에 한 줄을 더한다. 넷째 값 "recording"은 기록 중에만 등록하는 키
    handlers = {"toggle": (actions.toggle_recording, None), "capture": (actions.capture, "recording"),
                "register": (lambda: actions.register(send=True), None)}      # 꺼져 있으면 새 묶음을 시작할지 묻는다
    bindings = [(ACTION_KEYS[a][1], keys[ACTION_KEYS[a][0]], fn, group) for a, (fn, group) in handlers.items()]
    # actions.status()는 여기서 부르지 않는다: Actions의 DB 연결은 단축키 스레드에서 처음 연다
    loop = HotkeyLoop(bindings, log=log, on_start=None if image else capture.use_physical_pixels,
                      groups_on={"recording"} if recording else (), game_class=game_class,
                      on_front=on_front, on_fail=on_fail, on_keys=on_keys)
    if link is not None:
        loop.attach(link, on_lost=warn)
    # 등록 키가 게임에 Ctrl+C를 보낸다(사용자 결정 2026-12-22). 시험용(image)이면 보내지 않는다
    from .hotkey_helper import is_elevated
    loop.copy_on = bool(cfg.get("register_sends_copy", True)) and not image
    loop.local_copy = link is None and is_elevated()
    loop.copy_name = ACTION_KEYS["register"][1]
    actions.send_copy = lambda: loop.send_copy()
    if loop.copy_on and not (game_class and (link is not None or loop.local_copy)):
        log(f"[등록] 이 방식으로는 게임에 Ctrl+C를 대신 보내지 못합니다. 아이템에 Ctrl+C를 누른 뒤 {keys['register']}를 누르세요.")
    loop.start()
    actions.listeners.append(lambda state: loop.set_group("recording", state["recording"]))
    for name, spec, _, group in loop.bindings:
        when = " (등록 못 함)" if name in loop.failed else " (기록 중에만)" if group else ""
        print(f"  {name} 키: {spec}{when}")
    if game_class:
        print(f"  단축키와 오버레이는 게임 창(class {game_class})이 맨 앞일 때만 동작합니다.")
    if image:
        print(f"  (시험용: 캡처 키를 누르면 화면 대신 {image} 를 읽습니다)")
    return loop, actions


class LogFollower:
    """로그를 따라가며 판을 기록한다. run()을 부른 스레드에서 DB를 연다(오버레이를 쓰면 따로 스레드)."""

    def __init__(self, cfg, replay):
        self.cfg = cfg
        self.replay = replay
        self.store = None
        self.changed = False
        self.tracker = RunTracker(
            cfg["map_area_prefixes"], cfg["home_area_prefixes"],
            cfg["death_window_seconds"], self.on_change, self.on_new,
            cfg.get("excluded_area_prefixes", ()),
        )
        self.parser = LogParser(cfg["death_patterns"], cfg.get("character_name"))
        # 지금 경로석 맵 안인지(사용자 결정 2026-12-10: 경로석으로 들어가는 인스턴스 밖은 모두 맵 밖. 2026-12-23: 판이 이어지는
        # 동안 들른 하위 지역은 그 인스턴스 안이라 맵 안).
        # 판 판정(RunTracker)과 같은 설정(map_area_prefixes, excluded_area_prefixes)으로 맵을 알아본다.
        self.maps = tuple(cfg["map_area_prefixes"])
        self.excluded = tuple(cfg.get("excluded_area_prefixes", ()))
        self.area_known = False     # watch를 켠 뒤 지금 쓰인 지역 줄을 봤는지(그 전에는 자동 받기가 기다린다)
        self.in_waystone_map = False    # 경로석 맵이나 그 하위 지역 안인지(--replay로 다시 읽은 줄도 반영)
        self.names = NameReader()   # 지역 줄 다음의 이름 줄로 맵 이름을 안다
        self.masters = masters.choices(cfg)
        self.since = datetime.now().replace(microsecond=0)  # 켠 시각. 이 뒤에 시작한 판에만 지금 대가를 적는다
        self.homes = tuple(cfg["home_area_prefixes"])
        self.at_home = None         # 마지막 지역이 은신처인지. 모르면 None(위쪽 띠를 숨긴다)
        self.towns = tuple(s.lower() for s in cfg.get("town_area_suffixes", ()))
        self.campaign = tuple(cfg.get("campaign_area_prefixes", ()))
        self.on_uncounted = None    # 등록한 경로석이 기다리는데 판으로 세지 않는 지역에 들어갔을 때 부를 것(글). 읽는 스레드에서
        self.uncounted = set()      # 이미 알린 지역 ID
        self.began_in_map = False   # 켤 때 로그의 마지막 지역이 경로석 맵이었는지(업데이트를 거절하는 데만 쓴다)
        self.away = None            # 마지막 판이 끝난 뒤(판이 없어도) 들어간 판이 아닌 지역의 이름. 판이 시작되거나 이어지면 None
        self.on_out = None          # 맵 밖 지역에 들어갈 때 부를 것(읽는 스레드에서). 기다리는 일이 있을 때만 둔다

    def feed_lines(self, lines, live=True):
        """읽은 줄을 판 계산에 넣는다. live: 지금 쓰인 줄인지(--replay로 다시 읽는 지난 줄이 아닌지).
        지금 있는 곳(in_waystone_map, [통계] 거절에 씀)은 다시 읽은 줄로도 갱신한다. 로그 끝의 지역이 지금 위치다.
        자동 받기의 '처음으로 맵 밖'(area_known, on_out)은 지금 쓰인 줄로만 정한다."""
        for line in lines:
            event = self.parser.parse(line)
            if isinstance(event, SceneEvent):       # 판 계산에는 넣지 않는다(판의 시각이 바뀌지 않게)
                self.learn(self.names.scene(event.name))
            elif event:
                self.tracker.feed(event)
                if isinstance(event, AreaEvent):
                    is_map = event.area.startswith(self.maps) and not event.area.startswith(self.excluded)
                    self.in_waystone_map = is_map or self.inside_run(event.area)
                    self.at_home = event.area.startswith(self.homes)
                    self.names.enter(event.area if is_map else None)
                    self.note_away(event.area, live)
                    if live:
                        self.check_uncounted(event)
                        self.area_known = True
                        if not self.in_waystone_map and self.on_out:
                            self.on_out()

    def is_town(self, area):
        """마을인지(설정 town_area_suffixes). 대소문자를 가리지 않는다: 액트 마을은 G3_town, 엔드게임 마을은 G_Endgame_Town이다."""
        return area.lower().endswith(self.towns)

    def inside_run(self, area):
        """판이 이어지는 동안 들어간 하위 지역인지(대탐험 섬의 우두머리 방 등). 은신처로 돌아오기 전이라 맵 안과 같이 다룬다.
        마을과 캠페인 지역은 판이 끝나는 줄 없이 와도(다른 캐릭터로 접속) 하위 지역이 아니다."""
        return self.tracker.in_map and not self.is_town(area) and not area.startswith(self.homes + self.campaign)

    def note_away(self, area, live):
        """판으로 세지 않는 지역에 다녀왔는지 적어 둔다. 그 뒤의 캡처는 다른 곳의 전리품일 수 있어 앞 판의 캡처를 덮어쓰지
        않는다(Actions.capture). 메모리에만 두고, 지금 쓰인 줄로만 정한다. 은신처와 마을은 다녀온 것으로 치지 않는다."""
        if self.in_waystone_map or self.tracker.in_map:
            self.away = None
        elif live and not area.startswith(self.homes) and not self.is_town(area):
            self.away = self.label(area)

    def check_uncounted(self, event):
        """기록 중에 다음 판을 기다리는 경로석이 있는데 판으로 세지 않는 지역에 들어갔으면 지역마다 한 번 알린다.
        조용히 넘어가면 경로석이 엉뚱한 판에 붙고 캡처가 앞 판을 덮는다(2026-12-23, 대탐험 섬). 은신처, 마을, 일부러 뺀
        지역(excluded_area_prefixes), 판이 이어지는 하위 지역에서는 알리지 않는다."""
        area = event.area
        if (self.in_waystone_map or self.tracker.in_map or area in self.uncounted or area.startswith(self.homes)
                or area.startswith(self.excluded) or self.is_town(area)):
            return
        if self.store.open_batch() is None or self.store.pending_waystone() is None:
            return
        self.uncounted.add(area)
        text = (f"이 지역({self.label(area)})은 판으로 세지 않습니다. 등록한 경로석은 그대로 남아 있습니다.")
        if self.on_uncounted:
            self.on_uncounted(text, f"지역 ID {area} · Lv{event.level}")

    def label(self, area):
        return self.store.area_name(area) or area

    def learn(self, found):
        """found: (지역 ID, 이름) 또는 None. 처음 본 이름일 때만 DB에 쓰고 오버레이를 다시 그리게 한다."""
        if found and self.store.learn_area_name(*found):
            self.changed = True
            print(f"[맵 이름] {found[0]} = {found[1]}")

    def out_of_map(self):
        """맵 밖임을 로그로 알고 있는지: 켠 뒤 지역 줄을 봤고, 경로석 맵 안(판이 이어지는 하위 지역 포함)이 아니다
        (은신처, 마을, 캠페인 지역, 판 없이 들어간 모르는 지역 모두 맵 밖)."""
        return self.area_known and not self.in_waystone_map

    def on_new(self, run):
        self.changed = True
        # 대가: 지금 시작한 판에만 적는다. --replay로 다시 읽는 지난 판은 그때의 대가를 알 수 없으므로 모름으로 둔다
        master = masters.current(self.store, self.masters) if run.started_at >= self.since else None
        waystone = self.store.insert(run, master)
        if run.batch_id is None:
            why = "기록 꺼짐" if self.store.open_batch() is None else "기록을 켜기 전에 시작한 판"
            print(f"[시작] {self.label(run.area)} (Lv{run.level}) · 기록 안 함({why})")
            return
        if run.started_at >= self.since:
            # 판을 넣는 사이에 오버레이(다른 스레드)에서 대가를 바꿨으면 그 값으로. set_master는 지금 대가를 먼저 쓰므로
            # 여기서 못 본 변경은 그쪽이 이 판을 찾아 고친다
            now = masters.current(self.store, self.masters)
            if now != master and self.store.active_run() == run.id:
                master = now
                self.store.set_run_master(run.id, master)
        note = ""
        if waystone:
            from .itemtext import waystone_label
            note = f" · 경로석 {waystone_label(waystone)}"
        if master:
            note += f" · 대가 {masters.name_of(self.masters, master)}"
        print(f"[시작] {self.label(run.area)} (Lv{run.level}) · 묶음 #{run.batch_id}{note}")

    def on_change(self, run):
        if run.id is None:      # 기록하지 않는 판
            return
        self.changed = True
        self.store.update(run)
        if run.id is None:      # 기록을 끈 뒤의 이벤트라 떼어 냄
            return
        if run.status == COMPLETED and run.died:
            print(f"[사망] {self.label(run.area)} · {fmt(run.seconds)} · 주운 것이 있으면 캡처 키로 기록. 같은 맵에 다시 들어가면 이어집니다")
        elif run.status == COMPLETED:
            print(f"[완료] {self.label(run.area)} · {fmt(run.seconds)} · 사망 {run.deaths}회 · 보상은 캡처 키로 기록")
        elif run.status == ABANDONED:
            print(f"[중단] {self.label(run.area)} · 통계 제외")
        elif run.status == ACTIVE and run.seconds > 0:
            print(f"[재입장] {self.label(run.area)} · 누적 {fmt(run.seconds)}")

    def run(self, publish=None):
        """로그를 계속 따라간다. publish(): 판이나 맵 안인지가 바뀌었을 때 부른다(읽은 묶음마다 많아야 한 번)."""
        self.store = Store(db_path(), self.cfg["league"])
        path = self.cfg["log_path"]
        # 로그는 늘 읽는다(맵 안인지 알아야 하므로). 기록이 꺼져 있으면 판을 저장하지 않을 뿐이다.
        # 처음부터 읽는 것은 --replay뿐이고, 그 밖에는 켤 때의 로그 끝부터 읽는다(꺼져 있던 동안은 따라잡지 않음).
        start = start_offset(path, self.replay)
        try:
            live_from = os.path.getsize(path)   # 켤 때의 끝. --replay로 그 앞을 다시 읽는 줄은 '지난 줄'이다
        except OSError:
            live_from = 0
        live, last = start >= live_from, start
        if not self.replay:
            area = last_area(path, start, self.parser)
            if area:        # 켠 직후 은신처에 있는 흔한 경우. 판 계산과 '맵 밖을 안다'(area_known)에는 쓰지 않는다
                self.at_home = area.startswith(self.homes)
                self.began_in_map = area.startswith(self.maps) and not area.startswith(self.excluded)
                if publish:
                    publish()
        for lines, pos in follow(path, start):
            if pos < last:      # 로그 파일이 새로 만들어졌다(follow가 처음부터 다시 읽음): 이제부터는 모두 지금 줄
                live = True
            last = pos
            was = self.tracker.in_map, self.at_home
            self.feed_lines(lines, live=live or pos > live_from)
            live = live or pos >= live_from
            if publish and (self.changed or (self.tracker.in_map, self.at_home) != was):
                self.changed = False
                publish()


def start_update_check(cfg, found):
    """watch를 켤 때 한 번 새 버전을 확인한다(사용자 결정 2026-12-24, docs/distribution.md). 요청은 따로 띄운 프로세스가 하고
    (https 모듈을 watch에 불러오지 않게) 스레드 하나가 그 끝을 막혀서 기다린다. 실패하면 조용히 넘어가고 다시 하지 않는다.
    found(정보): 새 버전이 있을 때 기다리는 스레드에서 부른다."""
    import subprocess
    import threading
    from .menu import CREATE_NO_WINDOW, command
    if not cfg.get("update_check", True):
        return

    def run():
        try:
            out = subprocess.run(command("check-update"), cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                                 creationflags=CREATE_NO_WINDOW, timeout=30).stdout
            for line in out.decode("utf-8", errors="replace").splitlines():
                if line.startswith("[새 버전] "):
                    found(json.loads(line.partition("] ")[2]))
        except (OSError, ValueError, subprocess.SubprocessError) as err:
            print(f"  [업데이트] 새 버전을 확인하지 못했습니다: {err}")
    threading.Thread(target=run, name="update-check", daemon=True).start()


def update_result():
    """지난 업데이트의 결과를 알릴 이벤트(한 번만) 또는 None. 업데이트한 적이 없으면 폴더가 없어 아무것도 불러오지 않는다."""
    import threading
    work = paths.path("update")
    if not os.path.isdir(work):
        return None
    from . import selfupdate
    result = selfupdate.take_result(work)
    listing, last = paths.path("update_old"), str(result.get("old")) if result else None
    done = result is not None and result.get("state") == "done"
    older = done and bool(selfupdate.older(listing, last))

    def clean():
        selfupdate.clean_up(work)
        if older:
            selfupdate.remove_older(listing, last)
    threading.Thread(target=clean, name="update-clean", daemon=True).start()
    if result is None:
        return None
    return {"type": "menu", "name": "app_update", "state": "result_" + str(result.get("state")), "version": str(result.get("version")),
            "text": result.get("text"), "old": os.path.basename(last), "older": older, "origin": result.get("origin")}


def in_map_now(follower, cfg):
    """업데이트를 거절할 맵 안인지: 진행 중인 판, 경로석 맵, 또는 켤 때 로그 끝이 맵이고 게임이 켜져 있음."""
    if follower.tracker.in_map or follower.in_waystone_map:
        return True
    if not follower.began_in_map or follower.area_known:
        return False
    from .reminder import game_rect
    return game_rect(cfg.get("game_window_class")) is not None


UPDATE_IN_MAP = "맵 안입니다. 은신처로 돌아온 뒤 누르세요."
UPDATE_WINDOWS = "통계 만들기, 설정 창, 아이템 데이터 받기 가운데 하나가 돌고 있습니다. 끝난 뒤 누르세요."


def make_updater(info, cfg, follower, post, tell, status, running, quit, changed):
    """새 버전을 찾았을 때만 부른다. running(): 이 프로그램 폴더에서 띄운 다른 명령이 도는지."""
    from . import selfupdate
    return selfupdate.Updater(
        info, cfg, ROOT, paths.path("update"), os.path.join(paths.path("logs"), "update.log"), post, tell, status,
        lambda: UPDATE_IN_MAP if in_map_now(follower, cfg) else UPDATE_WINDOWS if running() else None,
        stop_edit_server, quit, changed)


def already_running(cfg, ask=None, request=None):
    """같은 데이터 폴더의 watch가 이미 켜져 있을 때(실행 파일을 한 번 더 더블클릭 등): 새로 켜지 않고 "이미 켜져
    있습니다. [끝내기] [그대로 두기]"를 묻는다. [끝내기]면 켜져 있는 watch에 끝내기를 부탁한다(instance.py).
    끝내면 잃는 것(맵 안의 판 등)은 기록(DB)을 읽기만 해서 같이 보인다(overlay_view.quit_question)."""
    import sqlite3
    from . import instance
    from .overlay_view import quit_question
    status = None
    try:
        store = Store(db_path(), cfg["league"])
        try:
            status = instance.saved_status(store)
        finally:
            store.db.close()
    except (sqlite3.Error, OSError) as err:
        print(f"  기록을 읽지 못했습니다: {err}")
    lines = instance.dialog_lines(status, quit_question(status))
    for line in lines:
        print(line)
    try:
        choice = (ask or instance.ask)(lines)
    except Exception as err:    # tkinter가 없거나 창을 띄우지 못함: 콘솔이면 Ctrl+C로 끈다
        print(f"  창을 띄우지 못했습니다: {err}. 켜져 있는 프로그램은 그대로 둡니다.")
        return
    if choice != "quit":
        print("켜져 있는 프로그램을 그대로 둡니다.")
        return
    if (request or instance.request_quit)(paths.data_dir()):
        print("켜져 있는 프로그램에 끝내라고 알렸습니다.")
    else:
        print("켜져 있는 프로그램을 찾지 못했습니다(이미 꺼졌을 수 있습니다).")


def watch(cfg, replay, image=None, overlay=True):
    from . import instance
    inst = instance.claim(paths.data_dir())     # 같은 데이터 폴더에 watch는 하나만(같은 판을 두 번 저장하지 않게)
    if inst is None:
        already_running(cfg)
        return
    try:
        return _watch(cfg, replay, image, overlay, inst)
    finally:
        try:
            close_stats()   # 끝내는 길이 무엇이든(트레이, 오버레이, 다시 켜서, 업데이트, Ctrl+C, 오류) 여기를 한 번 지난다
        finally:
            inst.close()    # 끝내기를 기다리는 스레드를 깨워 끝내고 뮤텍스를 놓는다(프로세스가 끝나면 어차피 놓인다)


def _watch(cfg, replay, image, overlay, inst):
    path = cfg["log_path"]
    print(f"로그 감시 중: {path}  (Ctrl+C 또는 오버레이의 [더 보기] → [프로그램 끝내기], 트레이 아이콘의 [끝내기]로 종료) · 리그 {cfg['league']}")
    print(f"  설정과 기록: {paths.data_dir()}")
    for notice in cfg.get("_notices", ()):
        print(f"  [설정] {notice}")
    toggle = cfg["hotkeys"]["toggle_batch"]
    store = Store(db_path(), cfg["league"])
    if not replay:
        # 꺼져 있던 동안의 로그는 읽지 않는다(그 사이의 판은 기록하지 않음). 그래서 그때 맵 안이던 판은 끝을 모른다
        lost = store.abandon_unfinished()
        if lost:
            print(f"  프로그램이 꺼질 때 맵 안이던 판 {lost}개는 끝을 알 수 없어 통계에서 뺐습니다.")
    bid = store.open_batch()
    choices = masters.choices(cfg)
    master_text = masters.name_of(choices, masters.current(store, choices), masters.UNSET)
    store.db.close()        # 로그를 읽는 쪽과 단축키 쪽이 각자 연다
    print(f"  대가: {master_text} (판에 적힘. 바꾸기는 펼친 오버레이의 대가 줄)")
    if bid:
        print(f"  묶음 {bid}이 열려 있습니다. 기록 중입니다(꺼져 있던 동안의 판은 빠짐). 끝내려면 {toggle}")
    else:
        print(f"  기록 꺼짐. 맵핑을 시작할 때 {toggle}, 또는 서판·경로석에 마우스를 올리고 "
              f"{cfg['hotkeys']['register']}를 두 번 누르세요(묶음 시작). 끝나면 {toggle}을 한 번 더.")
    if not os.path.isfile(path):
        print("  이 위치에 로그 파일이 아직 없습니다. 게임을 켜면 생기고, 생기면 읽기 시작합니다.")
        print("  게임이 켜져 있는데도 기록되지 않으면 경로가 다른 것입니다. 오버레이의 [설정](또는 python -m tracker setup)"
              "으로 고치세요.")
    from .actions import now_text
    follower = LogFollower(cfg, replay)
    since = None if replay else now_text()
    in_map = lambda: follower.tracker.in_map

    def on_front(front):
        pass        # 콘솔에는 단축키 스레드가 "[단축키] 등록된 키: …" 줄로 남긴다(게임 앞·뒤가 바뀔 때마다)

    if overlay and cfg.get("overlay", {}).get("enabled", True):
        try:
            import tkinter  # noqa: F401
        except ImportError:
            print("  tkinter가 없어 오버레이 없이 실행합니다.")
        else:
            return watch_with_overlay(cfg, follower, image, bid is not None, since, in_map, on_front, inst)
    reason = datastate.missing(paths.path("gamedata"), cfg)
    if reason:      # 오버레이 없이는 자동으로 받지 않는다(진행을 보일 곳이 없다)
        print(f"  [아이템 데이터] {reason}. 오버레이를 켜고 watch를 다시 켜면 받습니다(또는 python -m tracker update-data).")
    loop, actions = start_hotkeys(cfg, image, in_map, recording=bid is not None, since=since, on_front=on_front)
    actions.away = lambda: follower.away
    follower.on_uncounted = lambda text, ids: loop.call(lambda: actions.area_notice(text, ids), "판이 아닌 지역")

    def quit_requested():
        # 다시 켠 프로그램에서 [끝내기]: Ctrl+C와 같은 길(로그 읽기 스레드인 메인 스레드에 KeyboardInterrupt).
        # 로그를 기다리는 sleep이 끝난 뒤(1초 안) 들어간다
        import _thread
        print("[끝내기] 다시 켠 프로그램에서 [끝내기]를 눌러 끝냅니다.")
        _thread.interrupt_main()
    inst.listen(quit_requested)

    def quit_from_tray():
        import _thread
        print(TRAY_QUIT)
        _thread.interrupt_main()
    from . import tray
    icon = tray.Tray(tray.stats_opener(ROOT, paths.path("logs"), lambda: follower.in_waystone_map, lambda ev: icon.event(ev)),
                     quit_from_tray, tray.status_reader(loop, actions), recording=bid is not None)
    ctx = {}

    def update_quit():
        import _thread
        print(UPDATE_QUIT)
        _thread.interrupt_main()

    def tell_update(ev, origin="tray"):
        print(f"  [업데이트] {' '.join(tray.view.menu_popup(ev, 0).lines)}")
        icon.event(ev)

    def update_found(info):
        updater = make_updater(info, cfg, follower, lambda fn, *args: fn(*args), tell_update,
                               lambda: icon.status() or icon.last, icon.on_stats.running, update_quit,
                               lambda: icon.set_update(updater.offer, on_update))
        on_update = lambda agreed: updater.click("tray", agreed)
        print(f"  [업데이트] 새 버전이 있습니다({info['version']}). 트레이 아이콘의 메뉴에서 업데이트할 수 있습니다.")
        ctx["updater"] = updater
        icon.set_update(updater.offer, on_update)
    try:
        icon.start()
        actions.listeners.append(icon.set_status)
        last = update_result()
        if last:
            icon.update_asked = True
            tell_update(last)
        if not image:
            start_update_check(cfg, update_found)
        follower.run()
    except KeyboardInterrupt:
        pass
    finally:
        icon.stop()
        loop.stop()
        if "updater" in ctx:
            ctx["updater"].release(loop.helper_gone)


def watch_with_overlay(cfg, follower, image, recording, since, in_map, on_front, inst=None):
    """오버레이를 띄운다. tkinter는 메인 스레드, 로그 읽기와 단축키는 각자의 스레드에서 돈다.
    inst: instance.claim의 표. 다시 켠 프로그램이 끝내기를 부탁하면 [끝내기]와 같이 끝낸다."""
    import ctypes
    import threading
    import tkinter as tk
    from ctypes import wintypes
    from . import capture, settings
    from . import overlay as ui

    if not image:
        capture.use_physical_pixels()       # 창 위치와 캡처 영역을 같은 실제 픽셀로 비교하려고
    ctx = {}

    def save(changes):
        settings.save(None, changes)
        cfg["overlay"].update(changes.get("overlay", {}))      # 설정 창이 끝난 뒤 '바뀐 것'을 지금 값과 견주게

    def on_hotkey_thread(fn, name):
        return lambda *args: ctx["loop"].call(lambda: fn(*args), name)

    def change_key(action, spec):
        name, binding = ACTION_KEYS[action]
        save({"hotkeys": {name: spec}})
        cfg["hotkeys"][name] = spec
        loop, actions = ctx["loop"], ctx["actions"]

        def apply():
            loop.rebind(binding, spec)
            actions.set_keys(**{action: spec})
            actions.publish()
        loop.call(apply, "키 바꾸기")
        view.set_keys(current_keys(cfg))
        view.notice(f"{dict(ui.ACTIONS)[action]} 키를 {spec}(으)로 바꿨습니다.")
        print(f"  [단축키] {binding} 키를 {spec}(으)로 바꿨습니다(데이터 폴더의 settings.json에 저장).")

    def trial_register(spec, done):
        # 단축키 스레드에서, 앞서 맡긴 suspend(우리 키 해제) 다음에 시험한다. 결과는 Bridge로 메인 스레드에 돌려준다
        def check():
            bridge.post(done, ctx["loop"].can_register(spec))     # 도우미가 있으면 도우미에서 해 본다
        ctx["loop"].call(check, "키 시험 등록")

    commands = {
        "toggle": lambda: ctx["loop"].call(ctx["actions"].toggle_recording, "기록 단추"),
        "master": lambda mid: ctx["loop"].call(lambda: ctx["actions"].set_master(mid), "대가 단추"),
        "capture": lambda: ctx["loop"].call(ctx["actions"].capture, "캡처 단추"),
        "register": lambda: ctx["loop"].call(ctx["actions"].register, "등록 단추"),
        "capture_icon": lambda: ctx["loop"].call(ctx["actions"].capture_from_icon, "아이콘 오른쪽 클릭 캡처"),
        "ask_capture": lambda on: ctx["loop"].call(lambda: setattr(ctx["actions"], "ask_capture", on), "저장 확인 설정"),
        "keep_capture": lambda cid: ctx["loop"].call(lambda: ctx["actions"].keep_capture(cid), "저장 단추"),
        "discard_capture": lambda cid: ctx["loop"].call(lambda: ctx["actions"].discard_capture(cid), "버리기 단추"),
        "cancel": lambda undo: ctx["loop"].call(lambda: ctx["actions"].cancel_registration(undo), "취소 단추"),
        "yes": lambda: ctx["loop"].call(ctx["actions"].accept, "예 단추"),
        "no": lambda: ctx["loop"].call(ctx["actions"].decline, "아니오 단추"),
        "suspend": lambda on: ctx["loop"].call(lambda: ctx["loop"].suspend(on), "키 쉬기"),
    }
    commands.update(stats=lambda: menu("stats"), settings=lambda: menu("settings"))     # [통계]·[설정], 아래 menu
    commands["glyphs"] = lambda: menu("glyphs")     # [숫자 알려 주기]: 숫자를 익히지 않아 값을 못 낼 때만 보인다
    commands["grid"] = lambda: pick_cells()     # [보상 칸 정하기], 아래 pick_cells
    commands["app_update"] = lambda agreed: ctx["updater"].click("overlay", agreed)     # 새 버전이 있을 때만 보인다

    def copy_regex(text):       # 메인 스레드, 누른 그 한 번에 쓰기 한 번
        from .clipboard import write_text
        write_text(text, view.hwnd)

    def read_regexes():         # [정규식]을 펼칠 때 한 번
        from .regexes import read
        return read(paths.path("regexes"))
    commands.update(regexes=read_regexes, copy_regex=copy_regex)

    def quit_watch(why="[끝내기] 오버레이에서 [끝내기]를 눌러 끝냅니다."):
        # Ctrl+C와 같은 길: 메인 루프를 멈추면 아래 finally가 단축키(도우미 포함)를 정리한다
        print(why)
        root.quit()
    commands["quit"] = quit_watch

    def banner_area():
        # 캡처 알림 띠를 둘 곳(메인 스레드, 띠를 띄울 때만): 게임 창의 자리와 비킬 칸. 화면은 읽지 않는다
        from .reminder import game_rect
        return game_rect(cfg.get("game_window_class")), region_of(ctx["actions"].grid)
    defaults = settings.defaults(ROOT)["hotkeys"]
    root = tk.Tk()
    root.title("poe2-tracker")
    view = ui.Overlay(root, cfg["overlay"], current_keys(cfg), commands, save, change_key=change_key,
                      trial_register=trial_register,
                      defaults={a: defaults[n] for a, (n, _) in ACTION_KEYS.items()},
                      reserved=cfg.get("hotkey_reserved", {}), reminder_runs=cfg.get("batch_reminder_runs", 10),
                      bounds=capture.screen_bounds(), front=not cfg.get("game_window_class"),
                      banner_area=banner_area)
    bridge = ui.Bridge(root)

    def log(text):
        print(text)
        shown = ui.view.user_notice(text)       # 단축키 진단처럼 개발자가 보는 줄은 콘솔과 watch.log에만
        if shown:
            bridge.post(view.notice, shown)

    def front(value):
        on_front(value)
        bridge.post(view.set_front, value)

    def region_of(grid):
        try:
            return capture.region_for(grid, capture.screen_bounds())
        except capture.CaptureError:
            return None

    guard = None if image else ui.capture_guard(view, bridge, region_of)

    action_of = {binding: action for action, (_, binding) in ACTION_KEYS.items()}

    def on_keys(results):
        # 키마다 등록됨/쉬는 중/실패를 오버레이에 보인다. 실패는 고칠 때까지 계속 보인다
        bridge.post(view.set_key_states, {action_of[name]: (spec, ok) for name, (spec, ok, _) in results.items()
                                          if name in action_of})

    from .capturevalue import STATS, UPDATING, Valuer
    valuer = Valuer(ROOT, lambda key, value: bridge.post(view.set_value, key, value), log=log)

    def on_event(ev):
        # 캡처를 저장한 직후(단축키 스레드): 그 판의 가치를 따로 도는 짧은 프로세스가 알아본다. 저장된 그림만 읽는다
        value = (ev["type"] in ("captured", "discarded") and ev["taken_at"] and ev["occupied"]
                 and cfg["overlay"].get("capture_value", True))
        bridge.post(view.event, dict(ev, valuing=bool(value)))
        if value:
            valuer.start(ev["id"], ev["taken_at"])

    loop, actions = start_hotkeys(cfg, image, in_map, recording=recording, since=since, log=log,
                                  on_event=on_event, screen_guard=guard,
                                  on_front=front, on_keys=on_keys,
                                  on_warn=lambda text: bridge.post(view.notice, text, "warn"))
    actions.ask_capture = bool(cfg["overlay"].get("capture_confirm", True))     # 물을 곳은 오버레이뿐이다
    ctx.update(loop=loop, actions=actions)

    def grid_problem():
        # 캡처를 누를 때만 본다. 칸을 정한 PC에서는 설정 파일을 한 번 읽는 것뿐이고, 정한 것을 본 뒤에는 읽지 않는다
        from .reminder import game_rect
        if not ctx.get("grid_set"):
            ctx["grid_set"] = settings.grid_is_set()
        return settings.grid_problem(ctx["grid_set"], None if ctx["grid_set"] else game_rect(cfg.get("game_window_class")),
                                     cfg["inventory_grid_screen"])
    if not image:
        actions.grid_problem = grid_problem
    actions.listeners.append(lambda state: bridge.post(view.set_status, state))
    actions.listeners.append(lambda state: valuer.stop() if state["in_map"] or follower.in_waystone_map else None)
    follower.on_uncounted = lambda text, ids: loop.call(lambda: actions.area_notice(text, ids), "판이 아닌 지역")
    actions.at_home = lambda: follower.at_home
    actions.away = lambda: follower.away
    loop.call(actions.publish, "처음 상태")
    reader = threading.Thread(target=follower.run, args=(lambda: loop.call(actions.publish, "상태"),),
                              name="log", daemon=True)
    reader.start()

    def launcher():
        if "launcher" not in ctx:
            from . import menu as launch
            ctx["launcher"] = launch.Launcher(ROOT, paths.path("logs"), on_menu_end, started=allow_foreground,
                                              on_line=on_menu_line)
        return ctx["launcher"]

    def running(name):
        return "launcher" in ctx and ctx["launcher"].running(name)

    def menu(name, text=None, auto=False, args=()):
        """[통계]·[설정](메인 스레드): 그 명령을 따로 프로세스로 띄운다. 경로석 맵 안이면 통계는 거절한다.
        아이템 데이터를 받는 동안에도 통계와 글자 모양 화면은 거절한다(받는 파일을 같이 읽고 쓰지 않게).
        통계와 받기가 도는 동안 캡처 직후의 가치 계산은 쉰다(끝나면 menu_ended가 풀고 이어서 한다).
        name이 update면 auto_update가 부른 아이템 데이터 받기(text: 받는 까닭, auto: 사용자가 직접 받기를 하지 않음)."""
        refusal = ui.view.menu_refusal(name, {"in_map": follower.in_waystone_map})   # 자동 받기와 같은 맵 판정
        if not refusal and name in ("stats", "glyphs") and running("update"):
            refusal = "아이템 데이터를 받는 중입니다. 다 받은 뒤에 누르세요."
        if refusal:
            tell({"type": "menu", "name": name, "state": "refused", "text": refusal})
            return
        if name == "settings" and "updater" in ctx:
            args += ("--new-version", ctx["updater"].info["version"])
        pause = {"stats": STATS, "update": UPDATING}.get(name) if not running(name) else None
        if pause:
            valuer.hold(pause)      # 띄우기 전에: 둘이 겹쳐 돌지 않게
        try:
            started = launcher().start(name, MENU_COMMANDS[name] + (("--auto",) if auto else ()) + args)
        except OSError as err:
            if pause:
                valuer.release()
            print(f"  [{name}] 띄우지 못했습니다: {err}")
            tell({"type": "menu", "name": name, "state": "failed", "text": f"띄우지 못했습니다: {err}"})
            return
        if started:
            print(f"  [{name}] {MENU_COMMANDS[name][0]}을(를) 따로 띄웠습니다(출력: {ctx['launcher'].log_path(name)})")
        view.set_menu(name, True)
        if name == "update":
            view.notice(f"아이템 데이터 받는 중: {text}")
        show({"type": "menu", "name": name, "state": "started" if started else "busy", "text": text})

    shot = paths.path("grid_shot")

    def pick_cells():
        """[보상 칸 정하기](메인 스레드): 이 클릭 한 번에 게임 화면을 한 번 복사하고(단축키 스레드, 오버레이는 숨김),
        그 그림으로 칸 정하기 창을 따로 띄운다. 실패해도 다시 찍지 않는다."""
        from . import gridshot
        from .reminder import game_rect
        refusal = ui.view.menu_refusal("grid", {"in_map": follower.in_waystone_map})
        if not refusal and not view.front:
            refusal = "게임 창이 맨 앞이 아닙니다. 게임에서 인벤토리를 연 채 누르세요."
        if refusal or running("grid") or ctx.get("shooting"):
            view.event({"type": "menu", "name": "grid", "state": "refused" if refusal else "busy", "text": refusal})
            return
        if image:       # 시험용: 화면 대신 그 파일
            menu("grid", args=("--image", os.path.abspath(image)))
            return
        if cfg.get("game_window_class"):
            rect = gridshot.area(game_rect(cfg["game_window_class"]), capture.screen_bounds())
        else:           # 게임 창을 따지지 않는 설정: 주 모니터
            rect = (0, 0, root.winfo_screenwidth(), root.winfo_screenheight())
        if rect is None:
            view.event({"type": "menu", "name": "grid", "state": "refused", "text": "게임 창을 찾지 못했습니다."})
            return
        ctx["shooting"] = True

        def shoot():
            try:
                gridshot.take(rect, ui.capture_guard(view, bridge, lambda r: r), capture.grab, shot)
            except Exception as err:
                bridge.post(shot_taken, None, f"화면을 복사하지 못했습니다: {err}")
            else:
                bridge.post(shot_taken, rect, None)
        ctx["loop"].call(shoot, "보상 칸 정하기 단추")

    def shot_taken(rect, error):
        ctx["shooting"] = False
        if error:
            print(f"  [grid] {error}")
            view.event({"type": "menu", "name": "grid", "state": "failed", "text": error})
            return
        menu("grid", args=("--image", shot, f"--at={rect[0]},{rect[1]}", "--shot"))
        if not running("grid"):     # 띄우지 못했다: 그림을 남기지 않는다
            discard_shot()

    def discard_shot():
        from .gridshot import discard
        discard(shot)

    def show(ev):
        """옆 창에 띄운다. 아이템 데이터 받기의 알림은 처음 쓰는 법(닫을 때까지 있는 옆 창)을 덮지 않는다.
        그때는 펼친 창의 알림 줄에만 보인다."""
        if ev["name"] == "update" and view.popup_model is not None and view.popup_model.kind == "help":
            return
        tell(ev)

    def tell(ev):
        view.event(ev)
        icon.event(ev)      # 트레이에서 누른 통계면 거기에도(게임이 앞이 아니면 옆 창이 보이지 않는다)

    def auto_update(fresh, manual=False):
        """아이템 데이터를 받아야 하면(datastate.missing) update-data를 따로 띄운다. watch를 켤 때와 설정 창이 끝난
        뒤에 한 번씩만 부른다(주기적으로 확인하지 않고, 실패해도 다시 하지 않음). 사용자 결정 2026-12-10.
        맵 밖임을 아직 모르면(켤 때, 맵 안) 기다렸다가 은신처에 들어가는 로그 이벤트에서 한 번 부른다(폴링 없음).
        manual: [설정]을 닫은 뒤(사용자가 직접 받기를 함): 4xx 뒤의 멈춤을 풀고 Retry-After만 지킨다."""
        from .menu import auto_update_plan
        reason = datastate.missing(paths.path("gamedata"), fresh)
        block = datastate.blocked(datastate.read_block(paths.path("update_block")), fresh, manual, time.time())
        plan = auto_update_plan(reason, follower.out_of_map(), running("stats"), block)
        if plan != "later":
            ctx.pop("update_later", None)
            follower.on_out = None
        if plan is None:
            return
        print(f"  [아이템 데이터] {reason}. " + {"start": "받습니다.", "wait": "통계가 끝난 뒤 받습니다.",
                                                "later": "경로석 맵 안이거나 어디인지 몰라 경로석 맵이 아닌 곳에 들어가면 받습니다.",
                                                "blocked": f"{block}."}[plan])
        if plan == "start":
            menu("update", reason, auto=not manual)
        elif plan == "wait":
            ctx["update_after_stats"] = ctx.get("update_after_stats") or manual
        elif plan == "blocked":
            view.notice(f"아이템 데이터 받기 멈춤: {block}.")
            show({"type": "menu", "name": "update", "state": "blocked", "text": f"{block}."})
        else:
            ctx["update_later"] = ctx.get("update_later") or manual
            follower.on_out = lambda: bridge.post(left_map)
            text = ui.view.update_deferred_text(reason)
            view.notice(text)
            show({"type": "menu", "name": "update", "state": "deferred", "text": text})

    def left_map():
        # 맵 밖임을 처음 알게 됐다(경로석 맵이 아닌 지역에 들어감): 미뤄 둔 받기를 한 번 한다
        if "update_later" in ctx:
            follower.on_out = None
            auto_update(settings.load(ROOT), manual=ctx.pop("update_later"))

    def on_menu_line(name, line):
        # update-data가 찍는 "[진행] …"만 옆 창에 보인다(기다리는 스레드에서 오므로 메인 스레드로 넘긴다)
        if name == "update" and line.startswith(PROGRESS):
            bridge.post(update_progress, line[len(PROGRESS):].strip())
        elif name == "stats" and line.startswith(DEFERRED):
            ctx["deferred"] = line[len(DEFERRED):].strip()      # 끝날 때 옆 창에 붙인다(menu_ended)

    def update_progress(text):
        view.notice(f"아이템 데이터 받는 중: {text}")
        show({"type": "menu", "name": "update", "state": "progress", "text": text})

    def allow_foreground(process):
        # 단추를 누른 것은 이 프로세스라, 띄운 설정 창·브라우저가 앞으로 나올 수 있게 그 프로세스에 허락한다
        ctypes.windll.user32.AllowSetForegroundWindow(process.pid)

    def on_menu_end(name, code, log_file):
        bridge.post(menu_ended, name, code, log_file)

    def menu_ended(name, code, log_file):
        from .menu import last_line
        view.set_menu(name, False)
        if name in ("stats", "update") and not running(name):    # 끝난 것을 알리는 사이 다시 눌렀으면 그것이 끝날 때
            valuer.release()        # 시세나 아이템 데이터를 새로 받았거나 분석이 끝났다
        deferred = ctx.pop("deferred", None) if name == "stats" else None
        if name == "grid":
            discard_shot()          # 창이 읽기 전에 끝났어도 그림이 남지 않게
        if code != 0:
            reason = last_line(log_file) or f"끝 코드 {code}"
            print(f"  [{name}] 실패: {reason} (자세한 내용: {log_file})")
            ev = {"type": "menu", "name": name, "state": "failed", "text": reason, "log": log_file}
            if name == "update":
                rec = datastate.read_block(paths.path("update_block"))
                until = rec and rec.get("retry_until_text")
                ev["next"] = (("요청 제한이라 서버가 알려 준 " + until + " 전에는 다시 보내지 않습니다. " if until else "")
                              + "같은 요청을 되풀이하지 않게 자동으로 받기를 멈춥니다. 리그를 바꾸거나 [설정]을 열었다 "
                              "닫으면 다시 받습니다." if rec else "다음에 프로그램을 켤 때 다시 받습니다.")
                view.notice(f"아이템 데이터를 받지 못했습니다. {ev['next']}")
            show(ev)
        else:
            text = apply_settings() if name in ("settings", "grid") else None
            if name in ("update", "grid"):
                text = last_line(log_file)
            icons = datastate.icon_failures_text(paths.path("gamedata")) if name in ("update", "stats") else None
            if icons:
                text = f"{text or ui.view.MENU_TEXT[('stats', 'done')][0]} {icons}."
            if deferred and ui.view.at_home(view.status):
                text = f"{text or ui.view.MENU_TEXT[('stats', 'done')][0]} {deferred}"
            show({"type": "menu", "name": name, "state": "done", "text": text})
            if name == "update":
                view.notice("아이템 데이터를 받았습니다.")
        if name == "settings":
            auto_update(settings.load(ROOT), manual=True)   # 리그를 바꿨으면 그 리그의 시세 항목을 받는다
        elif name == "stats" and "update_after_stats" in ctx:
            auto_update(settings.load(ROOT), manual=ctx.pop("update_after_stats"))

    def apply_settings():
        """설정 창이 저장한 값을 다시 읽는다. 보상을 읽을 칸은 바로 쓰고, 리그·로그 파일은 다시 켜야 쓴다."""
        from .grid import Grid
        from .menu import settings_diff
        fresh = settings.load(ROOT)
        grid, text, later = settings_diff(cfg, fresh)
        reminders = {key: fresh["overlay"].get(key, True) for key in ui.REMINDER_KEYS}
        cfg["overlay"].update(reminders)
        view.set_reminders(reminders)       # 바로 쓴다
        commands["ask_capture"](bool(reminders["capture_confirm"]))
        if grid:
            cfg["inventory_grid"] = grid
            g = Grid(grid["x"], grid["y"], grid["pitch"], grid["cols"], grid["rows"])
            ctx["loop"].call(lambda: setattr(ctx["actions"], "grid", g), "칸 바꾸기")
        cfg["stats_window"] = fresh.get("stats_window")
        cfg["register_sends_copy"] = send = bool(fresh.get("register_sends_copy", True))
        ctx["loop"].call(lambda: setattr(ctx["loop"], "copy_on", send and not image), "Ctrl+C 보내기 설정")
        print(f"  [설정] {text}")
        if later:
            view.notice(later)
        return text

    from . import tray
    icon = tray.Tray(lambda: bridge.post(menu, "stats"), lambda: bridge.post(quit_watch, TRAY_QUIT),
                     tray.status_reader(loop, actions), recording=recording)
    auto_update(cfg)
    if os.path.exists(shot):        # 지난번에 강제로 꺼져 남은 그림
        discard_shot()

    def tell_update(ev, origin):
        view.event(ev)
        view.notice(" ".join(ui.view.menu_popup(ev, 0).lines))
        # 맵 안에서는 띄우지 않는다. 실패와 "받아 두었습니다"는 은신처로 돌아오면 오버레이가 알린다
        later = ev["state"] in ("waiting", "failed") and view.status is not None and view.status["in_map"]
        if origin == "tray" and not later:
            icon.event(ev)

    def update_found(info):
        ctx["updater"] = make_updater(info, cfg, follower, bridge.post, tell_update, lambda: view.status,
                                      lambda: any(running(name) for name in MENU_COMMANDS),
                                      lambda: quit_watch(UPDATE_QUIT), offer_update)
        print(f"  [업데이트] 새 버전이 있습니다({info['version']}).")
        offer_update()

    def offer_update():
        offer = ctx["updater"].offer
        view.set_update(offer)
        icon.set_update(offer, lambda agreed: bridge.post(ctx["updater"].click, "tray", agreed))

    # Ctrl+C: tkinter가 기다리는 동안에는 파이썬의 KeyboardInterrupt가 늦으므로 콘솔 신호를 받아 창을 닫는다
    handler_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

    def on_console(kind):
        bridge.post(root.quit)
        return True
    handler = handler_type(on_console)
    if inst is not None:    # 다시 켠 프로그램의 [끝내기](게임을 끈 뒤에도 끌 수 있게): 오버레이의 [끝내기]와 같다
        inst.listen(lambda: bridge.post(quit_watch, "[끝내기] 다시 켠 프로그램에서 [끝내기]를 눌러 끝냅니다."))
    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True)
    try:
        icon.start()
        actions.listeners.append(icon.set_status)
        last = update_result()
        if last:
            icon.update_asked = last["origin"] == "tray"
            tell_update(last, last["origin"])
        if not image:
            start_update_check(cfg, lambda info: bridge.post(update_found, info))
        root.mainloop()
    except KeyboardInterrupt:
        pass
    finally:
        icon.stop()
        bridge.close()
        loop.stop()
        valuer.stop()
        ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, False)
        if "updater" in ctx:
            ctx["updater"].release(loop.helper_gone)


# 오버레이의 [통계]·[설정]이 따로 띄우는 명령
# update는 단추가 아니라 아이템 데이터가 필요할 때 watch가 띄운다(auto_update)
MENU_COMMANDS = {"stats": ("stats",), "settings": ("setup",), "update": ("update-data",),
                 "grid": ("set-grid",), "glyphs": ("open-glyphs",)}
TRAY_QUIT = "[끝내기] 트레이 아이콘에서 [끝내기]를 눌러 끝냅니다."
UPDATE_QUIT = "[업데이트] 새 버전으로 바꾸려고 끝냅니다."
PROGRESS = "[진행]"     # update-data가 진행을 알리는 줄의 머리. watch가 이 줄만 옆 창에 보인다

DEFERRED = "[미룸]"     # stats가 글자 모양이 없어 미룬 캡처를 알리는 줄의 머리. watch가 끝날 때 옆 창에 보인다

SECONDS_PER_CAPTURE = 2.5   # 분석 예상 시간 안내용(1080p, 21칸 캡처에서 잰 값)


QUICK_SECONDS = 0.5     # 캡처 직후 값을 기다리는 분석이 새로 답한 그림을 넣는 데 쓰는 시간. 넘으면 남은 것은 다음 분석에서 한다


def analyze_captures(cfg, store, captures, stop=None, quick=False):
    """캡처들을 분석한다(부르는 쪽이 analysislock.held를 잡은 채로). 시작할 때 몇 개인지와 예상 시간을 알리고 한 줄씩 진행을 찍는다.
    quick: 오버레이가 값을 기다리는 분석(analyze_capture). 숫자 모양을 새로 고치지 않고(그래서 못 읽은 칸은 다음 stats가 다시 읽는다)
    답한 그림도 최근 것부터 QUICK_SECONDS만큼만 넣는다."""
    from . import remember
    from .actions import now_text
    from .analysis import analyze
    from .gamedata import GameData
    from .inventory import load_recognizer

    if not quick:
        refresh_marks(cfg, store)
    until = time.monotonic() + QUICK_SECONDS
    told, listed = remember.params(cfg), None
    if told is not None:
        data = GameData(paths.path("gamedata"))
        listed = {(item["category"], item["id"]) for item in data.items()}
        remember.sync(store.db, image_dir(), told, now_text(), remember.icons_of(data.names_by_icon()),
                      (lambda: time.monotonic() > until) if quick else stop)

    def load(grid):
        rec = load_recognizer(cfg, ROOT, grid)
        rec.memory = remember.load(store.db, grid.cell, told, rec.names, listed)
        return rec
    print(f"캡처 {len(captures)}개를 분석합니다. 약 {len(captures) * SECONDS_PER_CAPTURE:.0f}초 걸립니다"
          "(아이템이 많으면 더).")
    return analyze(store, captures, image_dir(), load, now_text(), stop=stop)


def refresh_marks(cfg, store):
    """이 PC에서 만든 숫자 모양을 저장된 답과 사용자가 적은 개수로 새로 고친다(marks_learn.refresh). 할 일이 없으면 파일만 읽어 본다."""
    from . import marks_files
    from .actions import now_text

    for cell in marks_files.made_cells():
        from .marks_learn import refresh
        refresh(store.db, image_dir(), cfg, cell, now_text(), print)


def recheck_doubtful(cfg, store, stop=None):
    """장비의 조각을 아이템으로 잘못 적은 칸을 한 번 모름으로 되돌린다(analysis.recheck_doubt)."""
    from . import vet
    from .analysis import recheck_doubt
    from .gamedata import GameData
    from .inventory import load_matcher

    params = vet.params(cfg)
    if params is not None and datastate.ready(paths.path("gamedata")) and store.unjudged((vet.DOUBT,)):
        recheck_doubt(store, image_dir(), lambda grid: load_matcher(cfg, grid), GameData(paths.path("gamedata")).names_by_icon(), params, stop=stop)


def recheck_red_cells(cfg, store):
    """지난 캡처의 모름 칸 가운데 붉은 바탕인 것을 한 번 뺀다(analysis.recheck_red)."""
    from . import vet
    from .analysis import recheck_red
    from .gamedata import GameData
    from .inventory import load_matcher

    params = vet.params(cfg)
    if params is not None and datastate.ready(paths.path("gamedata")) and store.unjudged((vet.KIND,)):
        recheck_red(store, image_dir(), lambda grid: load_matcher(cfg, grid), GameData(paths.path("gamedata")).names_by_icon(), params)


def reread_captures(cfg, store, stop=None):
    """숫자를 (더) 익힌 뒤 한 번: 그 전에 분석한 캡처의 모름 칸을 다시 읽는다(analysis.reread). 그 전에 숫자 모양을 새로 고치고,
    잘못 알아본 것 같은 칸을 모름으로 되돌린다(그 칸에 개수를 채워 틀린 기록을 만들지 않게)."""
    refresh_marks(cfg, store)
    recheck_doubtful(cfg, store, stop)
    from . import marks_files
    from .actions import now_text
    from .analysis import reread
    from .inventory import NotReady, load_recognizer

    made = {c["cell"]: c["made_at"] for c in marks_files.status(store.db, cfg, ROOT)["cells"] if c["source"] == "data"}
    if not made or not datastate.ready(paths.path("gamedata")):
        return 0
    try:
        return reread(store, image_dir(), lambda grid: load_recognizer(cfg, ROOT, grid), made.get, now_text(), stop=stop)[0]
    except NotReady:
        return 0


def analyze_waiting(cfg, cell):
    """숨은 명령 analyze-waiting(편집 서버가 숫자를 익힌 직후 띄움, learnwork.py): 그 칸 크기의 미룬 캡처를 분석하고, 전에 분석한 캡처의
    모름 칸을 다시 읽는다. 시세를 받지 않는다. 맵에 들어가 있으면(기록 중인 판이 진행 중) 하지 않고, 도중에 들어가면 그 캡처까지만 한다.
    못 한 것은 [통계] 때 된다."""
    from .analysislock import held
    from .learnwork import PREFIX

    store = Store(db_path(), cfg["league"])

    def in_map():
        return store.active_run() is not None

    def tell(**result):
        print(PREFIX + json.dumps(result, ensure_ascii=False), flush=True)

    if not datastate.ready(paths.path("gamedata")):
        return tell(state="data", captures=0)
    with held(in_map) as mine:      # 앞의 분석이 끝나기를 기다린다. 그 사이 맵에 들어가면 그만둔다
        if not mine or in_map():
            return tell(state="map", captures=0)
        ready, _, _ = split_by_marks(cfg, [c for c in store.captures() if abs(round(c[2]["pitch"]) - cell) <= 1])
        done = analyze_captures(cfg, store, ready, in_map)[0] if ready else 0
        again = reread_captures(cfg, store, in_map)
    tell(state="map" if in_map() else "done", captures=done, again=again)


def recheck_captures(cfg, store):
    """뺄 아이콘(경로석·서판·주얼)을 가려 보기 전에 분석한 캡처의 모름 칸을 한 번 다시 본다(analysis.recheck). 뺄 아이콘을 아직 받지 않았으면
    아무것도 하지 않는다(모름으로 남음). 여러 칸짜리 아이템(장비)은 아이콘 없이 찾으므로 그 뒤에 언제나 본다."""
    from .analysis import recheck_large
    from .inventory import large_items

    recheck_icons(cfg, store)       # 먼저: 경로석·서판·주얼로 알아본 칸은 장비의 칸으로 보지 않는다
    if large_items(cfg) is not None:
        recheck_large(store, image_dir(), large_items(cfg))
        recheck_multi_items(cfg, store)
    recheck_red_cells(cfg, store)   # 끝에: 장비 덩어리로 묶이지 않고 남은 붉은 칸만


def recheck_multi_items(cfg, store):
    """장비로 뺐던 덩어리 가운데 여러 칸짜리 시세 아이템을 한 번 찾는다(analysis.recheck_multi). 아이콘을 아직 받지 않았으면 하지 않는다."""
    from .analysis import recheck_multi
    from .gamedata import GameData
    from .inventory import large_items, load_multi
    from .multicell import KIND

    if not datastate.ready(paths.path("gamedata")) or not store.unjudged((KIND,)):
        return
    data = GameData(paths.path("gamedata"))
    recheck_multi(store, image_dir(), large_items(cfg), load_multi(cfg, data), data.names_by_icon(),
                  empty_below=cfg["match"]["empty_below"])


def recheck_icons(cfg, store):
    from .report import kind_names

    if not datastate.ready(paths.path("gamedata")):
        return
    lacking = {r["kind"] for r in cfg.get("exclude_items") or ()} - datastate.excluded_kinds(paths.path("gamedata"))
    if lacking and any(t["cells"] for t in store.unjudged(lacking)):
        print(f"{kind_names(lacking)} 아이콘을 아직 받지 않아 그 칸은 '모름'으로 둡니다"
              "(watch가 맵 밖에서 자동으로 받으면 다음 통계부터 뺍니다. 직접 받으려면 python -m tracker update-data).")
    from .analysis import recheck
    from .gamedata import GameData
    from .inventory import load_matcher

    kinds = GameData(paths.path("gamedata")).excluded_kinds()
    if kinds:
        recheck(store, image_dir(), lambda grid: load_matcher(cfg, grid), kinds=kinds)


def split_by_marks(cfg, captures):
    """캡처를 글자 기준 모양으로 분석할 것, 모양 없이 분석할 것, 미룰 것으로 나눈다.
    (분석할 캡처, {칸 크기: 미룬 캡처 수}, {칸 크기: 모양 없이 분석할 캡처 수}). 분석할 캡처에는 모양 없이 분석할 것도 든다.
    기준 모양이 없는 칸 크기의 캡처는 분석하지 않고 남긴다(만든 뒤 stats를 다시 열면 분석한다). 사용자가 그 칸 크기를
    '모양 없이 분석'으로 골랐으면(marks_files.WITHOUT) 미루지 않는다: 개수·등급은 모름으로 분석된다."""
    from . import marks_files
    ready, waiting, without, known = [], {}, {}, {}
    chosen = marks_files.without_cells(cfg)
    for cap in captures:
        try:
            cell = round(cap[2]["pitch"])
        except (KeyError, TypeError):
            ready.append(cap)       # 격자를 읽지 못하는 캡처는 분석이 알아서 알린다
            continue
        if cell not in known:
            known[cell] = marks_files.analyze_mode(cfg, ROOT, cell, chosen)
        if known[cell] is None:
            waiting[cell] = waiting.get(cell, 0) + 1
            continue
        ready.append(cap)
        if known[cell] == "without":
            without[cell] = without.get(cell, 0) + 1
    return ready, waiting, without


def price_basis(cfg, store):
    """기록된 보상의 분류만, 지금 시세를 얻는다(update-data와 같은 요청 규칙). 실패하면 받아 둔 파일로."""
    from .gamedata import GameData
    from .pricing import current_prices

    needed = {league or cfg["league"]: cats for league, cats in store.reward_categories().items()}
    data = GameData(paths.path("gamedata"))

    def fetch(league, category):
        table = data.price_table(dict(cfg, league=league), category)
        return table, data.cached_price_table(league, category)[1]

    return current_prices(needed, fetch, data.cached_price_table)


def analyze_capture(cfg, cid):
    """숨은 명령 analyze-capture(watch가 캡처 직후 띄움, capturevalue.py): 그 캡처의 묶음에서 아직 분석하지 않은 캡처를 분석하고
    그 판과 묶음의 가치를 capturevalue.PREFIX 줄(JSON)로 찍는다. 그 판을 먼저 하고, 다른 판이 밀려 있었으면 다 한 뒤 한 번 더 찍는다.
    화면은 읽지 않고, 시세는 받아 둔 파일만 쓴다(요청하지 않음). 계산은 통계와 같은 report.collect다."""
    from . import marks_files, report
    from .analysislock import held
    from .capturevalue import PREFIX
    from .gamedata import GameData
    from .pricing import current_prices

    def tell(**result):
        print(PREFIX + json.dumps(result, ensure_ascii=False), flush=True)

    store = Store(db_path(), cfg["league"])
    where, source = store.capture_run(cid), store.capture_source(cid)
    if where is None or source is None:
        return tell(state="gone")
    run_id, batch_id, league = where
    if not datastate.ready(paths.path("gamedata")):
        return tell(state="data")
    first = store.captures(batch=batch_id, run=run_id)
    if split_by_marks(cfg, first)[1]:
        return tell(state="marks")
    if first:       # 다른 분석이 도는 중이면 기다렸다가, 그 사이 분석되지 않은 것만 한다(맵에 들어가면 watch가 이 프로세스를 끝낸다)
        with held():
            ready, _, _ = split_by_marks(cfg, store.captures(batch=batch_id, run=run_id))
            if ready:
                analyze_captures(cfg, store, ready, quick=True)
    mode = marks_files.analyze_mode(cfg, ROOT, round(source[2]["pitch"]), marks_files.without_cells(cfg))

    def value():
        now = store.capture_source(cid)
        if now is None or now[0] != source[0]:      # 그 사이 버렸거나 다시 찍었다
            return {"state": "gone"}
        data = GameData(paths.path("gamedata"))
        needed = {league: store.reward_categories().get(league) or cfg["price_categories"]}
        basis = current_prices(needed, data.cached_price_table, data.cached_price_table)
        rows = report.collect(store.db, basis, cfg.get("min_unit_divine", 0) or 0, batch=batch_id)
        batch = next(iter(rows.values()))[0]
        run = next((r for r in batch.runs if r.run_id == run_id), None)
        if run is None or not run.analyzed:
            return {"state": "failed"}
        if not basis.has(league):
            return {"state": "prices"}
        return {"state": "value", "as_of": basis.span(league)[0], "without": mode == "without",
                "run": {"id": run.run_id, "seconds": run.seconds, "divine": run.divine, "chaos": run.chaos, "items": run.known,
                        "unknown": run.unknown, "unpriced": run.unpriced, "excluded": run.excluded},
                "batch": {"runs": len(batch.counted), "seconds": batch.seconds, "divine": batch.divine,
                          "per_hour": batch.per_hour(batch.divine), "unknown": batch.unknown, "unpriced": batch.unpriced,
                          "unanalyzed": batch.unanalyzed}}
    tell(**value())
    others = lambda: split_by_marks(cfg, [c for c in store.captures(batch=batch_id) if c[0] not in {f[0] for f in first}])[0]
    if others():
        with held():
            rest = others()
            if rest:
                analyze_captures(cfg, store, rest, quick=True)
        tell(**value())


def stats(cfg, open_browser=True, reanalyze=False, read_only=False):
    """분석하지 않은 캡처를 분석하고(reanalyze면 전부 다시), 지금 시세로 가치를 계산해 통계를 만든다.
    시세 요청은 이 명령을 실행한 이 한 번에서만 나간다.
    통계 화면(web/)을 실제 기록으로 데이터 폴더의 stats/에 만든다. 열 때는 고칠 수 있는 화면(편집 서버, 따로 프로세스)을
    띄워 그 주소를 연다. 서버를 띄우지 못했거나 read_only면 만든 파일을 그대로 연다(읽기 전용)."""
    from . import report, webdata
    from .actions import now_text

    from . import itemtext

    store = Store(db_path(), cfg["league"])
    fixed = store.reparse_items(lambda text: itemtext.parse(text, cfg["item_text"]))
    if fixed:
        print(f"서판·경로석 {fixed}개의 해석을 원문에서 다시 만들었습니다.")
    from .analysislock import held
    with held(on_wait=lambda: print("다른 캡처 계산이 끝나기를 기다립니다.", flush=True)):     # 끝난 캡처는 아래에서 다시 하지 않는다
        captures = store.captures(only_new=not reanalyze)
        if captures and not datastate.ready(paths.path("gamedata")):
            # 캡처는 그대로 두고 분석만 미룬다. 데이터를 받은 뒤 통계를 다시 만들면 그때 분석한다
            print(f"아이템 데이터가 아직 없어 캡처 {len(captures)}개의 분석을 미룹니다. "
                  "데이터를 받은 뒤 통계를 다시 만들면 분석합니다.")
        elif captures:
            from .inventory import MARKS_MISSING, MARKS_WITHOUT
            ready, waiting, without = split_by_marks(cfg, captures)
            for cell, n in sorted(waiting.items()):
                print(f"{MARKS_MISSING.format(cell=cell)}. 미룬 캡처 {n}개.")
            if waiting:
                print(f"{DEFERRED} 캡처 {sum(waiting.values())}장은 숫자를 한 번 알려 주면 계산됩니다.")
            for cell, n in sorted(without.items()):
                print(f"{MARKS_WITHOUT.format(cell=cell)}. 캡처 {n}개.")
            if ready:
                analyze_captures(cfg, store, ready)
        reread_captures(cfg, store)
        recheck_captures(cfg, store)
    basis = price_basis(cfg, store)
    minimum = cfg.get("min_unit_divine", 0) or 0
    leagues = report.collect(store.db, basis, minimum)
    print(report.text(leagues, basis) if leagues else "기록된 묶음이 없습니다.")
    out_dir = os.path.normpath(paths.path("stats"))
    builder = webdata.Builder(store.db, basis, cfg["league"], minimum, image_dir(),
                              webdata.url_path(image_dir(), out_dir))
    builder.masters = masters.choices(cfg)
    from . import marks_files
    builder.marks = marks_files.status(store.db, cfg, ROOT)     # 글자 기준 모양이 없으면 화면 위에 안내
    from . import regexes
    try:
        builder.regexes = regexes.read(paths.path("regexes"))
    except regexes.RegexError as err:       # 통계는 그대로 보인다. 편집 화면의 [정규식]이 까닭을 보인다
        print(err)
    path = webdata.write_site(out_dir, os.path.join(ROOT, "web"), builder, now_text())
    print(f"통계 파일: {path}")
    icons = datastate.icon_failures_text(paths.path("gamedata"))
    if icons:
        print(f"  {icons}.")
    if open_browser and not watch_has_quit():
        url, same = (None, True) if read_only else start_edit_server()
        show_stats(url or path, cfg.get("stats_window"), reuse=same or not url)


def show_stats(target, mode, **kw):
    """통계 화면을 연다(statswindow.show). 프로그램 창으로 열었으면 표시 파일을 남긴다. watch가 끝날 때 이 표시가 있을 때만
    창을 찾아 닫으므로, 통계를 연 적이 없으면 아무것도 하지 않고, 다른 데이터 폴더로 연 창을 닫을 일도 적다."""
    from . import statswindow
    if statswindow.show(target, mode, **kw) in ("app", "front"):
        try:
            os.makedirs(paths.path("logs"), exist_ok=True)
            open(stats_window_mark(), "w").close()
        except OSError as err:
            print(f"통계 창을 열었다고 적어 두지 못했습니다(프로그램을 끝낼 때 창이 남을 수 있습니다): {err}")


def stats_window_mark():
    return os.path.join(paths.path("logs"), "stats-window.open")


def close_stats():
    """watch가 끝날 때 한 번: 프로그램이 띄운 통계 창을 닫고 편집 서버를 끈다(docs/web-api.md "프로그램을 끝낼 때").
    기본 브라우저의 탭은 닫지 않는다. 할 일이 없으면 파일 둘만 본다. 실패해도 끝내기는 계속한다."""
    try:
        if os.path.exists(stats_window_mark()):
            from . import statswindow       # ctypes만 쓰는 작은 모듈. 닫을 창이 있을 수 있을 때만, 끝날 때 불러온다
            closed = statswindow.close_windows()
            if closed:
                print(f"통계 창 {closed}개를 닫았습니다.")
            os.remove(stats_window_mark())
    except Exception as err:
        print(f"통계 창을 닫지 못했습니다: {err}")
    try:
        info = edit_server_info()
        if "token" in info:
            from .statswindow import process_name
            # 강제로 꺼진 서버(PC를 끔 등)는 토큰이 남는다. 없는 서버에 연결하려고 기다리지 않는다
            if process_name(int(info.get("pid") or 0)):
                stop_edit_server(timeout=QUIT_SERVER_SECONDS)
    except Exception as err:
        print(f"편집 서버를 끄지 못했습니다: {err}")


def watch_has_quit():
    """watch가 띄운 명령인데 그 watch가 그 사이 끝났는지. 그러면 통계 창을 열지 않는다(끝낸 뒤에 창이 새로 뜨지 않게)."""
    from . import instance, menu
    if not os.environ.get(menu.FROM_WATCH) or instance.running(paths.data_dir()):
        return False
    print("프로그램이 끝나서 통계 창을 열지 않습니다.")
    return True


QUIT_SERVER_SECONDS = 1     # 끝낼 때 편집 서버의 답을 기다리는 시간. 답이 늦어도 보낸 부탁은 서버가 차례가 되면 읽고 꺼진다


EDIT_SERVER_READY = "[편집 서버] 주소 "


def start_edit_server(timeout=60, view=""):
    """편집 서버(stats-server)를 따로 프로세스로 띄우고 (주소, 전과 같은 포트인지)를 돌려준다. 띄우지 못하면 주소가 None(읽기
    전용 화면을 연다). 같은 포트면 떠 있는 통계 창이 새 서버를 그대로 쓴다. view: 그 창이 옮겨 갈 화면("#/glyphs").
    전에 띄운 편집 서버가 남아 있으면 먼저 끈다(시세가 다른 두 화면이 함께 고치지 않게).
    서버는 이 명령이 끝나도 남는다. 화면의 [편집 끝내기]나 화면을 닫으면 꺼진다(닫힌 것을 듣지 못하면 10분 뒤)."""
    import subprocess
    import threading
    from .menu import CREATE_NO_WINDOW, command

    if stop_edit_server():
        wait_edit_server_gone()
    before = edit_server_info().get("port")
    try:
        proc = subprocess.Popen(command("stats-server", *([f"--view={view}"] if view else [])), cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                                creationflags=CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
    except OSError as err:
        print(f"편집 서버를 띄우지 못해 읽기 전용 화면을 엽니다: {err}")
        return None, False
    got = {}

    def first_lines():
        for raw in proc.stdout:
            line = raw.decode("utf-8", errors="replace").strip()
            if line.startswith(EDIT_SERVER_READY):
                got["url"] = line[len(EDIT_SERVER_READY):].strip()
                return
            got.setdefault("lines", []).append(line)

    reader = threading.Thread(target=first_lines, daemon=True)
    reader.start()
    reader.join(timeout)
    if not reader.is_alive():
        proc.stdout.close()     # 그 뒤 출력은 서버가 로그 파일로 쓴다
    url = got.get("url")
    if not url:
        proc.kill()
        print("편집 서버를 띄우지 못해 읽기 전용 화면을 엽니다. " + " ".join(got.get("lines", [])[-3:]))
        return None, False
    print(f"고칠 수 있는 통계 화면: {url}")
    print("  이 주소는 이 PC 안에서만 열립니다. 다 고쳤으면 화면 아래의 [편집 끝내기]를 누르세요."
          " 누르지 않아도 화면을 닫으면 저절로 꺼집니다.")
    return url, url == f"http://127.0.0.1:{before}/"


def edit_server_info():
    """데이터 폴더의 logs/stats-server.json. 켜져 있는 동안 포트·토큰·pid, 꺼진 뒤에는 마지막 포트만. 없으면 {}."""
    try:
        with open(os.path.join(paths.path("logs"), "stats-server.json"), encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError):
        return {}
    return info if isinstance(info, dict) else {}


def wait_edit_server_gone(timeout=3):
    """끄기를 부탁한 서버가 포트를 놓을 때까지(토큰을 지울 때까지) 잠깐 기다린다. 새 서버가 그 포트를 이어 쓰게."""
    until = time.monotonic() + timeout
    while "token" in edit_server_info() and time.monotonic() < until:
        time.sleep(0.05)


def stop_edit_server(timeout=3):
    """전에 띄운 편집 서버가 남아 있으면 끈다(데이터 폴더 logs/stats-server.json의 주소와 토큰으로, 이 PC 안 요청 하나).
    서버가 부탁을 받았으면 True."""
    import urllib.request
    info = edit_server_info()
    try:
        port = int(info["port"])
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/shutdown", data=b"{}", method="POST", headers={
            "Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}",
            "X-Tracker-Token": str(info["token"])})
        urllib.request.urlopen(req, timeout=timeout).close()
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False    # 없거나 이미 꺼졌다


def edit_server(cfg, foreground=False, view=""):
    """편집 서버(숨은 명령 stats-server). stats가 띄운다. 시세는 받아 둔 파일만 쓴다(요청하지 않는다).
    첫 줄에 주소를 찍은 뒤 출력은 데이터 폴더의 logs/stats-server.log로 보낸다(띄운 쪽이 파이프를 닫으므로)."""
    import threading
    from . import editserver, itemtext, statswindow
    from .actions import now_text
    from .edits import Editor
    from .gamedata import GameData
    from .pricing import ReceivedPrices

    store = Store(db_path(), cfg["league"])
    data = GameData(paths.path("gamedata"))
    # stats가 방금 받은(또는 받지 못한) 그 시세다. 받지 못한 분류는 missing에 남는다
    received = ReceivedPrices(
        lambda: {league or cfg["league"]: cats for league, cats in store.reward_categories().items()}, data)
    minimum = cfg.get("min_unit_divine", 0) or 0
    builder = editserver.Builder(store.db, None, cfg["league"], minimum, image_dir(), "", editable=True)
    builder.masters = masters.choices(cfg)
    labels = cfg["item_text"]
    editor = Editor(store.db, now_text, items=data.items,
                    parse_tablet=lambda text: (itemtext.parse(text, labels), itemtext.same_key(text, labels)),
                    slots=cfg["tablet_slots"], masters=builder.masters)
    logs = paths.path("logs")
    os.makedirs(logs, exist_ok=True)
    out = None if foreground else open(os.path.join(logs, "stats-server.log"), "w", encoding="utf-8", buffering=1)

    def log(text):
        print(f"[{now_text()}] {text}", file=out or sys.stdout, flush=True)

    from .marks_learn import Desk
    from .learnwork import Work
    from . import remember
    from .regexes import Book
    desk = Desk(store.db, cfg, ROOT, image_dir(), now_text, builder.capture_view, log, Work(ROOT, log=log))
    server = editserver.Server(editserver.Site(store.db, builder, now_text(), marks=desk, received=received), editor,
                               os.path.join(ROOT, "web"), image_dir(), log=log,
                               port=edit_server_info().get("port"), view=view,
                               window_open=lambda: statswindow.find_window(statswindow.TITLE),
                               regexes=Book(paths.path("regexes")), answers=remember.Book(store.db, image_dir(), remember.params(cfg), now_text, data.names_by_icon))
    info_path = os.path.join(logs, "stats-server.json")
    with open(info_path, "w", encoding="utf-8") as f:
        json.dump({"port": server.port, "token": server.token, "pid": os.getpid()}, f)
    print(EDIT_SERVER_READY + server.url, flush=True)
    if out is not None:
        sys.stdout = sys.stderr = out       # 띄운 쪽이 파이프를 닫는다
    log(f"켰습니다: {server.url} (요청이 {server.idle_seconds // 60}분 동안 없으면 저절로 꺼집니다. 여기서 끄려면 Ctrl+C)")
    threading.Thread(target=server.watch_idle, daemon=True).start()
    try:
        server.serve_forever(poll_interval=1.0)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        try:
            with open(info_path, encoding="utf-8") as f:
                mine = json.load(f).get("pid") == os.getpid()
            if mine:        # 포트는 남긴다. 떠 있는 통계 창을 다음 서버가 이어 쓰게
                with open(info_path, "w", encoding="utf-8") as f:
                    json.dump({"port": server.port}, f)
        except (OSError, ValueError):
            pass
        log("껐습니다.")


def tablets(cfg, clear):
    """열린 묶음(없으면 다음 묶음을 기다리는) 서판을 보여 주거나 지운다."""
    from .itemtext import mods_text, tablet_label

    store = Store(db_path(), cfg["league"])
    if clear:
        print(f"서판 {store.clear_tablets()}개를 지웠습니다. 등록 키로 다시 등록하세요.")
        return
    bid, items = store.current_tablets()
    place = f"묶음 #{bid}" if bid else "다음 묶음(아직 열리지 않음)"
    print(f"{place}의 서판 {len(items)}/{cfg['tablet_slots']}개 · 리그 {cfg['league']}")
    for item in items:
        print(f"  {tablet_label(item)} · {mods_text(item['mods'])}")
    waiting = store.waiting_tablets() if bid else []
    if waiting:
        print(f"다음에 시작하는 판의 묶음을 기다리는 서판 {len(waiting)}개")
        for item in waiting:
            print(f"  {tablet_label(item)} · {mods_text(item['mods'])}")
    pending = store.pending_waystone()
    if pending:
        from .itemtext import waystone_label
        import json
        print(f"다음 판을 기다리는 경로석: {waystone_label(json.loads(pending['info']))}")


def update_data(cfg, now=time.time, auto=False):
    """아이템 이름표·시세 항목·아이콘을 받는다. 진행은 "[진행] …" 줄로 찍는다(오버레이가 띄웠으면 옆 창에 보임).
    받지 못하면 이유를 한 줄로 찍고 끝 코드 1로 끝낸다(다시 하지 않는다).
    4xx(429 포함)로 끝나면 까닭을 데이터 폴더의 update-block.json에 남긴다(datastate.blocked: 자동 받기가 같은
    요청을 되풀이하지 않게). 429의 Retry-After가 지나기 전에는 이 명령도 보내지 않는다.
    아이콘 몇 개(경로석·서판·주얼, 이름표에 그림이 없는 시세 항목)만 없어서 받던 것이면 5xx·네트워크 실패도 남긴다(datastate.failed_record: 켤 때마다 다시 보내지 않게).
    아이콘 하나의 4xx는 건너뛰고 끝까지 받는다(리그를 막지 않음). auto(watch가 켤 때 띄움)면 전에 받지 못한
    아이콘은 다시 요청하지 않는다."""
    import http.client
    import urllib.error
    from .gamedata import GameData

    block = paths.path("update_block")
    wait = datastate.waiting(datastate.read_block(block), now())
    if wait:
        print(f"아이템 데이터를 받지 않았습니다: {wait}.")
        sys.exit(1)
    icons_only = datastate.missing(paths.path("gamedata"), cfg) in datastate.ICONS_ONLY

    def failed(err):
        if icons_only:
            datastate.write_block(block, datastate.failed_record(err, cfg, now()))
        print(f"아이템 데이터를 받지 못했습니다: {err}")

    datastate.clear_block(block)    # 직접 받기든 자동 받기든 보내는 때에 지운다. 다시 4xx면 아래에서 새로 남긴다
    try:
        GameData(paths.path("gamedata")).update(cfg, progress=lambda text: print(f"{PROGRESS} {text}"),
                                                retry_failed_icons=not auto)
    except urllib.error.HTTPError as err:
        if 400 <= err.code < 500:
            rec = datastate.block_record(err.code, err.url, err.headers.get("Retry-After") if err.headers else None,
                                         cfg, now())
            datastate.write_block(block, rec)
            print(f"아이템 데이터를 받지 못했습니다: {datastate.failure_text(rec)}.")
        else:
            failed(err)
        sys.exit(1)
    except (OSError, urllib.error.URLError, http.client.HTTPException, ValueError) as err:
        failed(err)
        sys.exit(1)


def scan_image(cfg, image, grid_xy, pitch):
    from . import vision
    from .inventory import NotReady, load_recognizer
    from .png import read_png

    g = dict(cfg["inventory_grid"])
    if grid_xy:
        g["x"], g["y"] = grid_xy
    if pitch:
        g["pitch"] = pitch
    grid = vision.Grid(g["x"], g["y"], g["pitch"], g["cols"], g["rows"])
    # 격자가 맞는지 먼저 본다. 잘못된 격자로 아이콘 서명을 다시 계산해 덮어쓰지 않기 위해서다.
    width, height, rows = read_png(image)
    if not grid.fits(width, height):
        x1, y1 = grid.origin(grid.cols - 1, grid.rows - 1)
        print(f"보상을 읽을 영역이 이미지 밖으로 나갑니다. 이미지는 {width}x{height}인데 "
              f"영역은 ({grid.origin(0, 0)[0]}, {grid.origin(0, 0)[1]})부터 "
              f"({x1 + grid.cell}, {y1 + grid.cell})까지입니다.")
        print("python -m tracker set-grid --image 파일 로 영역을 다시 잡으세요.")
        return
    try:
        rec = load_recognizer(cfg, ROOT, grid)
    except NotReady as err:
        print(err)
        return
    names = rec.names
    started = time.perf_counter()
    cells = rec.read(rows, grid)
    elapsed = time.perf_counter() - started

    def group(key):
        items = names[key]
        more = f" 외 {len(items) - 1}종(같은 아이콘)" if len(items) > 1 else ""
        return f"{items[0]['ko']}{more}"

    for c in cells:
        where = f"{c.row + 1}행 {c.col + 1:>2}열"
        count = f"{c.count}개" if c.count is not None else "개수 모름"
        if c.excluded:
            print(f"{where}  {c.excluded['ko']}  (보상에서 뺌)")
        elif c.item:
            print(f"{where}  {c.item['ko']}  {count}")
        elif c.match.key:
            mark = "표시를 읽지 못함" if c.mark is None else f"표시 '{c.mark or '없음'}'에 맞는 아이템 없음"
            print(f"{where}  {group(c.match.key)} 중 모름({mark})  {count}")
        else:
            guess = group(c.match.best) if c.match.best in names else rec.excluded.get(c.match.best, {}).get("ko", "-")
            print(f"{where}  모름  {count}  (가장 비슷: {guess}, 점수 {c.match.score:.0f}, 차 {c.match.margin:.1f})")
    print(f"(읽은 영역: {grid.cols}열 x {grid.rows}행. 행과 열은 이 영역의 첫 칸부터 센 것)")
    from .inventory import excluded_cells
    from .report import excluded_text
    from .store import excluded_kinds
    left_out = excluded_text(excluded_kinds([json.dumps(excluded_cells(cells))]))
    cells = [c for c in cells if not c.excluded]
    known = sum(1 for c in cells if c.item)
    counted = sum(1 for c in cells if c.count is not None)
    print()
    print(f"아이템 {len(cells)}칸 중 {known}칸 인식, {len(cells) - known}칸 모름 · "
          f"개수 {counted}칸 읽음, {len(cells) - counted}칸 모름 · "
          + (f"{left_out} · " if left_out else "") + f"{elapsed:.1f}초")


def set_grid(cfg, image, at="0,0", shot=False):
    """그림 위에서 보상을 읽을 칸을 정하는 창. at: 그림의 왼쪽 위의 화면 좌표. shot: 오버레이의 [보상 칸 정하기]가 찍은
    그림이라 창이 읽자마자 지운다(사용자의 스크린샷 파일은 지우지 않는다)."""
    from . import gridshot, settings
    from .grid import Grid
    from .gridpicker import pick_grid

    g = cfg["inventory_grid"]
    origin = tuple(int(v) for v in at.split(","))
    grid = pick_grid(image, Grid(g["x"], g["y"], g["pitch"], g["cols"], g["rows"]), origin,
                     (lambda: gridshot.discard(image)) if shot else None)
    if grid is None:
        print("취소했습니다. 설정은 그대로입니다.")
        return
    settings.save(None, {"inventory_grid": {
        "x": grid.x, "y": grid.y, "pitch": grid.pitch, "cols": grid.cols, "rows": grid.rows,
    }})
    print(f"보상을 읽을 칸을 저장했습니다: {grid.cols}열 x {grid.rows}행, "
          f"첫 칸 ({grid.x}, {grid.y}), 칸 간격 {grid.pitch}px")


def glyph_status_text(cfg):
    """설정 창의 '숫자 알려 주기' 줄. 지금 설정한 칸 크기에 기준 모양이 있는지와 분석을 미룬 캡처 수. 기록이 없으면 DB를
    만들지 않는다."""
    import sqlite3
    from . import marks_files
    db = None
    try:
        if os.path.exists(db_path()):
            db = sqlite3.connect(f"file:{db_path()}?mode=ro", uri=True)
        st = marks_files.status(db, cfg, ROOT)
    except sqlite3.Error:
        st = marks_files.status(None, cfg, ROOT)
    finally:
        if db is not None:
            db.close()
    cell = st["setting_cell"]
    here = next((c for c in st["cells"] if c["cell"] == cell), None)
    if here and here["source"] == "data":
        return f"칸 {cell}px: 숫자를 익혔습니다. 해상도를 바꿨으면 다시 알려 주세요."
    if here and here["source"] == "program":
        return f"칸 {cell}px: 프로그램에 든 것을 씁니다."
    if here and here["without"]:
        return (f"칸 {cell}px: 숫자를 읽지 않고 분석합니다(고른 설정). 보상의 아이템 종류만 나오고 개수·등급은 '모름'입니다. "
                "[알려 주기…]를 하면 개수를 읽습니다.")
    if st["waiting"]:
        return (f"칸 {cell}px: 아직 보상 개수를 읽지 못합니다(캡처 {st['waiting']}장이 계산을 기다림). "
                "[알려 주기…]로 캡처에 보이는 숫자를 한 번 알려 주세요.")
    if any(c["captures"] for c in st["cells"]):
        return f"칸 {cell}px: 아직 보상 개수를 읽지 못합니다. [알려 주기…]로 캡처에 보이는 숫자를 한 번 알려 주세요."
    return "아직 보상 개수를 읽지 못합니다. 보상을 몇 번 캡처한 뒤 [알려 주기…]로 숫자를 알려 주세요."


def open_glyphs(cfg):
    """편집 서버를 띄우고 통계 창에 [숫자 알려 주기]를 연다(이 PC 안. 밖으로 요청하지 않는다). 열었으면 True.
    설정 창의 [알려 주기…]와 오버레이의 [숫자 알려 주기](숨은 명령 open-glyphs)가 쓴다."""
    view = "#/glyphs"
    url, same = start_edit_server(view=view)
    if url:
        show_stats(url, cfg.get("stats_window"), reuse=same, view=view)
    return bool(url)


def setup(cfg, new_version=None):
    from . import settings
    from .gamedata import fetch_leagues
    from .setupwindow import open_setup

    def recording():
        """이 리그에 열린 묶음(기록 중)이면 그 id. 기록이 없으면 DB를 만들지 않는다."""
        if not os.path.exists(db_path()):
            return None
        store = Store(db_path(), cfg["league"])
        try:
            return store.open_batch()
        finally:
            store.db.close()

    changes = open_setup(None, cfg, lambda: fetch_leagues(cfg), recording,
                         (glyph_status_text(cfg), lambda: open_glyphs(cfg)),
                         new_version)
    if changes is None:
        print("취소했습니다. 설정은 그대로입니다.")
        return
    settings.save(None, changes)
    print("설정을 저장했습니다.")
    if changes["league"] != cfg["league"]:
        print("리그가 바뀌었습니다. 그 리그의 시세 항목은 프로그램이 받습니다"
              "(오버레이의 [설정]에서 바꿨으면 바로, 아니면 다음에 watch를 켤 때).")


def ask_which_data(err):
    """옛 data/와 새 데이터 폴더 양쪽에 기록이 있을 때 어느 쪽을 쓸지 묻는다. "old", "new", None(정하지 않음)."""
    try:
        import tkinter
        from tkinter import messagebox
        root = tkinter.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            answer = messagebox.askyesnocancel(
                "poe2-tracker: 기록이 두 곳에 있습니다",
                "\n".join(paths.conflict_lines(err)[1:5]) + "\n\n"
                "옛 폴더의 기록을 쓸까요?\n\n"
                "예: 옛 기록을 씁니다. 지금 새 폴더는 이름을 바꿔 옆에 둡니다(지우지 않음).\n"
                "아니요: 새 폴더를 그대로 씁니다. 옛 폴더는 그대로 두고 다시 묻지 않습니다.\n"
                "취소: 아무것도 바꾸지 않고 끝냅니다(다음에 실행할 때 다시 묻습니다).",
                parent=root)
        finally:
            root.destroy()
    except Exception as e:      # 창을 띄울 수 없는 환경: 콘솔 안내만
        print(f"  (고르는 창을 띄우지 못했습니다: {e})")
        return None
    return {True: "old", False: "new"}.get(answer)


def prepare_data_dir(ask=None):
    """명령마다 처음에 한 번: 저장소 밖 사본에서의 실행을 막고, 옛 data/를 데이터 폴더로 옮긴다(처음 한 번).
    양쪽에 기록이 있으면 사용자에게 묻고, 정하지 않으면 멈춘다(자동으로 합치지 않음)."""
    problem = paths.dev_copy_problem(ROOT, frozen=getattr(sys, "frozen", False))
    if problem:
        print(problem)
        sys.exit(1)
    old = os.path.join(ROOT, paths.OLD_NAME)
    try:
        try:
            paths.migrate_old(ROOT)     # 프로그램 폴더의 옛 data/를 데이터 폴더로(처음 한 번)
        except paths.Conflict as err:
            for line in paths.conflict_lines(err):
                print(line)
            choice = (ask or ask_which_data)(err)
            if choice == "old":
                paths.report(paths.use_old(err.old, err.new), err.old, err.new)
            elif choice == "new":
                paths.keep_new(err.old, err.new)
                print(f"새 폴더를 씁니다: {err.new}. 옛 폴더 {err.old}는 그대로 두었습니다.")
            else:
                print("정하지 않아 멈춥니다. 다시 실행하면 다시 묻습니다.")
                sys.exit(1)
    except paths.MigrationError as err:
        print(f"옛 data 폴더({old})를 새 데이터 폴더({paths.data_dir()})로 옮기지 못해 멈춥니다: {err}")
        print("  옛 폴더는 그대로입니다. 이 프로그램의 다른 창(예전 버전의 watch, 가이드 창)을 모두 끄고 다시 실행하세요.")
        sys.exit(1)


def quiet_stdio():
    """창 없는 실행 파일(poe2-tracker.exe)을 더블클릭하면 표준 출력·오류가 없다(None). print는 넘어가지만
    sys.stdout.reconfigure 같은 것이 멈추므로 버리는 파일로 바꾼다. 다른 프로그램이 출력을 이어 준 경우는 그대로다."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))


def default_args(argv, frozen):
    """명령 없이 실행했을 때(실행 파일을 더블클릭): watch로. (명령 줄, 더블클릭인지). 소스에서는 그대로(명령이 필요)."""
    if frozen and len(argv) == 1:
        return [argv[0], "watch"], True
    return argv, False


def first_run_setup(run=None):
    """더블클릭으로 처음 켰는데 이 PC의 설정(settings.json)이 없으면 설정 창(setup)을 먼저 띄워 닫을 때까지 기다린다.
    설정 창은 따로 프로세스로 띄운다(설정 창의 모듈을 watch에 불러오지 않게). 취소해도 watch는 기본값으로 켜진다
    (오버레이의 [설정]으로 나중에 정한다). 띄웠으면 True."""
    import subprocess
    from . import settings
    from .menu import CREATE_NO_WINDOW, command
    if settings.has_local():
        return False
    print("이 PC의 설정이 없어 설정 창을 먼저 띄웁니다.")
    try:
        (run or subprocess.run)(command("setup"), cwd=ROOT, stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
    except OSError as err:
        print(f"  설정 창을 띄우지 못했습니다: {err}. 오버레이의 [설정]에서 정하세요.")
    return True


def main():
    from . import __version__
    frozen = getattr(sys, "frozen", False)
    quiet_stdio()
    sys.argv, double_click = default_args(sys.argv, frozen)
    if len(sys.argv) > 1 and sys.argv[1] == "hotkey-helper":     # 관리자 권한 단축키 도우미(watch가 띄움, 숨김 명령)
        from .hotkey_helper import helper_main
        sys.exit(helper_main(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "apply-update":      # 새 버전의 폴더에서 watch가 띄움(숨김 명령). 데이터는 건드리지 않는다
        from .update_files import apply_main
        sys.exit(apply_main(sys.argv[2:]))
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    ap = argparse.ArgumentParser(prog=os.path.basename(sys.argv[0]) if frozen else "tracker")
    ap.add_argument("--version", action="version", version=f"poe2-tracker {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("watch")
    w.add_argument("--replay", action="store_true")
    w.add_argument("--image", help="시험용: 캡처 키를 누르면 화면 대신 이 스크린샷 PNG를 읽는다")
    w.add_argument("--no-overlay", action="store_true", help="게임 위에 오버레이 창을 띄우지 않는다")
    st = sub.add_parser("stats")
    st.add_argument("--no-open", action="store_true", help="HTML 파일을 만들기만 하고 열지 않는다")
    st.add_argument("--reanalyze", action="store_true", help="저장된 캡처를 모두 다시 분석한다")
    st.add_argument("--read-only", action="store_true", help="고칠 수 있는 화면(편집 서버) 대신 만든 파일을 그대로 연다")
    ss = sub.add_parser("stats-server", help=argparse.SUPPRESS)     # stats가 띄우는 편집 서버
    ss.add_argument("--foreground", action="store_true", help="출력을 이 콘솔에 남긴다(Ctrl+C로 끈다)")
    ss.add_argument("--view", default="", help=argparse.SUPPRESS)   # 떠 있던 통계 창이 옮겨 갈 화면
    u = sub.add_parser("update-data")
    u.add_argument("--auto", action="store_true", help=argparse.SUPPRESS)  # watch가 스스로 띄움: 못 받은 아이콘은 다시 요청하지 않음
    t = sub.add_parser("tablets", help="지금 묶음의 서판 보기")
    t.add_argument("--clear", action="store_true", help="열린 묶음(없으면 다음 묶음)의 서판을 지운다")
    s = sub.add_parser("scan")
    s.add_argument("--image", required=True, help="스크린샷 PNG 파일")
    s.add_argument("--grid", help="읽을 영역 첫 칸의 왼쪽 위 좌표 x,y (기본: 저장된 설정)")
    s.add_argument("--pitch", type=float, help="칸 간격 px (기본: 저장된 설정)")
    g = sub.add_parser("set-grid")
    g.add_argument("--image", required=True, help="인벤토리를 연 화면의 스크린샷 PNG 파일")
    g.add_argument("--at", default="0,0", help=argparse.SUPPRESS)       # 그림의 왼쪽 위의 화면 좌표
    g.add_argument("--shot", action="store_true", help=argparse.SUPPRESS)   # watch가 찍은 그림: 읽고 지운다
    su = sub.add_parser("setup")
    su.add_argument("--new-version", help=argparse.SUPPRESS)        # watch가 찾은 새 버전
    sub.add_parser("check-update", help=argparse.SUPPRESS)          # watch를 켤 때 한 번
    ac = sub.add_parser("analyze-capture", help=argparse.SUPPRESS)  # watch가 캡처 직후 띄움
    ac.add_argument("--capture", type=int, required=True)
    sub.add_parser("open-glyphs", help=argparse.SUPPRESS)           # 오버레이의 [숫자 알려 주기]
    p = sub.add_parser("analyze-waiting", help=argparse.SUPPRESS)   # 편집 서버가 숫자를 익힌 직후 띄운다
    p.add_argument("--cell", type=int, required=True)
    fu = sub.add_parser("fetch-update", help=argparse.SUPPRESS)     # 업데이트를 누를 때
    fu.add_argument("--info", required=True)
    args = ap.parse_args()
    prepare_data_dir()
    from . import settings
    if double_click:
        first_run_setup()
    cfg = settings.load(ROOT)
    if args.cmd == "watch":
        watch(cfg, args.replay, args.image, overlay=not args.no_overlay)
    elif args.cmd == "update-data":
        update_data(cfg, auto=args.auto)
    elif args.cmd == "tablets":
        tablets(cfg, args.clear)
    elif args.cmd == "setup":
        setup(cfg, args.new_version)
    elif args.cmd in ("check-update", "fetch-update"):
        from . import update_files
        from .filelog import FileLog
        log = FileLog(os.path.join(paths.path("logs"), "update.log"), warn=lambda text: None).write
        if args.cmd == "check-update":
            sys.exit(update_files.check_main(cfg, log))
        if not frozen:
            sys.exit("소스로 실행할 때는 스스로 바꾸지 않습니다.")
        sys.exit(update_files.fetch_main(cfg, json.loads(args.info), os.path.dirname(sys.executable), paths.path("update"), log))
    elif args.cmd == "analyze-capture":
        analyze_capture(cfg, args.capture)
    elif args.cmd == "analyze-waiting":
        analyze_waiting(cfg, args.cell)
    elif args.cmd == "open-glyphs":
        if not watch_has_quit() and not open_glyphs(cfg):
            sys.exit("숫자 알려 주기 화면을 열지 못했습니다. [통계]를 누른 뒤 [정리할 것]의 숫자 알려 주기로 가세요.")
    elif args.cmd == "set-grid":
        set_grid(cfg, args.image, args.at, args.shot)
    elif args.cmd == "scan":
        grid_xy = tuple(float(v) for v in args.grid.split(",")) if args.grid else None
        scan_image(cfg, args.image, grid_xy, args.pitch)
    elif args.cmd == "stats-server":
        edit_server(cfg, args.foreground, args.view)
    else:
        stats(cfg, not args.no_open, args.reanalyze, args.read_only)


if __name__ == "__main__":
    main()
