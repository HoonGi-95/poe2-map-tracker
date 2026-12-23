"""화면의 한 영역을 한 번 복사한다(Windows GDI, 표준 라이브러리 ctypes).

- 화면(데스크톱)에 보이는 픽셀만 복사한다. 게임 프로세스, 메모리, 창 내용에는 손대지 않는다.
- 호출 한 번에 정확히 한 번 복사한다. 이 모듈은 스스로 다시 시도하거나 반복하지 않는다.
  언제 부르는지는 부르는 쪽(캡처 키)이 정한다.
- 읽을 영역(보상을 읽을 칸)과 그 둘레 MARGIN픽셀만 복사한다. 인식이 칸 위치를 몇 픽셀 옮겨 보기 때문이다.
"""
import ctypes
from ctypes import wintypes
from dataclasses import dataclass

from .grid import Grid

MARGIN = 8      # 읽을 영역 둘레로 더 복사할 픽셀. vision.ALIGN + NEAR_SHIFT보다 넉넉하게

SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
DIB_RGB_COLORS = 0
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79


class CaptureError(Exception):
    pass


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
    ]


_dpi_set = False


def use_physical_pixels():
    """화면 배율(125% 등)이 있어도 실제 픽셀 좌표로 복사하도록 이 프로세스를 DPI 인식으로 둔다.
    설정의 칸 위치는 스크린샷(실제 픽셀) 기준이기 때문이다. 이 프로세스에만 영향이 있다."""
    global _dpi_set
    if _dpi_set:
        return
    _dpi_set = True
    user32 = ctypes.windll.user32
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):     # PER_MONITOR_AWARE_V2
            return
    except AttributeError:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        user32.SetProcessDPIAware()


def screen_bounds():
    """가상 화면(모니터 전체)의 (왼쪽, 위, 너비, 높이)."""
    m = ctypes.windll.user32.GetSystemMetrics
    return m(SM_XVIRTUALSCREEN), m(SM_YVIRTUALSCREEN), m(SM_CXVIRTUALSCREEN), m(SM_CYVIRTUALSCREEN)


def region_for(grid, bounds):
    """grid를 읽는 데 필요한 화면 영역 (왼쪽, 위, 너비, 높이). 읽을 칸이 화면 밖이면 CaptureError."""
    sx, sy, sw, sh = bounds
    x0, y0 = grid.origin(0, 0)
    x1, y1 = grid.origin(grid.cols - 1, grid.rows - 1)
    x1 += grid.cell
    y1 += grid.cell
    if x0 < sx or y0 < sy or x1 > sx + sw or y1 > sy + sh:
        raise CaptureError(
            f"보상을 읽을 칸({x0},{y0})-({x1},{y1})이 화면({sx},{sy})-({sx + sw},{sy + sh}) 밖에 있습니다. "
            "인벤토리를 연 채 오버레이의 [더 보기] → [보상 칸 정하기]로 다시 정하세요.")
    left, top = max(x0 - MARGIN, sx), max(y0 - MARGIN, sy)
    right, bottom = min(x1 + MARGIN, sx + sw), min(y1 + MARGIN, sy + sh)
    return left, top, right - left, bottom - top


@dataclass
class LocalGrid(Grid):
    """화면 좌표의 grid를 (left, top)에서 시작하는 복사본에서 쓴다. 칸 위치를 화면 좌표에서 반올림한 뒤
    옮기므로, 화면 전체 스크린샷에서 읽을 때와 같은 픽셀을 본다."""
    left: int = 0
    top: int = 0

    def origin(self, col, row):
        x, y = super().origin(col, row)
        return x - self.left, y - self.top


def local_grid(grid, left, top):
    return LocalGrid(grid.x, grid.y, grid.pitch, grid.cols, grid.rows, left, top)


def grab(left, top, width, height):
    """화면 (left, top)부터 width x height를 한 번 복사한다. RGBA 행 목록."""
    # 핸들은 64비트라 인자·반환 형식을 모두 적는다. 따로 불러온 DLL 객체에 적어 다른 코드에 영향이 없게 한다.
    user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    gdi32.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]

    screen = user32.GetDC(None)
    if not screen:
        raise CaptureError("화면을 열지 못했습니다.")
    mem = bitmap = old = None
    try:
        mem = gdi32.CreateCompatibleDC(screen)
        bitmap = gdi32.CreateCompatibleBitmap(screen, width, height)
        if not mem or not bitmap:
            raise CaptureError("화면 복사용 메모리를 만들지 못했습니다.")
        old = gdi32.SelectObject(mem, bitmap)
        if not gdi32.BitBlt(mem, 0, 0, width, height, screen, left, top, SRCCOPY | CAPTUREBLT):
            raise CaptureError("화면을 복사하지 못했습니다.")
        info = BITMAPINFOHEADER()
        info.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.biWidth, info.biHeight = width, -height    # 음수: 위에서 아래로
        info.biPlanes, info.biBitCount = 1, 32
        buf = ctypes.create_string_buffer(width * height * 4)
        gdi32.SelectObject(mem, old)
        old = None
        if gdi32.GetDIBits(mem, bitmap, 0, height, buf, ctypes.byref(info), DIB_RGB_COLORS) != height:
            raise CaptureError("복사한 화면을 읽지 못했습니다.")
    finally:
        if old:
            gdi32.SelectObject(mem, old)
        if bitmap:
            gdi32.DeleteObject(bitmap)
        if mem:
            gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)
    data = bytearray(buf.raw)
    data[0::4], data[2::4] = data[2::4], data[0::4]     # BGRA -> RGBA
    data[3::4] = b"\xff" * (width * height)
    stride = width * 4
    return [bytes(data[i:i + stride]) for i in range(0, len(data), stride)]


def grab_grid(grid):
    """grid를 읽는 데 필요한 영역을 한 번 복사한다. (RGBA 행 목록, 복사본 좌표의 grid)."""
    use_physical_pixels()
    left, top, width, height = region_for(grid, screen_bounds())
    rows = grab(left, top, width, height)
    return rows, local_grid(grid, left, top)
