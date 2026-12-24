"""전역 단축키(Windows RegisterHotKey, 표준 라이브러리 ctypes).

- 키를 등록한 스레드가 GetMessage로 막혀서 기다린다. 키가 눌릴 때까지 CPU를 쓰지 않는다(폴링 없음).
- 키 하나가 눌리면 그 키의 처리 함수를 한 번 부른다. 처리하는 동안 들어온 단축키 메시지는 버린다.
  그래서 키를 누르고 있어 생기는 자동 반복이나 연타는 한 번으로 친다(MOD_NOREPEAT도 함께 쓴다).
- 이 모듈은 키를 받기만 한다. 게임에 보내는 입력은 등록 키를 처리할 때의 Ctrl+C 한 번뿐이고(send_copy, copykey.py, 사용자 결정
  2026-12-22), 받은 단축키 하나에 한 번만 보낼 수 있다(_pressed). 단추(call)나 이벤트로는 보내지 않는다.
- 키를 더하려면 bindings에 (이름, 키 조합, 처리 함수[, 묶음 이름])을 하나 더 넣으면 된다.
- 언제 Windows에 등록하는지는 wanted()가 정한다(사용자 결정 2026-12-09):
  - 게임 창이 맨 앞일 때만(game_class가 있을 때). 게임이 아니면 모든 키를 해제해 다른 프로그램이 그 키를 받게 한다.
  - 묶음 이름이 있는 키는 그 묶음이 켜져 있을 때만(set_group). "recording" = 기록 중.
  등록과 해제는 언제나 단축키 스레드 안에서 한다(RegisterHotKey는 부른 스레드에 묶인다). 다른 스레드에서 부르면
  단축키 스레드에 메시지를 보내 거기서 하게 한다.
- 맨 앞 창이 바뀌는 것은 SetWinEventHook(EVENT_SYSTEM_FOREGROUND, WINEVENT_OUTOFCONTEXT)로 이벤트를 받는다.
  주기적으로 확인하지 않는다. 콜백은 이 스레드의 GetMessage 안에서 불린다. 창 class 이름만 보고(GetClassNameW),
  게임 프로세스를 열거나 프로세스 정보를 읽지 않는다. 이 프로세스의 창(오버레이)이 맨 앞이 되면 상태를 바꾸지 않는다.
- 키를 바꾸는 창이 열려 있는 동안은 모든 키를 해제한다(suspend). 그 창이 다음 키를 받고, 시험 등록을 할 수 있게.
  rebind(): 바꾼 키를 다시 시작하지 않고 바로 쓴다.
- 관리자 권한 단축키 도우미(hotkey_helper.py)가 있으면(attach) 등록·해제·시험 등록을 도우미에 맡기고, 도우미가 받은 키를
  WM_REMOTE_KEY로 받아 WM_HOTKEY와 같게 처리한다. 무엇을 언제 등록할지는 그대로 여기서 정한다. 도우미가 끝나면 이
  프로세스에서 등록하는 방식으로 돌아가고 알린다(on_remote_lost).
- call(fn): 다른 스레드(오버레이 창)의 단추가 단축키와 같은 일을 단축키 스레드에서 하게 한다(Actions의 DB 연결이 이
  스레드 것이라서). 메시지 하나로 깨우므로 기다리는 동안 CPU를 쓰지 않는다. 부른 쪽은 결과를 기다리지 않는다.
"""
import ctypes
import os
import queue
import threading
import time
from ctypes import wintypes

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY, WM_QUIT, WM_APP = 0x0312, 0x0012, 0x8000
WM_SET_GROUP = WM_APP + 1   # wParam: 켜기 1/끄기 0, lParam: 묶음 번호
WM_CALL = WM_APP + 2        # call()로 넣은 함수를 실행
WM_REMOTE_KEY = WM_APP + 3  # 관리자 권한 단축키 도우미가 받은 키(wParam: 키 id). WM_HOTKEY와 같게 다룬다
WM_REMOTE_LOST = WM_APP + 4     # 도우미가 끝났다: 이 프로세스에서 등록하는 방식으로 돌아간다
PM_REMOVE = 0x1
EVENT_SYSTEM_FOREGROUND, WINEVENT_OUTOFCONTEXT = 0x0003, 0x0000

MODIFIERS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "win": MOD_WIN}
KEYS = {
    "pause": 0x13, "scrolllock": 0x91, "insert": 0x2D, "delete": 0x2E, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "space": 0x20,
    **{f"f{n}": 0x6F + n for n in range(1, 25)},
    **{f"num{n}": 0x60 + n for n in range(10)},
    **{chr(c).lower(): c for c in range(ord("A"), ord("Z") + 1)},
    **{str(n): 0x30 + n for n in range(10)},
}

WINEVENTPROC = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND, wintypes.LONG,
                                  wintypes.LONG, wintypes.DWORD, wintypes.DWORD)


def parse_key(spec):
    """'Ctrl+F9' 같은 글을 (수정 키 비트, 가상 키 코드)로. 알 수 없으면 ValueError."""
    parts = [p.strip().lower() for p in spec.split("+") if p.strip()]
    if not parts:
        raise ValueError(f"키 조합이 비어 있습니다: {spec!r}")
    mods = 0
    for p in parts[:-1]:
        if p not in MODIFIERS:
            raise ValueError(f"알 수 없는 수정 키 {p!r} ({spec})")
        mods |= MODIFIERS[p]
    if parts[-1] not in KEYS:
        raise ValueError(f"알 수 없는 키 {parts[-1]!r} ({spec})")
    return mods, KEYS[parts[-1]]


ERROR_HOTKEY_ALREADY_REGISTERED = 1409
LOG_LIMIT = (20, 60.0)      # 등록 상태 줄은 60초에 20줄까지(Alt+Tab을 빠르게 오갈 때 콘솔이 넘치지 않게)


def error_text(code):
    if code == ERROR_HOTKEY_ALREADY_REGISTERED:
        return f"Windows 오류 {code}: 다른 프로그램이 이미 등록한 키"
    return f"Windows 오류 {code}"


def wanted(group, game_front, groups_on, suspended=False):
    """그 키를 지금 Windows에 등록해 둘지. game_front: 게임이 맨 앞인지(None이면 게임을 따지지 않음).
    group: 키의 묶음 이름(None이면 늘), groups_on: 켜진 묶음들. suspended: 키를 바꾸는 창이 열려 있음."""
    if suspended or game_front is False:
        return False
    return group is None or group in groups_on


def front_after(class_name, own, game_class, previous):
    """맨 앞 창이 바뀌었을 때 '게임이 맨 앞인지'의 새 값. 이 프로세스의 창(오버레이·확인 창)이면 그대로 둔다."""
    if class_name == game_class:
        return True
    if own:
        return previous
    return False


def window_class(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32 = ctypes.WinDLL("user32")
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    return buf.value if hwnd and user32.GetClassNameW(hwnd, buf, 256) else ""


def own_window(hwnd):
    """이 프로세스의 창인지(창이 속한 프로세스 번호만 본다. 프로세스를 열지 않는다)."""
    if not hwnd:
        return False
    user32 = ctypes.WinDLL("user32")
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid()


TRIAL_ID = 0xBFF0


def can_register(spec):
    """spec을 지금 등록할 수 있는지 한 번 등록해 보고 바로 해제한다(다른 프로그램이 쓰는 키인지 알아보려고).
    키를 바꾸는 창에서 사용자가 키를 눌렀을 때만 부른다."""
    mods, vk = parse_key(spec)
    user32 = ctypes.windll.user32
    if not user32.RegisterHotKey(None, TRIAL_ID, mods | MOD_NOREPEAT, vk):
        return False
    user32.UnregisterHotKey(None, TRIAL_ID)
    return True


class HotkeyLoop:
    """bindings: [(이름, 키 조합, 처리 함수[, 묶음 이름])]. start()로 따로 스레드를 띄워 기다린다.
    groups_on: 처음부터 켜 둘 묶음 이름들. game_class: 게임 창의 class 이름(없으면 게임을 따지지 않음).
    on_front(bool): 게임이 맨 앞인지가 바뀌면(시작할 때 한 번 포함) 이 스레드에서 부른다."""

    def __init__(self, bindings, log=print, on_start=None, groups_on=(), game_class=None, on_front=None,
                 on_fail=None, on_keys=None):
        self.bindings = [tuple(b) + (None,) * (4 - len(b)) for b in bindings]
        self.log = log
        self.on_start = on_start or (lambda: None)
        self.thread = None
        self.thread_id = None
        self.ready = threading.Event()
        self.registered = []    # 지금 Windows에 등록된 (이름, 키 조합)
        self.failed = set()     # 등록하지 못한 키 이름(잘못 쓴 키, 다른 프로그램이 쓰는 키)
        self.dropped = 0        # 처리 중에 들어와 버린 단축키 수
        self.groups = sorted({b[3] for b in self.bindings if b[3]})
        self.groups_on = set(groups_on)
        self.game_class = game_class or None
        self.game_front = None if self.game_class is None else False
        self.on_front = on_front or (lambda front: None)
        self.on_fail = on_fail or (lambda name, spec, text: None)   # 등록 실패(상태가 바뀔 때). 오버레이에 알린다
        # 등록 상태 {이름: (키, True 등록됨/False 실패/None 쉬는 중, 오류 코드)}가 바뀔 때마다 부른다
        self.on_keys = on_keys or (lambda results: None)
        self.results = {}       # 키마다 (키, 등록됨 True/실패 False/쉬는 중 None, 오류 코드)
        self._errors = {}       # 마지막 등록 실패의 오류 코드
        self._reported = None   # 마지막으로 콘솔에 알린 상태
        self._log_times = []
        self._behind = False    # 줄 수 제한 때문에 지금 상태를 콘솔에 찍지 못했다(제한이 풀린 뒤 첫 기회에 찍는다)
        self.clock = time.monotonic
        self.switches = 0       # 게임이 맨 앞인지가 바뀐 횟수
        self.front_class = None     # 마지막으로 맨 앞이 된 창의 class 이름(진단 줄에 쓴다. ""이면 맨 앞 창 없음)
        self.suspended = False
        self._handlers = {}     # 등록된 id -> (이름, 처리 함수)
        self._user32 = None
        self._calls = queue.SimpleQueue()
        self._hook = None
        self._hook_proc = None
        self.remote = None          # 관리자 권한 단축키 도우미(hotkey_helper.Link). 없으면 이 프로세스에서 등록
        self.helper = None          # 띄운 도우미. 놓은 뒤에도 끝났는지 보려고 둔다(helper_gone)
        self.on_remote_lost = None  # 도우미가 끝나 이 프로세스로 돌아왔을 때 알릴 곳(글 하나)
        self._lost_why = None
        self.copy_on = False        # 설정 register_sends_copy: 등록 키가 게임에 Ctrl+C를 보낼지
        self.local_copy = False     # 도우미 없이 이 프로세스에서 보내도 되는지(관리자 권한으로 켠 watch)
        self.copy_name = None       # Ctrl+C를 보낼 수 있는 단축키의 이름(등록 키). 다른 단축키로는 보내지 않는다
        self._pressed = None        # 지금 처리 중인 단축키의 id. Ctrl+C를 보내면 지운다(키 1회 = 많아야 1번)

    def attach(self, link, on_lost=None):
        """도우미에 등록을 맡긴다. start() 전에 부른다."""
        self.remote = self.helper = link
        self.on_remote_lost = on_lost

        def key(n):
            if self.thread_id:
                ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_REMOTE_KEY, n, 0)

        def lost(why):
            self._lost_why = why
            if self.thread_id:
                ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_REMOTE_LOST, 0, 0)
        link.on_key, link.on_lost = key, lost
        return self

    def _drop_remote(self, why=None):
        """도우미를 놓고 이 프로세스에서 등록하는 방식으로 돌아간다(단축키 스레드에서). 도우미의 등록은 도우미와 함께 없어졌다."""
        if self.remote is None:
            return
        link, self.remote = self.remote, None
        try:
            link.close()
        except Exception:
            pass
        self._handlers.clear()
        self.registered = []
        self._reported = None
        text = (f"{why or self._lost_why or '관리자 권한 단축키 도우미가 끝났습니다'}. 이 프로그램이 직접 단축키를 받습니다. "
                "게임 안에서 F3·F4가 안 될 수 있습니다")
        self.log(f"[단축키] {text}")
        if self.on_remote_lost:
            try:
                self.on_remote_lost(text)
            except Exception as err:
                self.log(f"[단축키] 알림 오류: {err!r}")

    def can_register(self, spec):
        """키 바꾸는 창의 시험 등록. 도우미가 있으면 도우미에서(실제로 쓸 곳과 같은 권한으로) 해 본다. 단축키 스레드에서."""
        if self.remote is not None:
            mods, vk = parse_key(spec)
            ok = self.remote.trial(mods, vk)
            if ok is not None:
                return ok
            self._drop_remote()
        return can_register(spec)

    def can_send_copy(self):
        """등록 키가 Ctrl+C를 보내는 방식인지. 게임 창을 가릴 수 없거나(game_class 없음) 게임과 같은 권한이 아니면 보내지
        않는다: 게임이 관리자 권한이면 일반 권한의 SendInput은 조용히 막힌다."""
        return bool(self.copy_on and self.game_class and (self.remote is not None or self.local_copy))

    def send_copy(self):
        """지금 처리 중인 단축키에 대해 게임에 Ctrl+C를 한 번 보낸다(단축키 스레드의 처리 함수 안에서만). copykey의 결과,
        "lost"(도우미가 답하지 않음), None(보내지 않는 방식이거나 이 누름에 이미 보냄)."""
        n, self._pressed = self._pressed, None
        if n is None or self.bindings[n - 1][0] != self.copy_name or not self.can_send_copy():
            return None
        if self.remote is not None:
            return self.remote.copy(n, self.game_class) or "lost"      # 보냈는지 모르므로 여기서 다시 보내지 않는다
        from .copykey import send_copy
        return send_copy(self.game_class)

    def start(self):
        self.thread = threading.Thread(target=self._run, name="hotkeys", daemon=True)
        self.thread.start()
        self.ready.wait()
        return self

    def stop(self):
        if self.thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
        if self.thread:
            self.thread.join(5)

    def helper_gone(self, seconds):
        """stop() 뒤에 도우미 프로세스가 끝나기를 기다린다. 띄운 적이 없거나 끝났으면 True."""
        return self.helper is None or self.helper.gone.wait(seconds)

    def call(self, fn, name="단추"):
        """fn을 단축키 스레드에서 한 번 실행한다(기다리지 않음). 스레드가 없으면 False."""
        if not self.thread_id:
            return False
        self._calls.put((name, fn))
        return bool(ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_CALL, 0, 0))

    def set_group(self, group, on):
        """묶음의 키를 켜거나 끈다. 단축키 스레드 밖에서 부르면 그 스레드에 맡긴다."""
        if threading.get_ident() == getattr(self.thread, "ident", None):
            self._apply_group(group, on)
        elif self.thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_SET_GROUP, int(bool(on)),
                                                    self.groups.index(group))
        else:
            (self.groups_on.add if on else self.groups_on.discard)(group)

    def _register(self, n, name, spec, handler):
        try:
            mods, vk = parse_key(spec)
        except ValueError as err:
            if name not in self.failed:
                self.log(f"[단축키] {name}: {err}")
            self.failed.add(name)
            return
        if self.remote is not None:
            extra = {"copy": True} if name == self.copy_name else {}
            result = self.remote.register(n, mods, vk, **extra)
            if result is None:          # 도우미가 없어졌다: 이 프로세스에서 등록한다
                self._drop_remote()
            elif not result[0]:
                self.failed.add(name)
                self._errors[name] = result[1]
                return
        if self.remote is None and not self._user32.RegisterHotKey(None, n, mods | MOD_NOREPEAT, vk):
            # 다른 오버레이 프로그램(가격 검색 등)과 같이 쓰므로 조용히 넘어가지 않는다. 알리는 것은 _sync에서
            # (등록 상태가 바뀔 때마다)
            self.failed.add(name)
            self._errors[name] = self._last_error()
            return
        self.failed.discard(name)
        self._handlers[n] = (name, handler)
        self.registered.append((name, spec))

    def _last_error(self):
        get = getattr(self._user32, "last_error", None)     # 시험용 가짜
        if get is not None:
            return get
        return ctypes.get_last_error()

    def _unregister(self, n):
        if n in self._handlers:
            if self.remote is not None:
                self.remote.unregister(n)
            else:
                self._user32.UnregisterHotKey(None, n)
            name, _ = self._handlers.pop(n)
            self.registered = [r for r in self.registered if r[0] != name]

    def _sync(self):
        """wanted()에 맞게 등록하고 해제한다. 등록 상태가 바뀌면(기록 켜기·끄기, 게임 앞·뒤, 키 바꾸기) 콘솔에 한 줄
        남기고 on_keys로 알린다. 실제 게임에서 F3·F4가 안 먹을 때 원인을 가르려는 진단이다(docs/overlay.md)."""
        results = {}
        remote = self.remote
        for n, (name, spec, handler, group) in enumerate(self.bindings, 1):
            if wanted(group, self.game_front, self.groups_on, self.suspended):
                if n not in self._handlers:
                    self._register(n, name, spec, handler)
                results[name] = (spec, True, 0) if n in self._handlers else (spec, False, self._errors.get(name, 0))
            else:
                self._unregister(n)
                results[name] = (spec, None, 0)     # 쉬는 중(게임이 앞에 없음, 기록 꺼짐, 키 바꾸는 중)
        if remote is not None and self.remote is None:
            return self._sync()     # 도중에 도우미가 없어졌다: 앞서 도우미에 맡긴 키까지 이 프로세스에서 다시
        self.results = results
        state = (self.game_front, "recording" in self.groups_on, self.suspended, results)
        if state != self._reported:
            self._reported = state
            self._report(results)
        elif self._behind:
            self._log_state(results)       # 줄 수 제한으로 못 찍은 지금 상태(타이머 없이, 다음 기회에)

    def _handle(self, n):
        """단축키 n을 받았다. 받았다는 줄(진단)을 남기고 처리한다. 이 줄이 없으면 Windows가 이 키를 우리에게 주지
        않은 것이다(다른 프로그램의 키보드 훅이 먹었거나, 등록돼 있지 않았음)."""
        name, handler = self._handlers[n]
        if self._behind:
            self._log_state(self.results)      # 줄 수 제한으로 못 찍은 지금 상태
        self.log(f"[단축키] {dict(self.registered).get(name, name)} 받음")
        self._pressed = n
        try:
            handler()
        except Exception as err:    # 처리 중 오류로 단축키가 멈추지 않게 한다
            self.log(f"[단축키] {name} 처리 중 오류: {err!r}")
        finally:
            self._pressed = None

    def _where(self):
        if self.suspended:
            return "키 바꾸는 중"
        where = {True: "게임 앞", False: "게임 뒤", None: "게임 무관"}[self.game_front]
        return where + (" · 기록 중" if "recording" in self.groups_on else " · 기록 꺼짐")

    def _may_log(self):
        """등록 상태 줄을 지금 찍어도 되는지(60초에 20줄까지). 찍을 수 있으면 센다."""
        now = self.clock()
        self._log_times = [t for t in self._log_times if now - t < LOG_LIMIT[1]]
        if len(self._log_times) < LOG_LIMIT[0]:
            self._log_times.append(now)
            return True
        return False

    def _log_state(self, results):
        """지금 등록 상태를 콘솔에 남긴다. 줄 수 제한에 걸리면 한 번 알리고, 다음 기회(상태 변화, 키 받음)에 다시 본다."""
        if self._may_log():
            self._behind = False
            held = [spec for spec, ok, _ in results.values() if ok]
            failed = [spec for spec, ok, _ in results.values() if ok is False]
            line = f"[단축키] 등록된 키: {', '.join(held) or '없음'}"
            if failed:
                line += f" / 등록 못 함: {', '.join(failed)}"
            if self.game_front is False:
                line += f" (게임이 앞에 없어 단축키를 쉬고 있습니다{self._front_note()})"
            else:
                line += f" ({self._where()})"
            self.log(line)
            for name, (spec, ok, code) in results.items():
                if ok is False:
                    self.log(f"[단축키] {spec}을(를) 다른 프로그램이 쓰고 있어 등록하지 못했습니다({name}, "
                             f"{error_text(code)}). 오버레이의 단축키에서(또는 데이터 폴더의 settings.json의 hotkeys에서) "
                             "다른 키로 바꾸세요.")
        elif not self._behind:
            self._behind = True
            self.log("[단축키] 등록 상태가 자주 바뀌어 1분 동안 줄을 줄입니다. 그 뒤 첫 변화나 키를 받을 때 지금 상태를 남깁니다.")

    def _front_note(self):
        """게임 대신 맨 앞에 있는 창(class 이름만). 무엇이 게임에서 포커스를 가져갔는지 가르려는 진단이다."""
        if self.front_class is None:
            return ""
        return f" · 맨 앞 창: {self.front_class}" if self.front_class else " · 맨 앞 창 없음"

    def _report(self, results):
        self._log_state(results)
        for name, (spec, ok, code) in results.items():
            if ok is False:
                try:
                    self.on_fail(name, spec, f"{spec}을(를) 다른 프로그램이 쓰고 있습니다. 단축키에서 바꾸세요.")
                except Exception as err:
                    self.log(f"[단축키] 알림 오류: {err!r}")
        try:
            self.on_keys(dict(results))
        except Exception as err:
            self.log(f"[단축키] 알림 오류: {err!r}")

    def suspend(self, on):
        """모든 키를 잠시 해제한다(키를 바꾸는 창). 단축키 스레드에서 부른다(call로)."""
        self.suspended = bool(on)
        self._sync()

    def rebind(self, name, spec):
        """이름이 name인 키를 spec으로 바꾼다. 단축키 스레드에서 부른다(call로)."""
        for n, (bname, old, handler, group) in enumerate(self.bindings, 1):
            if bname == name:
                self._unregister(n)
                self.failed.discard(name)
                self.bindings[n - 1] = (bname, spec, handler, group)
        self._sync()

    def _apply_group(self, group, on):
        (self.groups_on.add if on else self.groups_on.discard)(group)
        self._sync()

    def foreground_changed(self, hwnd):
        """맨 앞 창이 hwnd로 바뀌었다(훅 콜백, 시작할 때 한 번). 단축키 스레드에서만 부른다."""
        if self.game_class is None:
            return
        name = window_class(hwnd)
        own = own_window(hwnd)
        front = front_after(name, own, self.game_class, self.game_front)
        if not own:
            self.front_class = name
        if front == self.game_front:
            return
        self.game_front = front
        self.switches += 1
        self._sync()
        try:
            self.on_front(front)
        except Exception as err:
            self.log(f"[단축키] 게임 창 알림 오류: {err!r}")

    def _install_hook(self, user32):
        user32.SetWinEventHook.restype = wintypes.HANDLE
        user32.SetWinEventHook.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, WINEVENTPROC,
                                           wintypes.DWORD, wintypes.DWORD, wintypes.DWORD]
        user32.GetForegroundWindow.restype = wintypes.HWND

        def proc(hook, event, hwnd, id_object, id_child, thread, time_ms):
            self.foreground_changed(hwnd)

        self._hook_proc = WINEVENTPROC(proc)        # 콜백 객체를 붙잡아 둔다(지워지면 안 된다)
        self._hook = user32.SetWinEventHook(EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND, None,
                                            self._hook_proc, 0, 0, WINEVENT_OUTOFCONTEXT)
        if not self._hook:
            self.log("[단축키] 맨 앞 창 알림을 받지 못합니다. 게임이 앞에 있는지와 상관없이 단축키를 받습니다.")
            self.game_class = None
            self.game_front = None
            try:
                self.on_front(True)
            except Exception as err:
                self.log(f"[단축키] 게임 창 알림 오류: {err!r}")
            return
        # 시작할 때 한 번 지금 맨 앞 창으로 정한다(처음 값 False와 같아도 알린다)
        hwnd = user32.GetForegroundWindow()
        name, own = window_class(hwnd), own_window(hwnd)
        front = front_after(name, own, self.game_class, False)
        if not own:
            self.front_class = name
        self.game_front = front
        try:
            self.on_front(front)
        except Exception as err:
            self.log(f"[단축키] 게임 창 알림 오류: {err!r}")

    def _run(self):
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT,
                                        wintypes.UINT, wintypes.UINT]
        self.thread_id = kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        # 메시지 큐는 스레드가 메시지 함수를 처음 부를 때 생긴다. 등록 전에 만들어 둔다.
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)    # 등록 실패의 오류 코드를 남기려고
        if self.game_class is not None:
            self._install_hook(ctypes.WinDLL("user32"))
        self._sync()
        try:
            self.on_start()
        finally:
            self.ready.set()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:     # 막혀서 기다린다
                if msg.message == WM_SET_GROUP and 0 <= msg.lParam < len(self.groups):
                    self._apply_group(self.groups[msg.lParam], bool(msg.wParam))
                    continue
                if msg.message == WM_CALL:
                    try:
                        name, fn = self._calls.get_nowait()
                    except queue.Empty:
                        continue
                    try:
                        fn()
                    except Exception as err:
                        self.log(f"[단축키] {name} 처리 중 오류: {err!r}")
                    continue
                if msg.message == WM_REMOTE_LOST:
                    self._drop_remote()
                    self._sync()
                    continue
                if msg.message not in (WM_HOTKEY, WM_REMOTE_KEY) or msg.wParam not in self._handlers:
                    continue
                self._handle(msg.wParam)
                # 처리하는 동안 쌓인 단축키(자동 반복, 연타)는 실행하지 않고 버린다
                for kind in (WM_HOTKEY, WM_REMOTE_KEY):
                    while user32.PeekMessageW(ctypes.byref(msg), None, kind, kind, PM_REMOVE):
                        self.dropped += 1
        finally:
            for n in list(self._handlers):
                self._unregister(n)
            if self.remote is not None:
                self.remote.close()
            if self._hook:
                ctypes.WinDLL("user32").UnhookWinEvent(wintypes.HANDLE(self._hook))
