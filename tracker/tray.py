"""알림 영역(트레이) 아이콘(사용자 결정 2026-12-23, docs/overlay.md "트레이 아이콘"). 메뉴는 [통계 열기]와 [끝내기].

- 스레드 하나가 숨은 창의 메시지를 GetMessage로 막혀 기다린다. 타이머도 폴링도 없다. 아이콘을 누르거나, 기록 상태가 바뀌거나,
  탐색기가 다시 뜰 때만 깨어난다.
- 화면·클립보드를 읽지 않고 게임에 아무것도 보내지 않는다. 메뉴에서 고른 것은 부르는 쪽(__main__)의 함수를 한 번 부른다.
- 메뉴를 띄울 때는 숨은 창이 맨 앞이 되어야 한다(그래야 다른 곳을 누르면 메뉴가 닫힌다). 사용자가 아이콘을 눌렀을 때만이다.
- 게임이 맨 앞이 아니면 오버레이의 옆 창은 보이지 않으므로, 트레이에서 누른 일의 안내는 아이콘의 알림으로, 끝낼지 묻는 것은
  보통 확인 창으로 보인다. 글은 오버레이와 같다(overlay_view).
"""
import ctypes
import struct
import threading
from ctypes import wintypes

from . import overlay_view as view

NAME = "poe2-tracker"
STATS, QUIT, UPDATE = 1, 2, 3
MENU = ((STATS, "통계 열기"), (QUIT, "끝내기"))

WM_DESTROY, WM_CLOSE, WM_NULL, WM_CANCELMODE, WM_CONTEXTMENU = 0x0002, 0x0010, 0x0000, 0x001F, 0x007B
WM_APP = 0x8000
WM_ICON, WM_TIP, WM_TELL = WM_APP + 1, WM_APP + 2, WM_APP + 3
NIN_SELECT, NIN_KEYSELECT = 0x0400, 0x0401
NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETVERSION = 0, 1, 2, 4
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO, NIF_SHOWTIP = 0x01, 0x02, 0x04, 0x10, 0x80
NIIF_INFO, NIIF_WARNING, NIIF_NOSOUND = 0x01, 0x02, 0x10
NOTIFYICON_VERSION_4 = 4
MB_YESNO, MB_ICONWARNING, MB_DEFBUTTON2, MB_SETFOREGROUND, MB_TOPMOST = 0x4, 0x30, 0x100, 0x10000, 0x40000
IDYES = 6
CLOSING_EVENTS = (2, 5, 6)      # 콘솔 창 닫기, 로그오프, 시스템 종료

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
CONSOLE_HANDLER = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HANDLE),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE), ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR)]


class NOTIFYICONDATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT), ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HANDLE), ("szTip", wintypes.WCHAR * 128),
                ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD), ("szInfo", wintypes.WCHAR * 256),
                ("uVersion", wintypes.UINT), ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HANDLE)]


def _user32():
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASS)]
    u.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    u.CreateWindowExW.restype = wintypes.HWND
    u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD] + [ctypes.c_int] * 4 + [
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    u.DestroyWindow.argtypes = [wintypes.HWND]
    u.DefWindowProcW.restype = ctypes.c_ssize_t
    u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    u.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.SetForegroundWindow.argtypes = [wintypes.HWND]
    u.CreatePopupMenu.restype = wintypes.HMENU
    u.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    u.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                 wintypes.LPVOID]
    u.DestroyMenu.argtypes = [wintypes.HMENU]
    u.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    u.CreateIconFromResourceEx.restype = wintypes.HANDLE
    u.CreateIconFromResourceEx.argtypes = [ctypes.c_char_p, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD, ctypes.c_int,
                                           ctypes.c_int, wintypes.UINT]
    u.DestroyIcon.argtypes = [wintypes.HANDLE]
    return u


def _shell32():
    s = ctypes.WinDLL("shell32")
    s.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATA)]
    return s


def tip_text(recording):
    return f"{NAME} · {'기록 중' if recording else '기록 꺼짐'}"


def balloon(event):
    """트레이에서 누른 통계의 안내: (제목, 글, 경고인지). 오버레이의 옆 창과 같은 글이다."""
    p = view.menu_popup(event, 0)
    return p.title, "\n".join(p.lines), event["state"] in ("failed", "refused")


def quit_text(status):
    """끝내면 잃는 것이 있을 때 물을 글(오버레이의 [끝내기]와 같다). 없으면 None(묻지 않는다)."""
    question = view.quit_question(status)
    if not question:
        return None
    p = view.quit_popup(question, 0)
    return "\n\n".join([p.title] + p.lines)


def update_text(status):
    """업데이트로 끄면 잃는 것이 있을 때 물을 글과 그 까닭. 맵 안이면 묻지 않는다(부르는 쪽이 거절한다)."""
    question = view.quit_question(status)
    if not question or status.get("in_map"):
        return None, None
    return "\n\n".join([view.UPDATE_QUESTION, question, view.QUIT_KEEPS]), question


def draw(size):
    """아이콘 그림: 금색 테두리의 어두운 마름모와 가운데 금색 마름모(사용자 결정 2026-12-23. 통계 화면의 표지와
    같은 모양이고, 코드로 그린 것이라 게임 그림이 아님). 위에서 아래로 BGRA."""
    dark, gold, n = (0x12, 0x17, 0x1C), (0x4A, 0xB0, 0xE8), 4       # B, G, R / 한 픽셀을 n*n으로 나눠 가장자리를 다듬는다
    edge = 0.5 - max(0.13, 2.1 / size)      # 작은 크기에서도 테두리가 끊기지 않게
    out = bytearray()
    for py in range(size):
        for px in range(size):
            hit = {dark: 0, gold: 0}
            for i in range(n * n):
                x, y = (px + (i % n + 0.5) / n) / size, (py + (i // n + 0.5) / n) / size
                r = abs(x - 0.5) + abs(y - 0.5)
                if r <= 0.5:
                    hit[gold if r > edge or r < 0.17 else dark] += 1
            total = hit[dark] + hit[gold]
            out += bytes((dark[c] * hit[dark] + gold[c] * hit[gold]) // total if total else 0 for c in range(3))
            out.append(255 * total // (n * n))
    return bytes(out)


def icon_png(size):
    """draw의 그림을 PNG로(통계 화면의 아이콘, 실행 파일 아이콘의 256px)."""
    from .png import encode_png
    rgba = bytearray(draw(size))
    rgba[0::4], rgba[2::4] = rgba[2::4], rgba[0::4]
    return encode_png(size, size, [bytes(rgba[y * size * 4:(y + 1) * size * 4]) for y in range(size)])


def icon_resource(size):
    """draw의 그림을 아이콘 자원(BITMAPINFOHEADER + 아래에서 위로 BGRA + 1비트 마스크)으로."""
    pixels, row = draw(size), size * 4
    rows = [pixels[y * row:(y + 1) * row] for y in range(size)]
    mask = bytes((size + 31) // 32 * 4 * size)
    return struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0) + b"".join(reversed(rows)) + mask


class Tray:
    """on_stats(), on_quit(): 메뉴에서 고르면 트레이 스레드에서 한 번 부른다(받는 쪽이 자기 스레드로 넘긴다).
    status() -> 지금 기록 상태(끝내기를 물을지 정하려고. [끝내기]를 고를 때만 부른다)."""

    def __init__(self, on_stats, on_quit, status, recording=False, log=print):
        self.on_stats, self.on_quit, self.status, self.log = on_stats, on_quit, status, log
        self.tip = tip_text(recording)
        self.last = None            # 마지막으로 들은 기록 상태(지금 상태를 읽지 못할 때만 쓴다)
        self.told = []              # 띄울 알림 (제목, 글, 경고인지)
        self.asked = False          # 통계를 트레이에서 눌렀는지(오버레이에서 누른 것은 알리지 않는다)
        self.update = self.on_update = None     # 새 버전이 있을 때만(set_update)
        self.update_asked = False   # 업데이트를 트레이에서 눌렀는지
        self.busy = False           # 메뉴나 확인 창이 떠 있음
        self.added = False
        self.closing = False
        self.hwnd = self.icon = None
        self.thread = None
        self.ready = threading.Event()
        self.lock = threading.Lock()    # 지운 뒤에 다시 올리지 않게

    # ---- 다른 스레드에서

    def start(self):
        """아이콘을 띄운다. 띄우지 못해도 프로그램은 그대로 돈다."""
        self.u, self.shell = _user32(), _shell32()
        self.thread = threading.Thread(target=self._run, name="tray", daemon=True)
        self.thread.start()
        self.ready.wait(5)
        # 콘솔 창을 닫으면 finally 없이 끝나므로 그때도 지운다. 끝내는 일은 원래 처리기에 맡긴다(False)
        self._console = CONSOLE_HANDLER(self._on_console)
        ctypes.windll.kernel32.SetConsoleCtrlHandler(self._console, True)
        return self

    def set_status(self, state):
        """기록 상태가 바뀜(Actions.listeners). 글이 달라질 때만 고친다. 탐색기를 기다리지 않게 트레이 스레드에 맡긴다."""
        self.last = state
        tip = tip_text(state["recording"])
        if tip != self.tip:
            self.tip = tip
            self._post(WM_TIP)

    def event(self, ev):
        """통계의 진행·끝·실패·거절(overlay_view.menu_popup이 받는 모양). 트레이에서 누른 통계만 알린다."""
        if ev.get("name") == "app_update":
            if self.update_asked and ev["state"] != "progress":     # 진행은 알림으로 되풀이하지 않는다
                self.told.append(balloon(ev))
                self._post(WM_TELL)
            return
        if not self.asked or ev.get("type") != "menu" or ev.get("name") != "stats":
            return
        if ev["state"] != "started":
            self.asked = False
        if ev["state"] != "done":       # 끝나면 브라우저가 열린다
            self.told.append(balloon(ev))
            self._post(WM_TELL)

    def set_update(self, offer, on_update):
        """메뉴에 새 버전 한 줄을 둔다. on_update(받아들인 글 또는 None): 그 줄을 고르면 트레이 스레드에서 부른다."""
        self.update, self.on_update = offer, on_update

    def stop(self):
        """아이콘을 지우고 스레드를 끝낸다. 여러 번 불러도 된다."""
        if self.thread is None:
            return
        ctypes.windll.kernel32.SetConsoleCtrlHandler(self._console, False)
        self.remove()
        self._post(WM_CLOSE)
        if threading.current_thread() is not self.thread:
            self.thread.join(2)

    def remove(self):
        with self.lock:
            self.closing = True
            if self.added:
                self.added = False
                self._notify(NIM_DELETE)

    def _on_console(self, kind):
        if kind in CLOSING_EVENTS:
            self.remove()
        return False

    def _post(self, message):
        if self.hwnd:
            self.u.PostMessageW(self.hwnd, message, 0, 0)

    # ---- 트레이 스레드

    def _notify(self, action, flags=0, **fields):
        data = NOTIFYICONDATA(cbSize=ctypes.sizeof(NOTIFYICONDATA), hWnd=self.hwnd, uID=1, uFlags=flags, **fields)
        return bool(self.shell.Shell_NotifyIconW(action, ctypes.byref(data)))

    def _add(self):
        """아이콘을 올린다. 탐색기가 아직 없어 실패하면 탐색기가 뜰 때(TaskbarCreated) 다시 부른다."""
        with self.lock:
            if self.closing:
                return
            # TaskbarCreated는 화면 배율이 바뀔 때도 온다. 그때는 아이콘이 남아 있어 그냥 올리면 실패하므로 먼저 지운다
            if self.added:
                self._notify(NIM_DELETE)
            self.added = self._notify(NIM_ADD, NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_SHOWTIP, uCallbackMessage=WM_ICON,
                                      hIcon=self.icon, szTip=self.tip)
            if self.added:
                self._notify(NIM_SETVERSION, uVersion=NOTIFYICON_VERSION_4)

    def _run(self):
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetModuleHandleW.restype = wintypes.HINSTANCE
        kernel.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        module, name = kernel.GetModuleHandleW(None), f"{NAME}-tray-{id(self):x}"
        proc = WNDPROC(self._proc)
        try:
            try:        # 누른 자리(실제 픽셀)에 메뉴를 띄우려고. 이 스레드에만
                self.u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
            except AttributeError:
                pass
            self.u.RegisterClassW(ctypes.byref(WNDCLASS(lpfnWndProc=proc, hInstance=module, lpszClassName=name)))
            self.created = self.u.RegisterWindowMessageW("TaskbarCreated")
            # 메시지 전용 창은 TaskbarCreated(모든 최상위 창에 보내는 것)를 받지 못해 숨은 보통 창으로 둔다
            self.hwnd = self.u.CreateWindowExW(0x80, name, NAME, 0x80000000, 0, 0, 0, 0, None, None, module, None)
            if not self.hwnd:
                raise ctypes.WinError(ctypes.get_last_error())
            size = max(16, min(64, self.u.GetSystemMetrics(49)))    # SM_CXSMICON
            data = icon_resource(size)
            self.icon = self.u.CreateIconFromResourceEx(data, len(data), True, 0x00030000, size, size, 0)
            self._add()
            if not self.added:
                self.log("  [트레이] 아이콘을 띄우지 못했습니다. 작업 표시줄이 다시 뜨면 올립니다.")
        except Exception as err:
            self.log(f"  [트레이] 아이콘 없이 실행합니다: {err!r}")
        finally:
            self.ready.set()
        if self.hwnd:
            msg = wintypes.MSG()
            while self.u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:    # 막혀서 기다린다
                self.u.DispatchMessageW(ctypes.byref(msg))
            self.hwnd = None
        if self.icon:
            self.u.DestroyIcon(self.icon)
        self.u.UnregisterClassW(name, module)

    def _proc(self, hwnd, message, wparam, lparam):
        try:
            if message == WM_ICON:
                if lparam & 0xFFFF in (WM_CONTEXTMENU, NIN_SELECT, NIN_KEYSELECT):
                    x, y = struct.unpack("<hh", struct.pack("<I", wparam & 0xFFFFFFFF))
                    self._menu(x, y)
                return 0
            if message == WM_TIP:
                if self.added:
                    self._notify(NIM_MODIFY, NIF_TIP | NIF_SHOWTIP, szTip=self.tip)
                return 0
            if message == WM_TELL:
                while self.told:
                    title, text, warn = self.told.pop(0)
                    if self.added:
                        self._notify(NIM_MODIFY, NIF_INFO | NIF_SHOWTIP, szInfoTitle=title[:63], szInfo=text[:255],
                                     dwInfoFlags=(NIIF_WARNING if warn else NIIF_INFO) | NIIF_NOSOUND)
                return 0
            if message == self.created:     # 탐색기가 다시 떴다
                self._add()
                return 0
            if message == WM_CLOSE:
                self.u.SendMessageW(wintypes.HWND(hwnd), WM_CANCELMODE, 0, 0)      # 열린 메뉴를 닫는다
                self.u.DestroyWindow(hwnd)      # 확인 창은 이 창의 것이라 같이 닫힌다
                return 0
            if message == WM_DESTROY:
                self.u.PostQuitMessage(0)
                return 0
        except Exception as err:
            self.log(f"[트레이] 처리 중 오류: {err!r}")
        return self.u.DefWindowProcW(hwnd, message, wparam, lparam)

    def _menu(self, x, y):
        if self.busy or self.closing:
            return
        self.busy = True
        try:
            menu = self.u.CreatePopupMenu()
            offer = self.update
            for item, text in (((UPDATE, view.app_update_label(offer)),) if offer else ()) + MENU:
                self.u.AppendMenuW(menu, 0, item, text)
            self.u.SetForegroundWindow(self.hwnd)       # 이래야 다른 곳을 누르면 메뉴가 닫힌다
            chosen = self.u.TrackPopupMenu(menu, 0x0100 | 0x0080 | 0x0002, x, y, 0, self.hwnd, None)  # 고른 것을 돌려받음
            self.u.PostMessageW(self.hwnd, WM_NULL, 0, 0)
            self.u.DestroyMenu(menu)
            if not self.closing:
                self.choose(chosen)
        finally:
            self.busy = False

    def choose(self, item):
        if item == STATS:
            self.asked = True
            self.on_stats()
        elif item == UPDATE:
            text, question = update_text(self.status() or self.last) if self.update["can"] else (None, None)
            if text is None or self.ask(text):
                self.update_asked = True
                self.on_update(question)
        elif item == QUIT:
            text = quit_text(self.status() or self.last)
            if text is None or self.ask(text):
                self.on_quit()

    def ask(self, text):
        """잃는 것이 있을 때만 뜨는 확인 창. 처음 고른 단추는 [아니요]다."""
        return self.u.MessageBoxW(self.hwnd, text, NAME, MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2 | MB_SETFOREGROUND
                                  | MB_TOPMOST) == IDYES


def status_reader(loop, actions, timeout=2):
    """지금 기록 상태를 단축키 스레드에서 읽어 돌려주는 함수(그 스레드의 DB 연결을 쓴다). 답이 늦으면 None."""
    def read():
        got, done = [], threading.Event()

        def work():
            try:
                got.append(actions.status())
            finally:
                done.set()
        if loop.call(work, "트레이 끝내기"):
            done.wait(timeout)
        return got[0] if got else None
    return read


def stats_opener(root, log_dir, in_map, tell):
    """오버레이가 없을 때(--no-overlay) 통계를 여는 함수. 조건과 띄우는 길은 오버레이의 [통계]와 같다(menu.Launcher)."""
    from .menu import Launcher, last_line

    def report(state, **more):
        ev = dict(more, type="menu", name="stats", state=state)
        text = " ".join(view.menu_popup(ev, 0).lines)
        print(f"  [stats] {text}")
        tell(ev)

    def ended(name, code, log):
        if code:
            report("failed", text=last_line(log) or f"끝 코드 {code}", log=log)
        else:
            report("done")
    launcher = Launcher(root, log_dir, ended,
                        started=lambda process: ctypes.windll.user32.AllowSetForegroundWindow(process.pid))

    def open_stats():
        refusal = view.menu_refusal("stats", {"in_map": in_map()})
        if refusal:
            return report("refused", text=refusal)
        try:
            report("started" if launcher.start("stats", ("stats",)) else "busy")
        except OSError as err:
            report("failed", text=f"띄우지 못했습니다: {err}")
    open_stats.running = lambda: launcher.running("stats")
    return open_stats
