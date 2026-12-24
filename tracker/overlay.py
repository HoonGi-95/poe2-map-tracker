"""오버레이 창(tkinter, 표준 라이브러리). watch가 게임 위에 띄우는 작은 창이다. 보일 내용은 overlay_view가 만든다.

지키는 것
- 포커스를 가져가지 않는다: 창에 WS_EX_NOACTIVATE와 WS_EX_TOOLWINDOW(작업 표시줄에 안 보임)를 준다. 처음 띄운 뒤에는
  창을 보이고 숨기는 데 ShowWindow를 쓰지 않고 투명도(0이면 안 보임)와 WS_EX_TRANSPARENT(클릭이 아래로 지나감)를 바꾼다.
  예외는 키를 바꾸는 창(KeyCapture) 하나다: 키를 받아야 하므로 사용자가 [바꾸기]를 눌렀을 때만 보통 창으로 뜬다.
- 화면·클립보드를 읽지 않는다. 단추 하나를 누르면 그 동작을 한 번 한다(단축키와 같은 함수를 단축키 스레드에서).
- 캡처에 찍히지 않는다: 캡처 키를 누르면 보상 칸과 겹치는 동안 투명도를 0으로 했다가(DwmFlush로 화면이 다시 그려진
  뒤 복사) 되돌린다(capture_guard).
- 다른 스레드에서 오는 일은 Bridge로 넘긴다: 큐에 넣고 event_generate(when='tail')로 메인 스레드를 깨운다. 주기적으로
  확인하지 않는다. 화면 갱신용 타이머는 알림 창 닫기와 저절로 접기에 쓰는 한 번짜리(after)뿐이다.
- 게임이 맨 앞이 아니면 숨는다(hotkeys의 맨 앞 창 알림).
"""
import contextlib
import ctypes
import queue
import threading
import tkinter as tk
import tkinter.font as tkfont
from ctypes import wintypes

from . import keyspec
from . import overlay_view as view
from . import value_view
from .overlay_help import draw_help
from .overlay_master import MasterRow
from .overlay_regex import RegexBox
from .reminder import CaptureReminder

C = view.COLORS
FONT = ("Malgun Gothic", 9)
BOLD = ("Malgun Gothic", 9, "bold")
TITLE = ("Malgun Gothic", 10, "bold")
SMALL = ("Malgun Gothic", 8)
HEAD = ("Malgun Gothic", 12, "bold")
BOX_TITLE = ("Malgun Gothic", 11, "bold")
BUTTON = ("Malgun Gothic", 10)
PRIMARY = ("Malgun Gothic", 10, "bold")
PANEL_WIDTH = 252            # 펼친 창 안쪽의 폭(96dpi 픽셀, 화면 배율에 맞춰 늘린다)

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TRANSPARENT = 0x08000000, 0x00000080, 0x00000020

NOTICE_WIDTH = 160           # [더 보기]의 마지막 알림에 보일 글자 수(폭에 맞춰 줄을 바꾼다)
KEY_COLOR = "#010203"        # 접힌 아이콘의 바탕: 이 색은 투명(-transparentcolor)이라 아이콘 모양만 보인다
ICON_SIZE = (44, 44)         # 접힌 창의 크기(캔버스 40 + 여백)
MONITORINFO_SIZE = 40


def monitor_of(x, y):
    """(x, y)가 있는(없으면 가장 가까운) 모니터의 영역 (x, y, w, h). 펼칠 방향과 화면 안쪽을 정하는 데 쓴다."""
    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]
    user32 = ctypes.WinDLL("user32")
    user32.MonitorFromPoint.restype = wintypes.HANDLE
    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    handle = user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)     # MONITOR_DEFAULTTONEAREST
    if not handle or not user32.GetMonitorInfoW(handle, ctypes.byref(info)):
        return 0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    r = info.rcMonitor
    return r.left, r.top, r.right - r.left, r.bottom - r.top


# 설정 창에서 바꾸는 overlay 설정: 알림 띠, 아이콘 오른쪽 클릭 캡처, 캡처한 뒤 저장할지 묻기, 캡처한 판의 가치 보이기
REMINDER_KEYS = ("capture_banner", "next_step", "icon_capture", "capture_confirm", "capture_value")
ACTIONS = (("toggle", "기록 켜기·끄기"), ("capture", "캡처"), ("register", "서판·경로석 등록"))


def _user32():
    u = ctypes.WinDLL("user32")
    u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    return u


def window_handle(win):
    """tkinter 창의 바깥(wrapper) 창 핸들."""
    win.update_idletasks()
    return int(win.wm_frame(), 16)


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
WH_CBT, HCBT_ACTIVATE = 5, 5


@contextlib.contextmanager
def no_activation():
    """이 스레드의 창이 활성화되지 않게 막는다(이 스레드에만 거는 WH_CBT 훅. 다른 프로세스에 걸지 않는다).
    tkinter는 스레드에서 처음 만드는 창을 숨겨 두어도 활성화하고, 그러면 게임에서 포커스를 가져간다(이 PC에서 확인:
    withdraw한 Tk 창도 첫 update_idletasks에서 활성 창이 되었다). 창을 만들 때만 건다."""
    user32 = ctypes.WinDLL("user32")
    user32.SetWindowsHookExW.restype = wintypes.HANDLE
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    user32.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]

    def proc(code, wparam, lparam):
        if code == HCBT_ACTIVATE:
            return 1        # 활성화하지 않음
        return user32.CallNextHookEx(None, code, wparam, lparam)

    callback = HOOKPROC(proc)
    hook = user32.SetWindowsHookExW(WH_CBT, callback, None, ctypes.windll.kernel32.GetCurrentThreadId())
    try:
        yield bool(hook)
    finally:
        if hook:
            user32.UnhookWindowsHookEx(hook)


def prepare_window(win):
    """창을 화면에 내기 전에 테두리 없음, 맨 위, 투명도 0으로 두고 WS_EX_NOACTIVATE·TOOLWINDOW·TRANSPARENT를 준다.
    tkinter 창은 처음 화면에 낼 때 포커스를 가져가므로(이 PC에서 확인), 그 전에 바깥 창에 스타일을 주어야 한다.
    바깥 창 핸들을 돌려준다. 화면에 내는 것은 부르는 쪽이 deiconify로."""
    win.withdraw()
    win.overrideredirect(True)
    win.attributes("-alpha", 0.0)
    win.attributes("-topmost", True)
    win.update_idletasks()
    hwnd = int(win.wm_frame(), 16)
    set_exstyle(hwnd, add=WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT)
    return hwnd


def set_exstyle(hwnd, add=0, remove=0):
    u = _user32()
    style = u.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    new = (style | add) & ~remove
    if new != style:
        u.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, new)
    return new


def exstyle(hwnd):
    return _user32().GetWindowLongPtrW(hwnd, GWL_EXSTYLE)


def dwm_flush():
    """화면 합성이 한 번 끝날 때까지 기다린다(숨긴 창이 실제로 화면에서 사라진 뒤 복사하려고)."""
    try:
        return ctypes.WinDLL("dwmapi").DwmFlush() == 0
    except OSError:
        return False


class Bridge:
    """다른 스레드에서 Tk(메인 스레드)로 일을 넘긴다. 메인 루프가 돌기 전에 온 것은 모아 두었다가 시작할 때 한다.
    event_generate는 메인 스레드가 처리할 때까지 부른 스레드를 잡아 두므로, 메인 스레드는 다른 스레드를 기다리지 않는다."""

    EVENT = "<<poe2-tracker>>"

    def __init__(self, root, log=print):
        self.root = root
        self.log = log
        self.q = queue.SimpleQueue()
        self.lock = threading.Lock()
        self.ready = False
        self.closed = False
        root.bind(self.EVENT, self._drain)
        root.after(0, self._start)

    def _start(self):
        with self.lock:
            self.ready = True
        self._drain()

    def post(self, fn, *args):
        if self.closed:
            return
        self.q.put((fn, args))
        with self.lock:
            ready = self.ready
        if not ready:
            return
        if threading.current_thread() is threading.main_thread():
            self._drain()
            return
        try:
            self.root.event_generate(self.EVENT, when="tail")
        except (RuntimeError, tk.TclError):     # 메인 루프가 끝남
            pass

    def _drain(self, event=None):
        while True:
            try:
                fn, args = self.q.get_nowait()
            except queue.Empty:
                return
            try:
                fn(*args)
            except Exception as err:
                self.log(f"[오버레이] 처리 중 오류: {err!r}")

    def close(self):
        self.closed = True


def capture_guard(overlay, bridge, region_of):
    """캡처 키가 화면을 복사하는 동안 오버레이가 보상 칸과 겹치면 숨긴다. region_of(grid) -> (x, y, w, h) 또는 None.
    숨기지 못하면 복사하지 않는다(다시 시도하지 않음)."""

    @contextlib.contextmanager
    def guard(grid):
        region = region_of(grid)
        if region is None or not any(view.overlaps(r, region) for r in overlay.rects):
            yield
            return
        done = threading.Event()
        bridge.post(overlay.hide_for_capture, done)
        if not done.wait(2.0):
            raise RuntimeError("오버레이를 숨기지 못해 캡처하지 않았습니다. 다시 누르세요.")
        dwm_flush()
        dwm_flush()
        try:
            yield
        finally:
            shown = threading.Event()
            bridge.post(lambda: (overlay.show_after_capture(), shown.set()))
            shown.wait(2.0)     # 다음 캡처가 '숨어 있음'을 보고 숨기기를 건너뛰지 않게 다시 보인 뒤에 돌아간다

    return guard


def _button(parent, text, command, tone="text", width=None):
    return tk.Button(parent, text=text, command=command, font=FONT, relief="flat", bd=0, takefocus=0,
                     bg=C["btn"], fg=C[tone], activebackground=C["line"], activeforeground=C["gold2"],
                     disabledforeground=C["text3"], highlightthickness=1, highlightbackground=C["btn_line"],
                     padx=6, pady=1, cursor="hand2", width=width)


def link(parent, text, command):
    """작은 글 단추(밑줄)."""
    btn = tk.Button(parent, text=text, command=command, font=SMALL + ("underline",), relief="flat", bd=0, takefocus=0,
                    bg=parent["bg"], fg=C["text2"], activebackground=parent["bg"], activeforeground=C["gold2"],
                    highlightthickness=0, padx=0, pady=0, cursor="hand2")
    return btn


def _show(widget, on):
    """grid로 놓은 위젯을 숨기거나 다시 보인다(다시 만들지 않는다)."""
    if on:
        widget.grid()
    else:
        widget.grid_remove()


class Overlay:
    """settings: config의 overlay. keys: {"toggle", "capture", "register"}의 지금 키. commands: 단추가 부를 함수
    ({toggle, capture, register, cancel(undo), yes, no, suspend(bool)}. 단축키 스레드로 넘기는 것은 부르는 쪽 몫).
    commands에 stats·settings가 있으면 [통계]와 [더 보기] 안의 [설정]을 둔다(set_menu로 도는 중인지 알린다).
    commands에 grid가 있으면 [더 보기] 안에 [보상 칸 정하기]를 둔다(누를 때 화면을 한 번 복사한다).
    commands에 regexes(목록 읽기)와 copy_regex(글)가 있으면 [더 보기] 안에 [정규식]을 둔다(overlay_regex.py).
    commands에 quit이 있으면 [더 보기] 안에 [프로그램 끝내기]를 둔다(잃는 것이 있으면 한 번 묻고 quit()을 부른다, request_quit).
    commands의 capture_icon은 반짝이는 아이콘의 오른쪽 클릭이(reminder.py), keep_capture·discard_capture·ask_capture(bool)는
    캡처한 뒤의 "저장할까요?"가 부른다.
    banner_area() -> (게임 창의 (x, y, w, h) 또는 None, 보상을 읽을 칸의 (x, y, w, h) 또는 None): 알림 띠를 둘 자리.
    commands에 master(id)가 있으면 작은 글 줄 아래에 대가 줄을 둔다.
    commands의 yes·no는 등록 키가 묻는 것(actions._ask)의 답이다.
    commands에 glyphs가 있으면 숫자를 익히지 않아 값을 못 낼 때 [숫자 알려 주기]를 둔다.
    save(changes): 이 PC의 설정에 저장. change_key(action, spec): 키를 바꿈.
    trial_register(spec, done): 지금 등록할 수 있는지 알아보고 done(bool)을 메인 스레드에서 부른다. 우리 키를 해제한
    뒤에(단축키 스레드에서 suspend 다음 차례로) 시험해야 우리 키를 '다른 프로그램의 키'로 잘못 보지 않는다.
    defaults: 기본 키. reserved: {키: 거절 이유}."""

    def __init__(self, root, settings, keys, commands, save, change_key=None, trial_register=None,
                 defaults=None, reserved=None, reminder_runs=10, bounds=None, keep_inside=True, front=True,
                 monitor=None, banner_area=None):
        self.root = root
        self.s = dict(settings)
        self.keys = dict(keys)
        self.commands = commands
        self.save = save
        self.change_key = change_key or (lambda action, spec: None)
        self.trial_register = trial_register or (lambda spec, done: done(True))
        self.defaults = dict(defaults or keys)
        self.reserved = dict(reserved or {})
        self.reminders = view.Reminders(reminder_runs)
        self.reminder_runs = reminder_runs
        self.status = None
        self.front = bool(front)    # 게임 창이 맨 앞인지(아니면 숨음)
        self.capture_hidden = False
        self.expanded = False
        self.pinned = bool(self.s.get("pinned"))
        self.popup_model = None
        self.capture_question = None    # 답을 기다리는 "저장할까요?"(다른 옆 창이 덮어도 그 창이 닫히면 다시 보인다)
        self.master_question = None     # "대가를 골라 주세요"(위와 같다. 고르거나 맵에 들어가면 닫힌다)
        self.value = self.value_key = None  # 방금 캡처한 판의 가치(value_view)와 그 캡처 (id, taken_at). 맵에 들어가면 지운다
        self.value_event = None         # 그 captured 이벤트
        self.value_told = False         # 옆 창으로 이미 알렸는지
        self.value_model = None         # 다른 옆 창이 닫힌 뒤에 보일 값
        self.update_offer = None        # 새 버전이 있을 때만(set_update). 은신처에서만 보인다
        self.update_offered = False
        self.update_failed = None       # 맵 안에서 온 업데이트 실패. 은신처로 돌아오면 한 번 띄운다
        self.popup_job = None
        self.collapse_job = None
        self.warnings = []
        self.last_notice = ""
        self.rects = []
        self.key_window = None
        self.show_more = False      # [더 보기]를 펼쳤는지. 접으면 도로 닫힌다
        self.show_keys = False
        self.show_regexes = self._regexes_open = False
        self._keys_drawn = None     # keys_box에 그려 둔 내용(달라질 때만 다시 만든다)
        self._drag = None
        self.key_failures = {}      # 등록하지 못한 키 {동작: 키}. 기록 중인 동안 펼친 창과 아이콘에 계속 보인다
        self.key_states = {}        # {동작: (키, 등록됨 True/실패 False/쉬는 중 None)}
        self.monitor = monitor or monitor_of
        self.direction = (False, False)     # 마지막으로 펼친 방향 (오른쪽으로, 위로)
        self.reminder = CaptureReminder(self, banner_area)      # 캡처 알림 띠와 아이콘 반짝임

        vx, vy, vw, vh = bounds or (0, 0, root.winfo_screenwidth(), root.winfo_screenheight())
        self.bounds = (vx, vy, vw, vh)
        # 아이콘의 왼쪽 위 화면 좌표(x, y). 처음: 주 모니터의 오른쪽 위. 옛 설정(x_right)은 옮긴다
        x, y, moved = view.overlay_anchor(self.s, ICON_SIZE, (root.winfo_screenwidth() - 24 - ICON_SIZE[0], 160))
        if keep_inside:
            x = min(max(x, vx), vx + vw - ICON_SIZE[0])
            y = min(max(y, vy), vy + vh - ICON_SIZE[1])
        self.anchor = (x, y)
        self.window_rect = (x, y) + ICON_SIZE
        if moved:
            self.save({"overlay": {"x": x, "y": y, "x_right": None}})

        # 처음 화면에 내기 전에 포커스를 받지 않는 창으로 만든다(prepare_window). root는 만든 뒤 update 없이 넘겨야 한다.
        # 만드는 동안은 이 스레드의 창 활성화를 막는다(no_activation)
        with no_activation():
            self._create(root)
        if not self.s.get("help_seen"):
            self.show_popup(view.help_popup(self.keys))

    def _create(self, root):
        self.hwnd = prepare_window(root)
        root.attributes("-transparentcolor", KEY_COLOR)
        root.configure(bg=C["bronze2"])
        self.body = tk.Frame(root, bg=C["panel"], padx=1, pady=1)
        self.body.pack(padx=1, pady=1)
        self._build_icon()
        self._build_panel()
        self.popup = tk.Toplevel(root)
        self.popup_hwnd = prepare_window(self.popup)
        self.popup.configure(bg=C["bronze2"])
        self.popup_body = tk.Frame(self.popup, bg=C["panel"], padx=10, pady=8)
        self.popup_body.pack(padx=1, pady=1)
        root.bind("<Enter>", lambda e: self._touch())
        root.bind("<Configure>", lambda e: self._update_rects())
        self.popup.bind("<Configure>", lambda e: self._update_rects())
        self._show_collapsed()
        self._place_popup()
        for win in (root, self.popup):      # 투명도 0, 클릭이 지나가는 상태로 화면에 낸다. 보일지는 _apply_visibility
            win.deiconify()
        self._apply_visibility()
        root.update_idletasks()

    # ---- 만들기

    def _build_icon(self):
        self.icon = tk.Canvas(self.body, width=40, height=40, bg=KEY_COLOR, highlightthickness=0, cursor="hand2")
        # 글자 없는 동그라미(사용자 요청 2026-12-10): 채움 = 기록(초록)/꺼짐(빨강), 테두리 주황 = 할 일,
        # 가운데 '!' = 등록하지 못한 단축키(view.icon). 캔버스 바탕은 투명이라 동그라미만 클릭을 받는다
        self.icon_dot = self.icon.create_oval(6, 6, 34, 34, fill=C["crit"], outline=view.ICON_RING, width=3)
        self.icon_mark = self.icon.create_text(20, 20, text="", fill=C["bg"], font=TITLE)
        self._draggable(self.icon, click=self.expand)     # 왼쪽 클릭은 언제나 펼치기
        self.icon.bind("<ButtonRelease-3>", lambda e: self.reminder.click())    # 반짝이는 동안만 캡처(사용자 결정 2026-12-22)

    def _px(self, n):
        """96dpi 픽셀을 이 화면의 배율로(글자는 포인트라 Tk가 이미 맞춘다)."""
        return round(n * float(self.root.tk.call("tk", "scaling")) * 72 / 96)

    def _build_panel(self):
        """위에서부터: 머리줄, 작은 글, 대가 줄, 지금 할 일 상자, 단추, [통계]·[더 보기], (더 보기), (경고).
        위젯은 한 번만 만들고 필요 없을 때는 숨긴다(_show). 무엇이 보일지는 _refresh_panel이 정한다."""
        p = self.panel = tk.Frame(self.body, bg=C["panel"], padx=self._px(12), pady=self._px(9))
        width = self._px(PANEL_WIDTH)
        self.warn_font = tkfont.Font(root=self.root, font=FONT)     # 경고와 묶음 이름을 한 줄로 자르는 데 폭을 잰다
        p.columnconfigure(0, minsize=width)
        width = self.width = width - 6      # 글의 폭: 라벨 안쪽 여백만큼 좁혀, 긴 글이 창을 넓히지 않게
        gap = (0, self._px(6))

        def label(parent, font, tone, **kw):
            return tk.Label(parent, text="", font=font, fg=C[tone], bg=parent["bg"], justify="left", anchor="w", **kw)

        def pair(row, **kw):
            frame = tk.Frame(p, bg=C["panel"])
            frame.grid(row=row, column=0, sticky="ew", **kw)
            for col in (0, 1):
                frame.columnconfigure(col, weight=1, uniform="half")
            return frame

        def place(btn, row, col, span=1):
            btn.configure(font=BUTTON, padx=1, pady=self._px(4))
            btn.grid(row=row, column=col, columnspan=span, sticky="ew", pady=(0, self._px(5)),
                     padx=0 if span == 2 else (0, self._px(3)) if col == 0 else (self._px(3), 0))
            return btn

        bar = tk.Frame(p, bg=C["panel"], cursor="fleur")
        bar.grid(row=0, column=0, sticky="ew")
        self.dot = tk.Canvas(bar, width=self._px(12), height=self._px(12), bg=C["panel"], highlightthickness=0)
        d = self._px(10)
        self.dot_mark = self.dot.create_oval(1, 1, d, d, fill=C["off"], outline="")
        self.dot.pack(side="left", padx=(0, self._px(5)))
        self.title = label(bar, HEAD, "text")
        self.title.configure(text="기록 상태를 읽는 중")
        self.title.pack(side="left")
        self.collapse_btn = _button(bar, "접기", self.collapse, tone="text2")
        self.collapse_btn.pack(side="right")
        self.sub = label(p, FONT, "note", wraplength=width)
        self.sub.grid(row=1, column=0, sticky="ew", pady=gap)
        for w in (bar, self.dot, self.title, self.sub):     # 어디를 잡아도 끌린다
            self._draggable(w)
        self.master_row = None
        if "master" in self.commands:   # 아틀라스 대가: 이름들이 늘 한 줄에 있고 지금 것만 강조한다. 누르면 바로 바뀐다
            self.master_row = MasterRow(p, self._pick_master)
            self.master_row.frame.grid(row=3, column=0, sticky="ew", pady=(0, self._px(8)))
        self.now = tk.Frame(p)          # 지금 할 일 하나: 왼쪽 띠 + 큰 글 + 작은 글
        self.now.grid(row=4, column=0, sticky="ew", pady=(0, self._px(8)))
        self.now_body = tk.Frame(self.now, padx=self._px(9), pady=self._px(6))
        self.now_body.pack(fill="x", padx=(self._px(4), 0))
        self.now_title = label(self.now_body, BOX_TITLE, "text", wraplength=width - self._px(24))
        self.now_title.pack(fill="x")
        self.now_note = label(self.now_body, FONT, "note", wraplength=width - self._px(24))
        self.now_note.pack(fill="x")
        self.now_small = label(self.now_body, SMALL, "text2", wraplength=width - self._px(24))
        self.learn_btn = _button(self.now_body, value_view.LEARN[0], lambda: self._do(value_view.LEARN[1]))

        # 화면 위 안내가 떠 있는 동안만: 안내는 클릭이 지나가 단추를 둘 수 없다
        self.guide_btn = link(p, view.GUIDE_OFF, self.stop_guide)
        self.guide_btn.grid(row=5, column=0, sticky="e", pady=gap)

        self.actions_row = pair(6)      # 지금 쓸 단추만(맵 안이면 통째로 숨김)
        self.capture_btn = place(_button(self.actions_row, "", lambda: self._do("capture")), 0, 0, 2)
        self.register_btn = place(_button(self.actions_row, "", lambda: self._do("register")), 1, 0, 2)
        self.toggle_btn = place(_button(self.actions_row, "", lambda: self._do("toggle")), 2, 0, 2)
        row = pair(7)
        self.menu_btns = {}
        if "stats" in self.commands:    # [통계]·[설정]: 부르는 쪽(__main__)이 그 명령을 따로 프로세스로 띄운다
            self.menu_btns["stats"] = place(_button(row, "통계", lambda: self._do("stats")), 0, 0)
        self.more_btn = place(_button(row, "", self.toggle_more), 0, 1)

        box = self.more_box = pair(8, pady=(self._px(4), 0))
        tk.Frame(box, bg=C["btn_line"], height=1).grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, self._px(7)))
        if "settings" in self.commands:
            self.menu_btns["settings"] = place(_button(box, "설정", lambda: self._do("settings")), 1, 0, 2)
        self.keys_btn = place(_button(box, "", self.toggle_keys_box), 2, 0)
        self.pin_btn = place(_button(box, "", self.toggle_pin), 2, 1)
        self.keys_box = tk.Frame(box, bg=C["panel"])
        self.keys_box.grid(row=3, column=0, columnspan=2, sticky="ew", pady=gap)
        if "grid" in self.commands:     # 누른 그 한 번에 게임 화면을 한 번 복사해 칸 정하기 창을 연다(gridshot.py)
            self.menu_btns["grid"] = place(_button(box, view.menu_label("grid", False), lambda: self._do("grid")), 4, 0, 2)
        self.regex_box = None
        if "regexes" in self.commands:      # 펼칠 때 목록을 한 번 읽고, 누른 한 줄을 클립보드에 한 번 쓴다
            self.regex_btn = place(_button(box, "", self.toggle_regexes), 5, 0, 2)
            self.regex_box = RegexBox(box, self.commands["regexes"], self.commands["copy_regex"], self._regexes_changed,
                                      self._regex_room, self.warn_font.measure, width)
            self.regex_box.frame.grid(row=6, column=0, columnspan=2, sticky="ew", pady=gap)
            _show(self.regex_box.frame, False)
        self.quit_btn = None
        if "quit" in self.commands:     # watch 전체를 끝낸다(Ctrl+C와 같은 길, 부르는 쪽 __main__)
            self.quit_btn = place(_button(box, "프로그램 끝내기", self.request_quit), 7, 0, 2)
        self.detail_label = label(box, FONT, "note", wraplength=width)
        self.detail_label.grid(row=8, column=0, columnspan=2, sticky="ew")
        self.notice_label = label(box, SMALL, "text3", wraplength=width)
        self.notice_label.grid(row=9, column=0, columnspan=2, sticky="ew")
        self.warn_full = label(box, SMALL, "crit", wraplength=width)
        self.warn_full.grid(row=10, column=0, columnspan=2, sticky="ew")
        self.warn_label = label(p, FONT, "crit")
        self.warn_label.grid(row=9, column=0, sticky="ew")
        self.update_btn = _button(p, "", lambda: self.commands["app_update"](None), tone="gold2")
        self.update_btn.grid(row=10, column=0, sticky="ew", pady=(self._px(4), 0))
        for w in (self.now, self.guide_btn, self.actions_row, self.update_btn):
            _show(w, False)             # 상태를 알기 전
        self._refresh_panel()

    def _pick_master(self, mid):
        self._touch()
        self.commands["master"](mid)

    def _draggable(self, widget, click=None):
        widget.bind("<ButtonPress-1>", lambda e: self._drag_start(e))
        widget.bind("<B1-Motion>", lambda e: self._drag_move(e))
        widget.bind("<ButtonRelease-1>", lambda e: self._drag_end(e, click))

    def _drag_start(self, e):
        self._drag = {"start": (e.x_root, e.y_root), "rect": self.window_rect, "direction": self.direction,
                      "moved": False}

    def _drag_move(self, e):
        """끄는 동안 창은 커서를 따라가되 모니터 끝에서 멈추고, 아이콘 자리는 그 창에 맞춰 둔다(늘 모니터 안).
        펼치는 방향은 끄는 동안 바꾸지 않는다(창이 커서 밑에서 뛰지 않게). 놓을 때 한 번 다시 정한다."""
        drag = self._drag
        if not drag:
            return
        dx, dy = e.x_root - drag["start"][0], e.y_root - drag["start"][1]
        if drag["moved"] or abs(dx) + abs(dy) > 4:
            drag["moved"] = True
            direction = drag["direction"] if self.expanded else (True, False)
            _, self.anchor = view.dragged(drag["rect"], (dx, dy), ICON_SIZE, self.monitor(e.x_root, e.y_root),
                                          direction)
            self._place()

    def _drag_end(self, e, click):
        drag, self._drag = self._drag, None
        if drag and drag["moved"]:
            self._place(turn=True)      # 놓은 자리에서 펼치는 방향을 다시 정한다(아이콘 자리는 그대로)
            x, y = self.anchor          # 끌기를 마칠 때만 디스크에 쓴다
            self.save({"overlay": {"x": int(x), "y": int(y), "x_right": None}})
        elif click:
            click()
        self._touch()

    # ---- 보이기

    def _monitor(self):
        ax, ay = self.anchor
        return self.monitor(ax + ICON_SIZE[0] // 2, ay + ICON_SIZE[1] // 2)

    def _place(self, turn=False):
        """접혔으면 아이콘 자리에, 펼쳤으면 아이콘 자리에서 화면 안쪽으로(view.panel_origin) 둔다. 펼칠 방향은 펼칠 때와
        끌어 놓을 때(turn)만 정하고, 펼쳐 있는 동안에는 바꾸지 않는다([더 보기]를 누를 때 창이 뛰지 않게)."""
        self.root.update_idletasks()
        size = (self.root.winfo_reqwidth(), self.root.winfo_reqheight())
        monitor = self._monitor()
        if self._drag and self._drag["moved"]:
            direction = self._drag["direction"]     # 끄는 동안
        elif not self.expanded:
            direction = None
        elif turn:
            direction = view.panel_direction(self.anchor, ICON_SIZE, size, monitor, self.reminder.area()[1])
        else:
            direction = self.direction
        x, y, rightward, upward = view.panel_origin(self.anchor, ICON_SIZE, size, monitor, direction)
        self.direction = (rightward, upward)
        if not self.expanded:
            x, y = self.anchor
        self.window_rect = (int(x), int(y), size[0], size[1])
        self.root.geometry(f"+{int(x)}+{int(y)}")
        self._place_popup()
        self._update_rects()

    def _alpha(self, key, default):
        return min(max(float(self.s.get(key, default)), 0.2), 0.99)    # 1이면 Tk가 투명 창 속성을 빼므로 0.99까지

    def _set_visible(self, win, hwnd, visible, alpha):
        if visible:
            win.attributes("-alpha", alpha)
            set_exstyle(hwnd, add=WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW, remove=WS_EX_TRANSPARENT)
        else:
            win.attributes("-alpha", 0.0)
            set_exstyle(hwnd, add=WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT)

    def _apply_visibility(self):
        shown = self.front and not self.capture_hidden
        alpha = self._alpha("expanded_alpha", 0.8) if self.expanded else self._alpha("collapsed_alpha", 0.9)
        self._set_visible(self.root, self.hwnd, shown, alpha)
        self._set_visible(self.popup, self.popup_hwnd, shown and self.popup_model is not None,
                          self._alpha("popup_alpha", 0.95))
        self.reminder.apply()
        self._update_rects()

    def _update_rects(self):
        """보이는 창의 화면 위치(캡처 때 겹치는지 보려고). 다른 스레드가 읽으므로 통째로 바꾼다."""
        rects = []
        if self.front and not self.capture_hidden:
            wins = [(self.root, True), (self.popup, self.popup_model is not None)]
            for win, on in wins:
                if on:
                    rects.append((win.winfo_rootx(), win.winfo_rooty(), win.winfo_width(), win.winfo_height()))
            rects += self.reminder.rects()
        self.rects = rects

    def set_reminders(self, changes):
        """설정 창에서 바꾼 REMINDER_KEYS를 바로 쓴다."""
        self.s.update(changes)
        if not self.s.get("capture_value", True):
            self._forget_value()
        self._refresh_panel()
        self._place()
        self._apply_visibility()

    def stop_guide(self):
        """[안내 다시 보지 않기]: 화면 위의 다음 할 일 안내를 끈다(캡처 띠는 그대로). 설정 창에서 다시 켠다."""
        self._touch()
        self.save({"overlay": {"next_step": False}})
        self.set_reminders({"next_step": False})
        self.notice(view.GUIDE_OFF_DONE)
        if self.popup_model is not None and self.popup_model.kind == "help":
            self.show_popup(self.popup_model)       # 사용법 창에서 눌렀으면 그 줄이 바뀐다
        else:
            self._show_aside(view.message_popup(view.GUIDE_OFF_DONE, self._popup_seconds(), "gold"))

    def set_front(self, front):
        """게임이 맨 앞인지(hotkeys의 알림). 아니면 숨는다."""
        self.front = bool(front)
        self._offer_update()
        self._apply_visibility()

    def hide_for_capture(self, done):
        self.capture_hidden = True
        self._apply_visibility()
        self.root.update_idletasks()
        done.set()

    def show_after_capture(self):
        self.capture_hidden = False
        self._apply_visibility()

    def _show_collapsed(self):
        self.panel.pack_forget()
        self.root.configure(bg=KEY_COLOR)       # 아이콘 둘레의 사각형이 보이지 않게(투명 색)
        self.body.configure(bg=KEY_COLOR)
        self.icon.pack()
        self.expanded = False
        self._place()
        self._apply_visibility()

    def expand(self):
        self.icon.pack_forget()
        self.root.configure(bg=C["bronze2"])
        self.body.configure(bg=C["panel"])
        self.panel.pack()
        self.expanded = True
        self._refresh_panel()
        self._place(turn=True)
        self._apply_visibility()
        self._touch()

    def collapse(self):
        if self.collapse_job:
            self.root.after_cancel(self.collapse_job)
            self.collapse_job = None
        self.show_more = self.show_keys = self.show_regexes = False     # 다음에 펼치면 단순한 모습부터
        if self.regex_box is not None:
            self._refresh_regexes()     # 접혀 있는 동안 목록을 쥐고 있지 않는다
        self._show_collapsed()

    def toggle_pin(self):
        self.pinned = not self.pinned
        self.save({"overlay": {"pinned": self.pinned}})
        self._refresh_panel()
        self._touch()

    def _touch(self):
        """손댄 때부터 다시 잰다. 고정하지 않았으면 collapse_after_seconds 동안 손대지 않을 때 접는다(한 번짜리 타이머)."""
        if self.collapse_job:
            self.root.after_cancel(self.collapse_job)
            self.collapse_job = None
        if self.expanded and not self.pinned:
            seconds = float(self.s.get("collapse_after_seconds", 20))
            if seconds > 0:
                self.collapse_job = self.root.after(int(seconds * 1000), self.collapse)

    def toggle_more(self):
        self.show_more = not self.show_more
        self._refresh_panel()
        self._place()
        self.reminder.apply()       # 커진 창을 띠가 비킨다
        self._touch()

    def toggle_regexes(self):
        self.show_regexes = not self.show_regexes
        if self.show_regexes:
            self.show_keys = False          # 둘 다 펼치면 창이 화면보다 길어질 수 있다
        self._refresh_panel()
        self._place()
        self._touch()

    def _regexes_changed(self):
        self._place()
        self._touch()

    def _regex_room(self, used):
        """화면에서 정규식 상자가 쓸 수 있는 높이: 모니터 높이에서 상자(지금 높이 used)를 뺀 나머지 창을 뺀 것."""
        self.root.update_idletasks()
        return self._monitor()[3] - self.root.winfo_reqheight()

    def toggle_keys_box(self):
        self.show_keys = not self.show_keys
        if self.show_keys:
            self.show_regexes = False
        self._refresh_panel()
        self._place()
        self._touch()

    # ---- 내용

    def _do(self, name):
        self._touch()
        self.commands[name]()

    def request_quit(self):
        """[끝내기]. 끝내면 잃는 것(맵 안의 판, 캡처하지 않은 판 등, view.quit_question)이 있을 때만 옆 창으로 한 번 묻고,
        없으면 바로 끝낸다(조작은 최소로)."""
        self._touch()
        question = view.quit_question(self.status)
        if question:
            self.show_popup(view.quit_popup(question, self._popup_seconds() * 2))
        else:
            self.commands["quit"]()

    def set_status(self, status):
        self.status = status
        if status["in_map"]:
            self._forget_value()
        if self.capture_question is not None and status.get("unconfirmed") != self.capture_question.payload:
            self._close_capture_question()      # 답이 없는 채로 다음 판이 시작됨, 기록 끝, 캡처 키로 다시 찍음
        if self.master_question is not None and (status.get("master") is not None or not status["recording"]
                                                 or status["in_map"]):
            question, self.master_question = self.master_question, None
            if self.popup_model is question:
                self.hide_popup()
        if not view.at_home(status) and self.popup_model is not None and self.popup_model.kind == "offer":
            self.hide_popup()
        self._offer_update()
        self.reminder.update(status)
        for text in self.reminders.update(status):
            self.notice(text, "remind")
        self._refresh_panel()
        self._place()
        self.reminder.apply()       # 창의 크기가 정해진 뒤에 띠를 비킨다

    def set_key_states(self, states):
        """단축키 등록 상태 {동작: (키, True 등록됨/False 실패/None 쉬는 중)}(단축키 스레드가 바뀔 때 알림).
        실패한 키는 할 일 맨 위에 고칠 때까지 계속 보인다."""
        self.key_states = dict(states)
        self.key_failures = {a: spec for a, (spec, ok) in states.items() if ok is False}
        self._refresh_panel()
        self._place()

    def set_keys(self, keys):
        self.keys = dict(keys)
        self._refresh_panel()
        self._place()

    def notice(self, text, level="info"):
        """마지막 알림 한 줄. warn(단축키 등록 실패 등)은 펼친 창에 계속 보이고, remind·fail은 옆 창으로도 띄운다."""
        self.last_notice = text
        if level == "warn" and text not in self.warnings:
            self.warnings.append(text)
            self._show_aside(view.message_popup(text, self._popup_seconds() * 2, "crit", "단축키"))
        elif level == "remind":
            self._show_aside(view.message_popup(text, self._popup_seconds(), "warn"))
        self._refresh_panel()
        self._place()

    def _show_aside(self, model):
        """사용자가 시키지 않은 알림. 등록 키의 답을 기다리는 창은 덮지 않는다(안 보이는 질문에 답하지 않게)."""
        if self.popup_model is None or self.popup_model.kind != "ask":
            self.show_popup(model)

    def _popup_seconds(self):
        return float(self.s.get("popup_seconds", 6))

    def event(self, ev):
        """Actions.on_event. 등록 요약, 확인할 것, 실패 문구를 옆 창으로 띄운다."""
        kind = ev["type"]
        if kind == "registered":
            self.show_popup(view.registration_popup(ev, self._popup_seconds()))
        elif kind == "ask":
            self.show_popup(view.ask_popup(ev))
        elif kind == "answered":        # 묻는 사이에 기록 상태가 달라져 답할 것이 없어졌다
            if self.popup_model is not None and self.popup_model.kind == "ask":
                self.hide_popup()
        elif kind == "pick_master":
            self.master_question = view.master_popup(ev["masters"])
            if self.popup_model is None:        # 떠 있는 옆 창이 있으면 그것이 닫힌 뒤에 보인다
                self.show_popup(self.master_question)
        elif kind == "captured":
            self.reminder.captured(ev)
            self.capture_question = view.capture_popup(ev) if ev["ask"] else None
            self._forget_value()
            if ev.get("valuing"):       # 값은 따로 도는 프로세스가 곧 알려 준다(set_value)
                self._expect_value(ev)
            if self.capture_question:
                if self.value:
                    self.capture_question = value_view.fill(self.capture_question, self.value, ev["occupied"])
                self.show_popup(self.capture_question)
            elif self.value:
                self.show_popup(value_view.saved_popup(self.value, ev, self._popup_seconds()))
            elif not ev["occupied"] or ev.get("note"):
                lines = [None if ev["occupied"] else view.EMPTY_CAPTURE, ev.get("note")]
                self.show_popup(view.message_popup("\n".join(filter(None, lines)), self._popup_seconds(), "warn"))
        elif kind == "discarded":       # 앞 캡처로 되돌아갔으면 그 값을 다시 알아본다(펼친 창에만)
            self._forget_value()
            if ev.get("valuing"):
                self._expect_value(ev, told=True)
        elif kind == "fail":
            self.reminder.click_done()
            self.show_popup(view.message_popup(ev["text"], self._popup_seconds(), "crit"))
        elif kind == "guide":           # 하지 않은 까닭: 오류가 아니다
            self.reminder.click_done()
            self.show_popup(view.guide_popup(ev["text"], self._popup_seconds()))
        elif kind == "area":            # 판으로 세지 않는 지역(로그에서 온 알림): 묻는 창은 덮지 않는다
            self._show_aside(view.message_popup(ev["text"], self._popup_seconds() * 2, "warn"))
        elif kind == "ended":
            self.show_popup(view.ended_popup(ev, self._popup_seconds()))
        elif kind == "cancelled":
            self.show_popup(view.message_popup("등록을 되돌렸습니다.", 2, "gold"))
        elif kind == "menu" and ev["name"] == "app_update":
            self._app_update_event(ev)
        elif kind == "menu":
            self._show_aside(view.menu_popup(ev, self._popup_seconds()))

    # ---- 캡처한 판의 가치(__main__의 capturevalue.Valuer가 알려 준다)

    def _expect_value(self, ev, told=False):
        self.value_key, self.value_event = (ev["id"], ev["taken_at"]), ev
        self.value, self.value_told = value_view.PENDING, told

    def _forget_value(self):
        self.value = self.value_key = self.value_event = self.value_model = None
        if self.popup_model is not None and self.popup_model.kind == "saved":
            self.hide_popup()

    def set_value(self, key, value):
        """key: 그 값을 알아본 캡처 (id, taken_at). 그 사이 버렸거나 다시 찍었거나 맵에 들어갔으면 버린다."""
        if key != self.value_key:
            return
        if value["state"] == "gone":
            self._forget_value()
        else:
            self.value = value
            self._tell_value(value, value["state"] not in value_view.WAITING)
        self._refresh_panel()
        self._place()

    def _tell_value(self, value, final):
        """옆 창에 값을 넣는다. 묻는 중이면 그 창에, 이미 [저장]을 눌렀으면 짧게 따로. 떠 있는 다른 창은 덮지 않는다."""
        ev, old = self.value_event, self.capture_question
        if old is not None:
            model = value_view.fill(view.capture_popup(ev), value, ev["occupied"])
            if (model.head, model.lines) != (old.head, old.lines):
                self.capture_question = model
                if self.popup_model is old:
                    self.show_popup(model)
        elif not self.value_told:
            model = value_view.saved_popup(value, ev, self._popup_seconds())
            if self.popup_model is not None and self.popup_model.kind == "saved" or final and self.popup_model is None:
                self.show_popup(model)
            elif final:
                self.value_model = model
        self.value_told = self.value_told or final

    def set_update(self, offer):
        """새 버전(selfupdate.Updater.offer): 은신처에서 옆 창으로 한 번 알리고, 펼친 창에 단추를 둔다."""
        self.update_offer = offer
        self._refresh_panel()
        self._place()
        self._offer_update()

    def _offer_update(self):
        if self.update_failed and self.front and self.popup_model is None and view.at_home(self.status):
            model, self.update_failed = self.update_failed, None
            self.show_popup(model)
        if (self.update_offer and not self.update_offered and self.front and self.popup_model is None
                and view.at_home(self.status)):
            self.update_offered = True
            self.show_popup(view.app_update_offer(self.update_offer, self._popup_seconds() * 2))

    def _app_update_event(self, ev):
        """업데이트의 진행. 맵 안에서는 띄우지 않고, 진행은 다른 것을 묻는 창을 덮지 않는다."""
        model = view.menu_popup(ev, self._popup_seconds())
        if ev["state"] in ("progress", "waiting", "failed") and self.status is not None and self.status["in_map"]:
            if ev["state"] == "failed":
                self.update_failed = model
            if ev["state"] == "waiting":
                self.update_offered = False     # 은신처로 돌아오면 다시 알린다
            return
        if ev["state"] == "progress" and self.popup_model is not None and self.popup_model.kind != "menu":
            return
        self._show_aside(model)

    def set_menu(self, name, running):
        """[통계]·[설정]이 띄운 것이 도는 동안 단추 글을 바꾸고 누를 수 없게 한다."""
        btn = self.menu_btns.get(name)
        if btn is not None:
            btn.configure(text=view.menu_label(name, running), state="disabled" if running else "normal")

    def _refresh_panel(self):
        self.pin_btn.configure(text="고정 풀기" if self.pinned else "창 고정", fg=C["gold2" if self.pinned else "text"])
        self.more_btn.configure(text="더 보기 ▴" if self.show_more else "더 보기 ▾")
        self.keys_btn.configure(text="단축키 ▴" if self.show_keys else "단축키 ▾")
        _show(self.more_box, self.show_more)
        if self.regex_box is not None:
            self.regex_btn.configure(text="정규식 ▴" if self.show_regexes else "정규식 ▾")
        if self.update_offer:
            self.update_btn.configure(text=view.app_update_label(self.update_offer))
        _show(self.update_btn, self.update_offer and view.at_home(self.status))
        failures = []
        if self.status is not None:
            failures = view.key_failure_items(self.status, self.key_failures)
            self._refresh_status(self.status, self.keys, failures)
        self._refresh_notices(failures)
        self._refresh_keys()
        if self.regex_box is not None:
            self._refresh_regexes()

    def _refresh_regexes(self):
        """여닫을 때만 읽고 그린다. 상태가 바뀌어 다시 그릴 때는 그대로 둔다."""
        on = self.show_more and self.show_regexes
        if on == self._regexes_open:
            return
        self._regexes_open = on
        _show(self.regex_box.frame, on)
        self.regex_box.open() if on else self.regex_box.close()

    def _refresh_status(self, s, keys, failures):
        box = value_view.box(view.now_box(s, self.reminder_runs, self.reminder.empty), s, self.value)
        urgent = box is not None and box[0] == view.NOW
        fill, ring, mark = view.icon(s, urgent, bool(failures))
        self.reminder.paint(fill, ring)
        self.icon.itemconfigure(self.icon_mark, text=mark)
        text, color = view.head(s)
        self.title.configure(text=text)
        self.dot.itemconfigure(self.dot_mark, fill=color)
        sub = view.sub_line(s, lambda text: self.warn_font.measure(text) <= self.width)
        self.sub.configure(text=sub)
        _show(self.sub, sub)
        if self.master_row is not None:
            self.master_row.refresh(s)
            _show(self.master_row.frame, s.get("masters"))
        _show(self.now, box)
        if box:
            bg, edge = view.BOX[box[0]]
            self.now.configure(bg=edge)
            for w in (self.now_body, self.now_title, self.now_note, self.now_small):
                w.configure(bg=bg)
            self.now_title.configure(text=box[1])
            self.now_note.configure(text=box[2])
            self.now_small.configure(text=box[3])
            for w, on, how in ((self.now_small, box[3], {"fill": "x"}),
                               (self.learn_btn, box[4] and "glyphs" in self.commands, {"anchor": "w", "pady": (self._px(4), 0)})):
                w.pack(**how) if on else w.pack_forget()
        _show(self.guide_btn, self.s.get("next_step", True) and not self.reminder.due and view.at_home(s)
              and view.next_step(s, self.reminder_runs))
        on = s["recording"]
        _show(self.actions_row, not on or not s["in_map"])
        _show(self.capture_btn, on)
        _show(self.register_btn, on)
        self.toggle_btn.configure(text=f"기록 끝  {keys['toggle']}" if on else f"기록 시작  {keys['toggle']}")
        self.capture_btn.configure(text=f"보상 캡처  {keys['capture']}")
        self.register_btn.configure(text=f"서판·경로석 등록  {keys['register']}")
        self._primary(self.toggle_btn, not on)
        self._primary(self.capture_btn, on and self.reminder.due)

    def _primary(self, btn, on):
        """지금 누를 단추를 밝게."""
        bg, fg = (C["primary"], C["primary_text"]) if on else (C["btn"], C["text"])
        btn.configure(bg=bg, fg=fg, font=PRIMARY if on else BUTTON, activebackground=C["gold2"] if on else C["line"],
                      activeforeground=C["primary_text"] if on else C["gold2"], highlightbackground=bg if on else C["btn_line"])

    def _refresh_notices(self, failures):
        line = view.warning_line(failures, self.warnings, lambda text: self.warn_font.measure(text) <= self.width)
        self.warn_label.configure(text=line)
        _show(self.warn_label, line and not self.show_more)     # [더 보기]에는 전문이 있다
        lines = view.details(self.status) if self.status is not None else []
        self.detail_label.configure(text="\n".join(lines))
        _show(self.detail_label, lines)
        repeated = self.last_notice in self.warnings     # 경고에 이미 보이는 것
        notice = view.short(self.last_notice, NOTICE_WIDTH) if self.last_notice and not repeated else ""
        self.notice_label.configure(text=notice)
        _show(self.notice_label, notice)
        full = failures + self.warnings[-2:]
        self.warn_full.configure(text="\n".join(full))
        _show(self.warn_full, full)

    def _refresh_keys(self):
        """단축키 목록과 [바꾸기]. 내용이 달라질 때만 다시 만든다."""
        _show(self.keys_box, self.show_keys)
        drawn = (dict(self.keys), dict(self.key_states)) if self.show_keys else None
        if drawn == self._keys_drawn:
            return
        self._keys_drawn = drawn
        for child in self.keys_box.winfo_children():
            child.destroy()
        for action, name in ACTIONS if drawn else ():
            row = tk.Frame(self.keys_box, bg=C["panel"])
            row.pack(fill="x")
            tk.Label(row, text=f"{name}  {self.keys[action]}", font=FONT, fg=C["text"], bg=C["panel"],
                     anchor="w").pack(side="left")
            _button(row, "바꾸기", lambda a=action: self.open_key_window(a)).pack(side="right")
            state = view.key_state_text(self.key_states.get(action))
            if state:
                tk.Label(row, text=state[0], font=SMALL, fg=C[state[1]], bg=C["panel"]).pack(side="right", padx=4)

    # ---- 옆 창

    def show_popup(self, model):
        self.popup_model = model
        for child in self.popup_body.winfo_children():
            child.destroy()
        if model.kind == "help":
            draw_help(self, model)
        else:
            self._draw_popup(model)
        if self.popup_job:
            self.root.after_cancel(self.popup_job)
            self.popup_job = None
        if model.seconds:
            self.popup_job = self.root.after(int(model.seconds * 1000), self.hide_popup)
        self._place_popup()
        self._apply_visibility()

    def _draw_popup(self, model):
        tk.Label(self.popup_body, text=model.title, font=BOLD, fg=C[model.tone], bg=C["panel"], anchor="w",
                 justify="left", wraplength=320).pack(fill="x")
        if model.head:
            tk.Label(self.popup_body, text=model.head, font=BOX_TITLE, fg=C["text"], bg=C["panel"], anchor="w",
                     justify="left", wraplength=320).pack(fill="x", pady=(2, 2))
        for line in model.lines:
            tk.Label(self.popup_body, text=line, font=FONT, fg=C["text"], bg=C["panel"], anchor="w",
                     justify="left", wraplength=320).pack(fill="x")
        for text, action in model.extra if "glyphs" in self.commands else ():
            _button(self.popup_body, text, lambda a=action: self._do(a), tone="gold2").pack(anchor="w", pady=(6, 0))
        if model.buttons:
            row = tk.Frame(self.popup_body, bg=C["panel"])
            row.pack(fill="x", pady=(6, 0))
            for text, action in model.buttons:
                _button(row, text, lambda a=action: self._popup_button(a)).pack(side="left", padx=(0, 4))
        if model.small:
            tk.Label(self.popup_body, text=model.small, font=SMALL, fg=C["text2"], bg=C["panel"], anchor="w",
                     justify="left", wraplength=320).pack(fill="x", pady=(4, 0))

    def hide_popup(self):
        if self.popup_job:      # 단추로 닫았으면 남은 타이머가 다음에 뜨는 창을 일찍 닫지 않게
            self.root.after_cancel(self.popup_job)
            self.popup_job = None
        waiting = self.capture_question or self.master_question
        if waiting is not None and self.popup_model is not waiting:
            self.show_popup(waiting)        # 덮었던 다른 옆 창이 닫힘
            return
        self.popup_model = None
        if self.value_model is not None:
            model, self.value_model = self.value_model, None
            self.show_popup(model)
            return
        self._apply_visibility()

    def capture_settled(self):
        """아이템이 안 보인 캡처를 다시 찍지 않은 채 시간이 지났다(reminder): 묻던 것을 저장으로 닫고 다시 그린다."""
        if self.capture_question is not None:
            cid = self.capture_question.payload
            self._close_capture_question()
            self.commands["keep_capture"](cid)
        self._refresh_panel()
        self._place()
        self._apply_visibility()

    def _close_capture_question(self):
        """"저장할까요?"를 닫는다. 지금 다른 옆 창이 떠 있으면 그 창은 그대로 둔다."""
        question, self.capture_question = self.capture_question, None
        if self.popup_model is question:
            self.hide_popup()

    def _popup_button(self, action):
        model = self.popup_model
        if model is self.capture_question:
            self.capture_question = None
            self.reminder.settle()      # 답했으므로 아이템이 안 보인 캡처라도 더 재촉하지 않는다
        if model is self.master_question:
            self.master_question = None
        self.hide_popup()
        if action.startswith("master:"):
            self._pick_master(action.partition(":")[2])
        elif action in ("keep_capture", "discard_capture", "never_ask"):
            if action == "never_ask":       # 이 캡처는 저장하고, 다음부터 묻지 않는다(설정 창에서 다시 켤 수 있다)
                self.s["capture_confirm"] = False
                self.save({"overlay": {"capture_confirm": False}})
                self.commands["ask_capture"](False)
                action = "keep_capture"
            self.commands[action](model.payload)
        elif action == "cancel":
            self.commands["cancel"](model.payload)
        elif action == "yes":
            self.commands["yes"]()
        elif action == "no":
            self.commands["no"]()
        elif action == "never":
            self.save({"overlay": {"help_seen": True}})
        elif action == "app_update":
            self.commands["app_update"](model.payload)
        elif action == "quit":
            self.commands["quit"]()

    def _place_popup(self):
        self.popup.update_idletasks()
        pw, ph = self.popup.winfo_reqwidth(), self.popup.winfo_reqheight()
        rightward, upward = self.direction      # 오버레이를 펼치는 쪽(화면 안쪽)에 둔다
        x, y = view.popup_origin(self.window_rect, (pw, ph), self._monitor(), rightward, upward)
        self.popup_rect = int(x), int(y), pw, ph
        self.popup.geometry(f"+{int(x)}+{int(y)}")

    # ---- 단축키 바꾸기

    def open_key_window(self, action):
        if self.key_window is not None:
            self.key_window.close()
        self.key_window = KeyCapture(self, action)
        return self.key_window


class KeyCapture:
    """키를 바꾸는 작은 보통 창. 사용자가 [바꾸기]를 눌렀을 때만 뜨고, 키를 받으려고 포커스를 가져간다.
    열려 있는 동안은 모든 단축키를 해제한다(commands['suspend'])."""

    def __init__(self, overlay, action, show=True):
        self.o = overlay
        self.action = action
        self.mods = set()
        self.pending = None
        self.checking = None        # 시험 등록 결과를 기다리는 키
        self.save_when_ok = False   # [기본값으로]: 통과하면 바로 저장
        name = dict(ACTIONS)[action]
        w = self.win = tk.Toplevel(overlay.root)
        if not show:            # 시험: 화면에 내지 않고 포커스도 받지 않게
            with no_activation():
                prepare_window(w)
        w.title("단축키 바꾸기")
        w.configure(bg=C["panel"], padx=14, pady=10)
        w.attributes("-topmost", True)
        w.resizable(False, False)
        tk.Label(w, text=f"{name}: 지금 {overlay.keys[action]}", font=TITLE, fg=C["gold"], bg=C["panel"]).pack(anchor="w")
        tk.Label(w, text="새 키를 누르세요.", font=FONT, fg=C["text"], bg=C["panel"]).pack(anchor="w", pady=(6, 0))
        tk.Label(w, text="게임에서 쓰는 키와 겹치면 게임에 그 키가 전달되지 않습니다.", font=SMALL, fg=C["text2"],
                 bg=C["panel"]).pack(anchor="w")
        self.result = tk.Label(w, text="", font=BOLD, fg=C["text"], bg=C["panel"], wraplength=320, justify="left")
        self.result.pack(anchor="w", pady=(6, 6))
        row = tk.Frame(w, bg=C["panel"])
        row.pack(fill="x")
        self.save_btn = _button(row, "저장", self.save, tone="gold")
        self.save_btn.configure(state="disabled")
        self.save_btn.pack(side="left")
        _button(row, f"기본값으로 ({overlay.defaults[action]})", self.use_default).pack(side="left", padx=4)
        _button(row, "닫기", self.close).pack(side="left")
        w.bind("<KeyPress>", self.on_key)
        w.bind("<KeyRelease>", self.on_release)
        w.protocol("WM_DELETE_WINDOW", self.close)
        overlay.commands["suspend"](True)
        if show:
            w.update_idletasks()
            x, y = view.popup_origin(overlay.window_rect, (w.winfo_reqwidth(), w.winfo_reqheight()),
                                     overlay._monitor(), *overlay.direction)
            w.geometry(f"+{int(x)}+{int(y)}")
            w.focus_force()

    def on_key(self, event):
        mod = keyspec.MODIFIER_KEYSYMS.get(event.keysym)
        if mod:
            self.mods.add(mod)
            return "break"
        spec, message = keyspec.combo(event.keysym, self.mods | keyspec.state_modifiers(getattr(event, "state", 0)))
        if spec is None:
            self._show(False, message or "")
            return "break"
        self.offer(spec)
        return "break"

    def on_release(self, event):
        self.mods.discard(keyspec.MODIFIER_KEYSYMS.get(event.keysym))

    def offer(self, spec, save=False):
        """받은 키를 검사한다. 우리 키끼리 겹치는지 등을 먼저 보고, 통과하면 실제로 등록해 보고 바로 해제한다
        (단축키 스레드에서, 우리 키를 해제한 뒤). 결과가 오면 [저장]을 켠다(save면 바로 저장)."""
        self.pending = None
        self.checking = None
        self.save_when_ok = False
        if keyspec.same(spec, self.o.keys[self.action]):
            return self._show(False, f"{spec}은(는) 지금 키와 같습니다.")
        current = {dict(ACTIONS)[a]: k for a, k in self.o.keys.items()}
        ok, message = keyspec.check(spec, dict(ACTIONS)[self.action], current, self.o.reserved)
        if not ok:
            return self._show(False, message)
        self.checking = spec
        self.save_when_ok = save
        self.result.configure(text=f"{spec}을(를) 쓸 수 있는지 확인하는 중…", fg=C["text2"])
        self.save_btn.configure(state="disabled")
        self.o.trial_register(spec, lambda free: self._trial_done(spec, free, message))

    def _trial_done(self, spec, free, message):
        if self.win is None or self.checking != spec:      # 그사이 닫았거나 다른 키를 눌렀다
            return
        self.checking = None
        if not free:
            return self._show(False, f"{spec}을(를) 다른 프로그램이 쓰고 있어 등록할 수 없습니다. 다른 키를 고르세요.")
        self.pending = spec
        self._show(True, message)
        if self.save_when_ok:
            self.save()

    def _show(self, ok, message):
        self.result.configure(text=message, fg=C["good" if ok else "crit"])
        self.save_btn.configure(state="normal" if ok else "disabled")

    def use_default(self):
        self.offer(self.o.defaults[self.action], save=True)

    def save(self):
        if not self.pending:
            return
        spec, self.pending = self.pending, None
        self.o.change_key(self.action, spec)
        self.close()

    def close(self):
        if self.win is not None:
            self.win.destroy()
            self.win = None
            self.o.commands["suspend"](False)
        if self.o.key_window is self:
            self.o.key_window = None
