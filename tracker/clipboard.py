"""클립보드의 글자를 한 번 읽거나(등록 키) 한 번 쓴다(오버레이의 [정규식], write_text). Windows, ctypes. 사용자가 누를 때만 부른다.

변화를 감시하거나, 키 입력을 보내지 않는다(Ctrl+C는 copykey.py). 실패하면 다시 시도하지 않는다.
sequence()와 wait_copied()는 내용이 아니라 클립보드의 순번만 본다: 등록 키로 Ctrl+C를 보낸 뒤 게임이 복사를 마쳤는지
알려고, 그때만 COPY_SECONDS까지 본다(늘 지켜보지 않는다).
"""
import ctypes
import time
from ctypes import wintypes

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 2
COPY_SECONDS = 0.5      # Ctrl+C를 보낸 뒤 순번이 바뀌기를 기다리는 상한
STEP_SECONDS = 0.01


class ClipboardError(Exception):
    pass


def _api():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalSize.restype = ctypes.c_size_t
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    return user32, kernel32


def sequence():
    """클립보드 순번(내용이 바뀔 때마다 는다). 클립보드를 열거나 내용을 읽지 않는다."""
    user32 = ctypes.WinDLL("user32")
    user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
    return user32.GetClipboardSequenceNumber()


def wait_copied(before, sequence=sequence, sleep=time.sleep, clock=time.monotonic):
    """순번이 before에서 바뀌고 한 번 더 봐도 그대로일 때까지(비우기와 쓰기가 따로 순번을 올린다) 기다린다.
    걸린 시간(초), COPY_SECONDS 안에 바뀌지 않으면 None(복사된 것이 없음)."""
    start, last = clock(), before
    while True:
        now = sequence()
        if now != before and now == last:
            return clock() - start
        if clock() - start >= COPY_SECONDS:
            return None if now == before else clock() - start
        last = now
        sleep(STEP_SECONDS)


def read_text():
    """클립보드의 글자. 글자가 없으면 ''. 열지 못하면 ClipboardError(다시 시도하지 않음)."""
    user32, kernel32 = _api()
    if not user32.OpenClipboard(None):
        raise ClipboardError("다른 프로그램이 클립보드를 쓰고 있습니다")
    try:
        if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return ""
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            size = kernel32.GlobalSize(handle) // 2     # UTF-16 글자 수(끝의 0 포함)
            return ctypes.wstring_at(ptr, size).split("\0", 1)[0]
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def write_text(text, hwnd, api=_api):
    """클립보드를 text로 바꾼다. 읽지 않는다. 열거나 쓰지 못하면 ClipboardError(다시 시도하지 않음).
    hwnd: 이 프로그램의 창(주인 없이 비우면 SetClipboardData가 실패한다, Microsoft OpenClipboard 문서).
    넣을 것을 먼저 만든 뒤에 비운다: 메모리가 모자라 실패해도 있던 내용은 남는다."""
    user32, kernel32 = api()
    data = text.encode("utf-16-le", "surrogatepass") + b"\0\0"
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not handle:
        raise ClipboardError("메모리가 모자랍니다")
    given = False       # SetClipboardData가 성공하면 메모리는 Windows 것이다
    try:
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            raise ClipboardError("메모리를 쓰지 못했습니다")
        ctypes.memmove(ptr, data, len(data))
        kernel32.GlobalUnlock(handle)
        if not user32.OpenClipboard(hwnd):
            raise ClipboardError("다른 프로그램이 클립보드를 쓰고 있습니다")
        try:
            given = bool(user32.EmptyClipboard() and user32.SetClipboardData(CF_UNICODETEXT, handle))
        finally:
            user32.CloseClipboard()
        if not given:
            raise ClipboardError("클립보드에 쓰지 못했습니다")
    finally:
        if not given:
            kernel32.GlobalFree(handle)
