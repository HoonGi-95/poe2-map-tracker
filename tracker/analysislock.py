"""캡처 분석을 한 데이터 폴더에서 한 번에 하나만 돌게 한다(주 세션 결정 2026-12-24).

분석하는 프로세스는 셋이다: stats, analyze-capture(watch가 캡처 직후 띄움), analyze-waiting(편집 서버가 숫자를 익힌 직후 띄움).
서로를 모르므로 이름 있는 뮤텍스(Local\\poe2-tracker-analysis-<데이터 폴더의 해시>)를 잡은 하나만 분석한다. 기다리던 쪽은 잡은 뒤에
할 일을 다시 읽으므로 앞에서 끝난 캡처를 또 하지 않는다. marks/more-<칸>px.json도 잡은 채로만 고쳐 쓴다.

- 잡은 프로세스가 죽으면 Windows가 놓아 준다(WAIT_ABANDONED). 파일이 남지 않으므로 남은 것 때문에 막히는 일이 없다.
- 기다리기는 Windows가 깨워 주는 것이라 CPU를 쓰지 않는다. CHECK_MS마다 한 번 깨는 것은 그만둘지(맵에 들어감)와 Ctrl+C를 보려는 것이다.
- watch와 편집 서버는 이것을 잡지도 기다리지도 않는다.
"""
import ctypes
from contextlib import contextmanager
from ctypes import wintypes

from . import instance, paths

CHECK_MS = 1000
WAIT_OBJECT_0, WAIT_ABANDONED, WAIT_TIMEOUT = 0x0, 0x80, 0x102


def name(data_dir):
    return instance.names(data_dir)[0].replace("-watch-", "-analysis-")


@contextmanager
def held(stop=None, on_wait=None):
    """분석할 차례를 잡는다. with 안에서 True면 잡았다. 기다리는 동안 stop()이 참이 되면 False(잡지 않았다. 분석하지 않는다).
    on_wait: 기다려야 하면 한 번 부른다. 뮤텍스를 쓰지 못하는 드문 경우에는 막지 않고 True."""
    k = instance._kernel()
    k.ReleaseMutex.argtypes = [wintypes.HANDLE]
    mutex = k.CreateMutexW(None, False, name(paths.data_dir()))
    if not mutex:
        yield True
        return
    try:
        got = k.WaitForSingleObject(mutex, 0)
        if got == WAIT_TIMEOUT and on_wait:
            on_wait()
        while got == WAIT_TIMEOUT:
            if stop and stop():
                break
            got = k.WaitForSingleObject(mutex, CHECK_MS)
        try:
            yield got != WAIT_TIMEOUT
        finally:
            if got in (WAIT_OBJECT_0, WAIT_ABANDONED):
                k.ReleaseMutex(mutex)
    finally:
        k.CloseHandle(mutex)
