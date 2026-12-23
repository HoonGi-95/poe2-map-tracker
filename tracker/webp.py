"""WebP 그림을 Windows에 든 그림 해독기(WIC)로 푼다. 외부 라이브러리를 쓰지 않는다. update-data에서만 늦게 불러온다.

WebP는 Windows의 "WebP 이미지 확장"(Microsoft.WebpImageExtension)이 연다. Windows 11에는 처음부터 들어 있지만 지울 수 있는
앱이라 없는 PC가 있을 수 있다. 그때는 available()이 False다. Pillow와 견준 수치는 docs/recognition.md "poe.ninja 그림".
"""
import ctypes
from ctypes import wintypes

MAX_SIDE = 1024     # 이보다 큰 그림은 풀지 않는다(아이콘은 108px)
# 코드로 만든 2x2 반투명 그림(손실 + 알파, poe.ninja 그림과 같은 형식). 이 PC가 WebP를 여는지 보는 데 쓴다
PROBE = bytes.fromhex(
    "524946465600000057454250565038580a00000010000000010000010000414c504805000000008080808000565038202a0000009001"
    "009d012a0200020002c04c25a00274ba00039800feec265f5f0053d51ffce25fc91fa05da0000000")

_P = ctypes.c_void_p


def _guid(text):
    """GUID 글을 메모리 모양으로(앞 세 묶음은 바이트 순서가 거꾸로). uuid 모듈은 실행 파일에 DLL 셋을 더 끌고 와서 쓰지 않는다."""
    a, b, c, d, e = (bytes.fromhex(part) for part in text.split("-"))
    return (ctypes.c_ubyte * 16).from_buffer_copy(a[::-1] + b[::-1] + c[::-1] + d + e)


_FACTORY = _guid("cacaf262-9370-4615-a13b-9f5539da4c0a")        # CLSID_WICImagingFactory
_IFACTORY = _guid("ec5ec8a9-c395-4314-9c77-54d7a935ff70")       # IID_IWICImagingFactory
_RGBA = _guid("f5c7ad2d-6a8d-43dd-a7a8-a29935261ae9")           # GUID_WICPixelFormat32bppRGBA(알파를 곱하지 않은 색)


def _method(obj, index, restype, *types):
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(_P))).contents
    return ctypes.WINFUNCTYPE(restype, _P, *types)(table[index])


def _call(obj, index, types, *args):
    """COM 메서드 하나(가상 함수 표의 index번째). 실패하면 OSError."""
    _method(obj, index, ctypes.HRESULT, *types)(obj, *args)


def decode(data):
    """(너비, 높이, RGBA 행 목록). png.read_png와 같은 모양. 풀지 못하면 OSError나 ValueError."""
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("WebP가 아님")
    ole = ctypes.WinDLL("ole32")
    started = ole.CoInitializeEx(None, 0) in (0, 1)     # 이미 다른 방식으로 켜져 있으면 그대로 쓴다
    made = []

    def new(obj, index, types, *args):
        out = _P()
        _call(obj, index, (*types, _P), *args, ctypes.byref(out))
        made.append(out)
        return out

    try:
        factory = _P()
        ctypes.OleDLL("ole32").CoCreateInstance(_FACTORY, None, 1, _IFACTORY, ctypes.byref(factory))
        made.append(factory)
        buf = ctypes.create_string_buffer(data, len(data))
        stream = new(factory, 14, ())                                                   # CreateStream
        _call(stream, 16, (_P, wintypes.DWORD), buf, len(data))                         # InitializeFromMemory
        decoder = new(factory, 4, (_P, _P, wintypes.DWORD), stream, None, 0)            # CreateDecoderFromStream
        frame = new(decoder, 13, (wintypes.UINT,), 0)                                   # GetFrame
        w, h = wintypes.UINT(), wintypes.UINT()
        _call(frame, 3, (_P, _P), ctypes.byref(w), ctypes.byref(h))                     # GetSize
        w, h = w.value, h.value
        if not (0 < w <= MAX_SIDE and 0 < h <= MAX_SIDE):
            raise ValueError(f"그림 크기 {w}x{h}")
        converter = new(factory, 10, ())                                                # CreateFormatConverter
        _call(converter, 8, (_P, _P, ctypes.c_int, _P, ctypes.c_double, ctypes.c_int), frame, _RGBA, 0, None, 0.0, 0)
        out = ctypes.create_string_buffer(w * h * 4)
        _call(converter, 7, (_P, wintypes.UINT, wintypes.UINT, _P), None, w * 4, len(out), out)     # CopyPixels
        px = out.raw
        return w, h, [px[y * w * 4:(y + 1) * w * 4] for y in range(h)]
    finally:
        for obj in reversed(made):
            _method(obj, 2, wintypes.ULONG)(obj)                                        # Release
        if started:
            ole.CoUninitialize()


def available():
    """이 PC가 WebP를 여는지. 작은 그림을 한 번 풀어 본다."""
    try:
        return decode(PROBE)[:2] == (2, 2)
    except (OSError, ValueError, AttributeError):
        return False
