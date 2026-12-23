"""게임에 Ctrl+C를 한 번 보낸다(등록 키 1회 = Ctrl+C 1회 + 클립보드 읽기 1회, 사용자 결정 2026-12-22).

이 프로그램이 게임에 보내는 입력은 이것 하나뿐이다. 보낼 키는 이 파일에 고정돼 있고 인자로 바꿀 수 없다.
- 부르는 곳은 둘이다: 관리자 권한 단축키 도우미(hotkey_helper)와, 도우미 없이 관리자 권한으로 켠 watch(hotkeys).
  둘 다 받은 단축키 하나에 한 번만 부른다(각자의 pressed 표시를 쓰고 지운다). 타이머, 로그, 화면으로 부르지 않는다.
- 보내기 직전에 맨 앞 창이 게임 창(class 이름)인지 본다. 아니면 보내지 않는다. 게임 프로세스는 열지 않는다.
- 조합키(Ctrl, Shift, Alt, Win)나 C가 눌려 있으면 떼어질 때까지 기다렸다 보낸다. 눌린 채로 보내면 Ctrl+Shift+C 같은
  엉뚱한 조합이 되고, 우리가 떼는 Ctrl이 사용자가 누르고 있는 Ctrl을 뗀 것으로 만든다. MODIFIER_SECONDS 안에 떼지
  않으면 보내지 않는다. 그래서 보낸 뒤의 조합키 상태는 보내기 전과 같다(모두 뗌).
- 네 이벤트를 SendInput 한 번으로 넣는다(사용자의 입력과 섞이지 않는다). 다시 시도하지 않는다.
"""
import ctypes
import time
from ctypes import wintypes

VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN, VK_C = 0x10, 0x11, 0x12, 0x5B, 0x5C, 0x43
WAIT_KEYS = (VK_CONTROL, VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN, VK_C)     # 모두 떼어져 있어야 보낸다
MODIFIER_SECONDS = 1.0
STEP_SECONDS = 0.01
INPUT_KEYBOARD, KEYEVENTF_KEYUP = 1, 0x0002

# send()의 결과
SENT, NOT_FRONT, KEYS_DOWN, BLOCKED = "sent", "front", "keys", "blocked"


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):     # INPUT의 크기를 맞추는 데만 쓴다(마우스 입력은 보내지 않는다)
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _UNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _UNION)]


class Keyboard:
    """send()가 쓰는 Windows 함수. 시험에서는 가짜로 바꾼다."""

    def __init__(self):
        u = self.u = ctypes.WinDLL("user32", use_last_error=True)
        u.GetForegroundWindow.restype = wintypes.HWND
        u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.GetAsyncKeyState.argtypes = [ctypes.c_int]
        u.GetAsyncKeyState.restype = ctypes.c_short
        u.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
        u.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        u.SendInput.restype = wintypes.UINT

    def front_class(self):
        buf = ctypes.create_unicode_buffer(256)
        hwnd = self.u.GetForegroundWindow()
        return buf.value if hwnd and self.u.GetClassNameW(hwnd, buf, 256) else ""

    def is_down(self, vk):
        return self.u.GetAsyncKeyState(vk) < 0

    def send(self, events):
        """[(가상 키, 떼기인지)]를 한 번에 넣고 들어간 수를 돌려준다."""
        items = (INPUT * len(events))()
        for item, (vk, up) in zip(items, events):
            item.type = INPUT_KEYBOARD
            item.ki.wVk, item.ki.wScan = vk, self.u.MapVirtualKeyW(vk, 0)
            item.ki.dwFlags = KEYEVENTF_KEYUP if up else 0
        return self.u.SendInput(len(events), items, ctypes.sizeof(INPUT))


COPY = ((VK_CONTROL, False), (VK_C, False), (VK_C, True), (VK_CONTROL, True))


def send_copy(game_class, keyboard=None, sleep=time.sleep, clock=time.monotonic):
    """맨 앞 창의 class가 game_class일 때만 Ctrl+C를 한 번 보낸다. SENT, NOT_FRONT, KEYS_DOWN, BLOCKED.
    게임이 더 높은 권한이면 SendInput이 막혀도 성공으로 보일 수 있다(UIPI. 공식 문서). 복사됐는지는 부른 쪽이 클립보드
    순번으로 안다."""
    kb = keyboard or Keyboard()
    if not game_class:
        return NOT_FRONT
    end = clock() + MODIFIER_SECONDS
    while True:
        if kb.front_class() != game_class:      # 기다리는 동안 다른 창으로 갔을 때도
            return NOT_FRONT
        if not any(kb.is_down(vk) for vk in WAIT_KEYS):
            break
        if clock() >= end:
            return KEYS_DOWN
        sleep(STEP_SECONDS)
    done = kb.send(COPY)
    if done == len(COPY):
        return SENT
    if done:        # 일부만 들어갔다: 눌린 채로 남지 않게 떼기만 보낸다(Ctrl+C를 다시 보내지 않는다)
        kb.send(COPY[2:])
    return BLOCKED
