"""보상 캡처를 잊지 않게 하는 알림 띠와 아이콘 반짝임(사용자 결정 2026-12-22, docs/overlay.md "캡처 알림").

- 조건은 overlay_view.capture_due다(로그와 기록 상태만 본다). 은신처 입장은 띠를 띄울 뿐 화면을 읽지 않는다. 캡처에 아이템이
  보이지 않았으면 empty_capture_seconds 동안 그대로 두고 다시 캡처하기를 기다린다. 그 타이머는 띠를 내리는 데만 쓴다.
- 띠: 은신처에 있을 때만 보이는, 게임 창 위쪽 가운데의 창 하나. 안내: 반짝이는 아이콘 옆의 "오른쪽 클릭으로 캡처". 둘 다 게임이 맨 앞일 때만 보이고,
  포커스와 클릭을 받지 않는다(클릭은 게임으로 지나간다). 처음 필요할 때 만들고 타이머가 없다.
- 다음 할 일 안내(guide): 캡처할 것이 없을 때 띠 자리에 작고 차분한 모양으로 지금 누를 키 하나(overlay_view.next_step).
  은신처에서만, 설정 overlay.next_step으로 끈다. 상태가 바뀔 때만 다시 그린다.
- 반짝임: 접힌 아이콘이 보이고 오른쪽 클릭이 캡처인 동안만 0.5초마다 색을 바꾼다. 그 밖에는 타이머를 걸지 않는다.
- click(): 반짝이는 아이콘을 오른쪽 클릭하면 캡처를 한 번 부탁한다. 결과가 오기 전의 클릭은 버린다. 반짝이지 않으면 아무 일도 없다.
- 화면에 찍히지 않게: 띠와 안내의 자리를 Overlay.rects에 넣어, 보상 칸과 겹치면 capture_guard가 다른 창과 함께 숨긴다.
"""
import ctypes
import tkinter as tk
from ctypes import wintypes

from . import overlay_view as view

BLINK_MS = 500


def game_rect(class_name):
    """게임 창 안쪽(테두리 뺀)의 화면 자리 (x, y, w, h). 없거나 최소화돼 있으면 None. 창의 자리만 묻는다
    (게임 프로세스를 열거나 창 내용을 읽지 않는다)."""
    if not class_name:
        return None
    user32 = ctypes.WinDLL("user32")
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    hwnd = user32.FindWindowW(class_name, None)
    rect, origin = wintypes.RECT(), wintypes.POINT(0, 0)
    if not hwnd or not user32.GetClientRect(hwnd, ctypes.byref(rect)) or not rect.right or not rect.bottom:
        return None
    if not user32.ClientToScreen(hwnd, ctypes.byref(origin)):
        return None
    return origin.x, origin.y, rect.right, rect.bottom


class Note:
    """포커스와 클릭을 받지 않는 작은 글 창(띠, 아이콘 옆 안내). 처음 보일 때 만든다."""

    def __init__(self, overlay, fg, bg, edge, small_fg=None):
        self.o = overlay
        self.colors = fg, bg, edge, small_fg or fg
        self.win = self.hwnd = None
        self.shown = False
        self.rect = None

    def _create(self):
        from .overlay import no_activation, prepare_window
        fg, bg, edge, small_fg = self.colors
        with no_activation():       # 게임에서 포커스를 가져가지 않게
            self.win = tk.Toplevel(self.o.root)
            self.hwnd = prepare_window(self.win)
            self.win.configure(bg=edge)
            self.body = tk.Frame(self.win, bg=bg)
            self.body.pack(padx=2, pady=2)
            self.big = tk.Label(self.body, fg=fg, bg=bg)
            self.big.pack()
            self.small = tk.Label(self.body, fg=small_fg, bg=bg)
            self.win.deiconify()
            self.win.update_idletasks()

    def show(self, fill):
        """fill(self) -> 글과 크기를 정한 뒤의 자리 (x, y)."""
        if self.win is None:
            self._create()
        x, y = fill(self)
        self.rect = (int(x), int(y), self.win.winfo_reqwidth(), self.win.winfo_reqheight())
        self.win.geometry(f"+{int(x)}+{int(y)}")
        self._visible(True)

    def hide(self):
        self._visible(False)

    def _visible(self, on):
        from .overlay import WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TRANSPARENT, set_exstyle
        if on == self.shown:
            return
        self.shown = on
        self.win.attributes("-alpha", self.o._alpha("popup_alpha", 0.95) if on else 0.0)
        # Tk가 투명도를 바꾸며 창 스타일을 다시 쓸 수 있어 뒤에 준다. 보이는 동안에도 클릭은 게임으로 지나간다
        set_exstyle(self.hwnd, add=WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT)

    def text(self, big, size, small=None, small_size=0):
        """글을 넣고 창의 크기를 돌려준다."""
        self.big.configure(text=big, font=("Malgun Gothic", -size, "bold"))
        if small:
            self.small.configure(text=small, font=("Malgun Gothic", -small_size))
            self.small.pack()
        else:
            self.small.pack_forget()
        self.win.update_idletasks()
        return self.win.winfo_reqwidth(), self.win.winfo_reqheight()


class CaptureReminder:
    """overlay: Overlay. area() -> (게임 창 자리 또는 None, 보상을 읽을 칸 자리 또는 None).
    모두 메인 스레드에서 부른다."""

    def __init__(self, overlay, area=None):
        self.o = overlay
        self.area = area or (lambda: (None, None))
        self.status = None
        self.due = False
        self.empty = False          # 방금 한 캡처에 아이템이 보이지 않아 다시 캡처하기를 기다리는 중
        self.empty_job = None
        self.waiting = False        # 아이콘을 눌러 캡처를 부탁하고 결과를 기다리는 중
        c = view.COLORS
        self.banner = Note(overlay, c["bg"], c["warn"], c["bg"])
        self.hint = Note(overlay, c["warn"], c["panel"], c["warn"])
        self.guide = Note(overlay, c["text"], c["panel"], view.ICON_RING, c["note"])
        self.job = None             # 반짝임 타이머
        self.lit = False
        self.base = (c["crit"], view.ICON_RING)     # 반짝이지 않을 때의 아이콘 색

    def update(self, status):
        """기록 상태가 바뀜(Overlay.set_status). 그리기는 apply()."""
        self.status = status
        self.waiting = False
        if self.empty and not view.capture_empty(status):   # 다시 캡처함, 버림, 다음 맵, 기록 끝
            self._stop_waiting()
        self._decide()

    def _decide(self):
        self.due = bool(self.status) and (view.capture_due(self.status) or self.empty)

    def captured(self, event):
        """캡처 결과(Actions.on_event의 captured). 이어서 상태가 온다."""
        self.waiting = False
        self._stop_waiting()
        seconds = float(self.o.s.get("empty_capture_seconds", 20))
        if not event["occupied"] and seconds > 0:
            self.empty = True
            self.empty_job = self.o.root.after(int(seconds * 1000), self._give_up)

    def _stop_waiting(self):
        self.empty = False
        if self.empty_job:
            self.o.root.after_cancel(self.empty_job)
            self.empty_job = None

    def settle(self):
        """"저장할까요?"에 답했다: 아이템이 안 보인 캡처라도 더 기다리지 않는다."""
        self._stop_waiting()
        self._decide()

    def _give_up(self):
        """그동안 다시 캡처하지 않았다: 그 캡처를 그대로 두고 띠를 내린다. 화면을 읽지 않는다."""
        self.empty_job = None
        self.settle()
        self.o.capture_settled()

    def clickable(self):
        """접힌 아이콘을 오른쪽 클릭하면 캡처인지."""
        return self.due and bool(self.o.s.get("icon_capture", True))

    def click(self):
        """접힌 아이콘을 오른쪽 클릭했다."""
        if self.clickable() and not self.waiting:
            self.waiting = True
            self.apply()
            self.o.commands["capture_icon"]()

    def click_done(self):
        """캡처하지 못했다: 다시 누를 수 있게."""
        self.waiting = False
        self.apply()

    # ---- 그리기

    def apply(self):
        """지금 상태에 맞게 띠와 안내를 보이거나 숨기고 반짝임을 켜거나 끈다(Overlay._apply_visibility가 부른다)."""
        o = self.o
        visible = o.front and not o.capture_hidden
        blink = visible and not o.expanded and self.clickable() and not self.waiting
        if blink and o.popup_model is None:     # 옆 창이 있으면 같은 자리라 안내를 접어 둔다
            self.hint.show(self._fill_hint)
        else:
            self.hint.hide()
        # 띠는 은신처에서만(사용자 결정 2026-12-23: 맵 안 위쪽에는 다른 프로그램이 띄운다). 어디인지 모르면 숨긴다
        home = visible and view.at_home(self.status)
        if home and self.due and o.s.get("capture_banner", True):
            self.banner.show(self._fill_banner)
        else:
            self.banner.hide()
        if home and not self.due and o.s.get("next_step", True) and view.next_step(self.status, o.reminder_runs):
            self.guide.show(self._fill_guide)
        else:
            self.guide.hide()
        if blink and self.job is None:
            self._tick()
        elif not blink and self.job is not None:
            o.root.after_cancel(self.job)
            self.job = None
            self.lit = False
            self._draw_icon()
        o._update_rects()

    def paint(self, fill, ring):
        """아이콘의 평소 색이 바뀜."""
        self.base = (fill, ring)
        self._draw_icon()

    def _tick(self):
        self.lit = not self.lit
        self._draw_icon()
        self.job = self.o.root.after(BLINK_MS, self._tick)

    def _draw_icon(self):
        fill, ring = view.BLINK if self.lit else self.base
        self.o.icon.itemconfigure(self.o.icon_dot, fill=fill, outline=ring)

    def _fill_hint(self, note):
        note.body.configure(padx=8, pady=4)
        size = note.text(view.ICON_HINT, 14)
        return view.popup_origin(self.o.window_rect, size, self.o._monitor(), *self.o.direction)

    def _fill_banner(self, note):
        """글과 자리. 게임 창의 크기에 맞춘다(보일 때, 상태가 바뀔 때만)."""
        return self._fill_top(note, view.banner_lines(self.status, bool(self.o.s.get("icon_capture", True)), self.empty))

    def _fill_guide(self, note):
        return self._fill_top(note, view.next_step(self.status, self.o.reminder_runs), view.GUIDE_SCALE)

    def _fill_top(self, note, lines, scale=1):
        game, grid = self.area()
        game = game or self.o._monitor()
        big, small, pad = (max(11, round(n * scale)) for n in view.banner_scale(game))
        text, more = lines
        note.body.configure(padx=pad * 2, pady=pad // 2)
        size = note.text(text, big, more, small)
        popup = self.o.popup_rect if self.o.popup_model is not None else None
        return view.banner_origin(game, size, [r for r in (grid, self.o.window_rect, popup, *self.hint_rects()) if r])

    def hint_rects(self):
        return [self.hint.rect] if self.hint.shown else []

    def rects(self):
        """보이는 띠, 다음 할 일 안내, 아이콘 옆 안내의 자리(캡처 때 보상 칸과 겹치는지 보려고)."""
        return self.hint_rects() + [n.rect for n in (self.banner, self.guide) if n.shown]
