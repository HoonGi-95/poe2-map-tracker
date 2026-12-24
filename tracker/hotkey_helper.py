"""관리자 권한 단축키 도우미(사용자 결정 2026-12-10).

까닭: 카카오 게임이 관리자 권한으로 돌면 일반 권한 프로그램이 등록한 F3·F4가 게임 안에서 오지 않았다(Ctrl+F3만 왔다).
관리자 권한으로 켠 watch에서는 둘 다 왔다. watch 전체를 관리자로 올리지 않고, 단축키만 받는 작은 도우미를 관리자 권한으로
띄운다(UAC 한 번). watch는 일반 권한 그대로 기록·오버레이·캡처·클립보드·[통계]·[설정]·Edge를 맡는다.

도우미가 하는 일은 RegisterHotKey/UnregisterHotKey, "키 눌림"을 watch에 알리는 것, watch가 부탁하면 게임 창에 Ctrl+C를 한 번
보내는 것(copykey.py, 사용자 결정 2026-12-22)뿐이다. 보내는 것은 등록 키(watch가 copy로 등록한 키) 누름 하나에 많아야 한 번이다:
가장 최근에 받은 단축키가 등록 키이고, 받은 지 PRESS_SECONDS 안이고, 그 누름에 아직 보내지 않았을 때만 받아들인다. 다른
단축키를 받으면 앞의 누름은 무효다. 키는 Ctrl+C로 고정이며, 맨 앞 창이 게임일 때만이다. 여기서 보내는 까닭: 게임이 관리자 권한이면
일반 권한 watch의 SendInput은 막힌다(UIPI). 파일을 만들지 않고(파이썬도
-B로 .pyc를 쓰지 않는다), 화면·클립보드·네트워크·다른 프로세스(watch를 기다리는 SYNCHRONIZE만)를 건드리지 않는다.
언제 어떤 키를 등록할지(게임이 맨 앞인지, 기록 중인지, 키 바꾸는 중인지)는 지금처럼 watch의 HotkeyLoop가 정한다.
맨 앞 창 판정도 watch에 둔다: 일반 권한 watch가 게임이 맨 앞인 것을 알아본 것은 실제로 확인됐다(Ctrl+F3이 게임이
앞일 때만 등록되고 받아졌다). 그래서 front_after(이 프로세스의 창이 앞이면 그대로)도 그대로다.

연결: 이름 있는 파이프 둘(watch -> 도우미 "down", 도우미 -> watch "up"). 한쪽이 막혀 읽는 동안 다른 쪽이 써야 하는데,
동기 파이프 핸들 하나에서는 읽기와 쓰기가 서로를 기다리므로 방향마다 하나씩 둔다. 줄 단위 JSON.
- 파이프는 watch가 만든다. 허용 목록은 현재 사용자 SID만(관리자 권한의 같은 사용자도 같은 SID라 연다), 무결성 표시는
  Medium에 읽기·쓰기 금지(낮은 무결성 프로세스는 못 연다), 원격 접속 거부, 한 번에 하나. 이름에 무작위 값.
- 도우미는 인자로 파이프 이름, 일회용 토큰, watch의 프로세스 번호와 사용자 SID를 받는다. 자기 토큰의 사용자가 그 SID와
  다르면(UAC에서 다른 관리자 계정으로 허락) 연결하지 않고 끝난다. 첫 줄로 토큰을 보내고 watch가 확인한다.
- watch -> 도우미: {"t": "reg", "id", "mods", "vk", "copy"(등록 키면 true)}, {"t": "unreg", "id"}, {"t": "trial", "mods", "vk"},
  {"t": "copy", "id", "cls"}(답에 "how": copykey의 결과).
  도우미 -> watch: {"t": "hello", ...}, 같은 "t"의 답({"ok", "err"}), {"t": "key", "id"}.
- 수명: 파이프가 끊기거나 watch 프로세스가 끝나면 도우미는 키를 모두 해제하고 끝난다. 도우미가 끝나면 watch는 자기
  프로세스에서 등록하는 예전 방식으로 돌아가고 알린다.
- 기다리는 것은 모두 막혀서 기다린다(GetMessage, ReadFile, WaitForSingleObject). 주기적으로 확인하지 않는다.
"""
import ctypes
import json
import os
import queue
import secrets
import subprocess
import sys
import threading
import time
from ctypes import wintypes

COMMAND = "hotkey-helper"
WM_APP = 0x8000
WM_COMMAND_IN = WM_APP + 31     # 도우미: 읽는 스레드가 받은 명령을 메시지 스레드에 넘긴다
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
MOD_NOREPEAT = 0x4000
TRIAL_ID = 0xBFF0
EXIT_OTHER_USER, EXIT_NO_PIPE = 3, 4
ERROR_CANCELLED = 1223
SW_HIDE = 0
CONNECT_SECONDS = 30        # UAC를 허락한 뒤 도우미가 연결하기까지 기다리는 시간
PRESS_SECONDS = 2.0         # 등록 키를 받은 뒤 이 시간 안의 부탁에만 Ctrl+C를 보낸다
REPLY_SECONDS = 5           # 명령 하나의 답을 기다리는 시간(넘으면 도우미가 없는 것으로 본다)

# 소스로 돌 때 도우미를 띄우는 시작 코드: 프로그램 폴더로 옮겨(관리자 프로세스는 다른 작업 폴더에서 시작할 수 있다)
# 이 모듈만 실행한다. tracker/__main__.py를 거치면 기록·DB 모듈까지 불러와 메모리가 는다(모듈 145개 → 95개)
BOOT = ("import os,runpy,sys;r=sys.argv.pop(1);os.chdir(r);sys.path.insert(0,r);"
        "runpy.run_module('tracker.hotkey_helper',run_name='__main__',alter_sys=True)")

GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000
OPEN_EXISTING = 3
PIPE_ACCESS_INBOUND, PIPE_ACCESS_OUTBOUND = 0x1, 0x2
FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000
PIPE_TYPE_BYTE, PIPE_WAIT, PIPE_REJECT_REMOTE_CLIENTS = 0x0, 0x0, 0x8
ERROR_PIPE_CONNECTED = 535
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
SYNCHRONIZE = 0x00100000
INFINITE = 0xFFFFFFFF


def _kernel():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateNamedPipeW.restype = wintypes.HANDLE
    k.CreateNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                   wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    k.ConnectNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    k.CreateFileW.restype = wintypes.HANDLE
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                              wintypes.DWORD, wintypes.HANDLE]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.WaitForSingleObject.restype = wintypes.DWORD
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.LocalFree.argtypes = [ctypes.c_void_p]
    return k


# ---- 토큰

def _token_info(cls):
    advapi, k = ctypes.WinDLL("advapi32", use_last_error=True), _kernel()
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                           ctypes.POINTER(wintypes.DWORD)]
    token = wintypes.HANDLE()
    if not advapi.OpenProcessToken(k.GetCurrentProcess(), 0x0008, ctypes.byref(token)):     # TOKEN_QUERY
        raise OSError(ctypes.get_last_error(), "토큰을 열지 못했습니다")
    try:
        size = wintypes.DWORD()
        advapi.GetTokenInformation(token, cls, None, 0, ctypes.byref(size))
        buf = ctypes.create_string_buffer(max(size.value, 4))
        if not advapi.GetTokenInformation(token, cls, buf, len(buf), ctypes.byref(size)):
            raise OSError(ctypes.get_last_error(), "토큰 정보를 읽지 못했습니다")
        return buf
    finally:
        k.CloseHandle(token)


def is_elevated():
    """이 프로세스가 관리자 권한(상승된 토큰)으로 도는지. 알 수 없으면 False."""
    try:
        return bool(ctypes.c_uint32.from_buffer(_token_info(20)).value)     # TokenElevation
    except OSError:
        return False


def user_sid():
    """이 프로세스 토큰의 사용자 SID 문자열(S-1-5-21-...)."""
    advapi, k = ctypes.WinDLL("advapi32", use_last_error=True), _kernel()
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    buf = _token_info(1)        # TokenUser: SID_AND_ATTRIBUTES의 첫 칸이 SID 포인터
    sid = ctypes.c_void_p.from_buffer(buf).value
    text = wintypes.LPWSTR()
    if not advapi.ConvertSidToStringSidW(sid, ctypes.byref(text)):
        raise OSError(ctypes.get_last_error(), "SID를 글로 바꾸지 못했습니다")
    try:
        return text.value
    finally:
        k.LocalFree(text)


def cancel_io(native_id):
    """그 스레드가 막혀서 하고 있는 동기 입출력(ConnectNamedPipe, ReadFile)을 취소한다."""
    if not native_id:
        return
    k = _kernel()
    k.OpenThread.restype = wintypes.HANDLE
    k.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.CancelSynchronousIo.argtypes = [wintypes.HANDLE]
    h = k.OpenThread(0x0001, False, native_id)        # THREAD_TERMINATE: CancelSynchronousIo에 필요한 권한
    if h:
        k.CancelSynchronousIo(h)
        k.CloseHandle(h)


# ---- 줄 단위 JSON

class LineReader:
    """파이프 핸들에서 줄을 하나씩 읽는다(막혀서 읽음). 끊기면 None."""

    def __init__(self, handle):
        self.f = open(__import__("msvcrt").open_osfhandle(handle, os.O_RDONLY), "rb", buffering=0)
        self.buf = b""

    def read(self):
        while b"\n" not in self.buf:
            try:
                chunk = self.f.read(4096)
            except OSError:
                return None
            if not chunk:
                return None
            self.buf += chunk
        line, _, self.buf = self.buf.partition(b"\n")
        try:
            return json.loads(line.decode("utf-8"))
        except ValueError:
            return {}

    def close(self):
        try:
            self.f.close()
        except OSError:
            pass


class LineWriter:
    def __init__(self, handle):
        self.f = open(__import__("msvcrt").open_osfhandle(handle, os.O_WRONLY), "wb", buffering=0)
        self.lock = threading.Lock()

    def write(self, msg):
        data = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
        with self.lock:
            self.f.write(data)

    def close(self):
        try:
            self.f.close()
        except OSError:
            pass


# ---- watch 쪽

def pipe_sddl(sid):
    """현재 사용자만 열 수 있고, 낮은 무결성 프로세스는 읽지도 쓰지도 못하는 보안 설명자."""
    return f"D:P(A;;GA;;;{sid})S:(ML;;NWNR;;;ME)"


def _create_pipe(path, inbound, sddl):
    advapi, k = ctypes.WinDLL("advapi32", use_last_error=True), _kernel()
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]

    class SECURITY_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                    ("bInheritHandle", wintypes.BOOL)]
    sd = ctypes.c_void_p()
    if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(sd), None):
        raise OSError(ctypes.get_last_error(), "파이프 보안 설명자를 만들지 못했습니다")
    try:
        sa = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), sd, False)
        h = k.CreateNamedPipeW(path, (PIPE_ACCESS_INBOUND if inbound else PIPE_ACCESS_OUTBOUND)
                               | FILE_FLAG_FIRST_PIPE_INSTANCE,
                               PIPE_TYPE_BYTE | PIPE_WAIT | PIPE_REJECT_REMOTE_CLIENTS, 1, 4096, 4096, 0,
                               ctypes.byref(sa))
    finally:
        k.LocalFree(sd)
    if not h or h == INVALID_HANDLE_VALUE:
        raise OSError(ctypes.get_last_error(), "파이프를 만들지 못했습니다")
    return h


def open_pipe(path, write):
    k = _kernel()
    h = k.CreateFileW(path, GENERIC_WRITE if write else GENERIC_READ, 0, None, OPEN_EXISTING, 0, None)
    if not h or h == INVALID_HANDLE_VALUE:
        raise OSError(ctypes.get_last_error(), f"파이프를 열지 못했습니다: {path}")
    return h


def helper_command(base, token, pid, sid, root, frozen=None, executable=None, isfile=os.path.isfile):
    """도우미를 띄울 (실행 파일, 인자 문자열). 소스면 BOOT로 이 모듈을 실행하고, 실행 파일이면 숨김 명령
    hotkey-helper로 띄운다(창 없는 실행 파일이면 옆의 콘솔용, menu.console_executable. 소스의 python.exe와 같이 콘솔
    프로그램이고, 창은 SW_HIDE로 숨긴다). -B: .pyc를 쓰지 않는다(도우미는 파일을 만들지 않는다)."""
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    executable = executable or sys.executable
    args = [COMMAND, "--pipe", base, "--token", token, "--pid", str(pid), "--sid", sid]
    if frozen:
        from .menu import console_executable
        return console_executable(executable, isfile), subprocess.list2cmdline(args)
    return executable, subprocess.list2cmdline(["-B", "-c", BOOT, root, *args])


class SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]


def run_elevated(file, params, directory):
    """ShellExecuteExW(runas)로 띄우고 프로세스 핸들을 돌려준다. UAC 창이 뜬다(허락하거나 거절할 때까지 기다린다).
    거절하면 OSError(ERROR_CANCELLED). 시험에서는 가짜로 바꾼다."""
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    shell.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x40 | 0x100 | 0x400       # NOCLOSEPROCESS | NOASYNC | FLAG_NO_UI
    info.lpVerb, info.lpFile, info.lpParameters, info.lpDirectory = "runas", file, params, directory
    info.nShow = SW_HIDE                    # 콘솔 창을 보이지 않는다
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        raise OSError(ctypes.get_last_error(), "관리자 권한으로 띄우지 못했습니다")
    if not info.hProcess:
        raise OSError("도우미 프로세스를 알 수 없습니다")
    return info.hProcess


def _reason(err):
    if getattr(err, "winerror", None) == ERROR_CANCELLED or getattr(err, "errno", None) == ERROR_CANCELLED:
        return "관리자 권한 요청을 거절했습니다"
    return f"관리자 권한 도우미를 띄우지 못했습니다({err})"


class Link:
    """watch 쪽 연결. register/unregister/trial은 답을 기다린다(단축키 스레드에서 부른다).
    on_key(id), on_lost(까닭)는 읽는 스레드에서 부른다(받는 쪽이 단축키 스레드로 넘긴다)."""

    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer
        self.replies = queue.SimpleQueue()
        self.on_key = lambda n: None
        self.on_lost = lambda why: None
        self.lost = None
        self.thread = None
        self.gone = threading.Event()   # 도우미 프로세스가 끝났는지(파이프가 닫힌 것과 다르다)

    @classmethod
    def start(cls, root, log=print, launch=None, timeout=CONNECT_SECONDS, sid=None, require_elevated=True):
        """도우미를 띄우고 연결한다. (Link 또는 None, 못 했으면 까닭 글)."""
        k = _kernel()
        sid = sid or user_sid()
        base = f"poe2-tracker-hotkeys-{os.getpid()}-{secrets.token_hex(8)}"
        token = secrets.token_hex(16)
        paths = {d: rf"\\.\pipe\{base}-{d}" for d in ("up", "down")}
        try:
            up = _create_pipe(paths["up"], True, pipe_sddl(sid))
        except OSError as err:
            return None, f"단축키 도우미와 이을 파이프를 만들지 못했습니다({err})"
        try:
            down = _create_pipe(paths["down"], False, pipe_sddl(sid))
        except OSError as err:
            k.CloseHandle(up)
            return None, f"단축키 도우미와 이을 파이프를 만들지 못했습니다({err})"
        file, params = helper_command(base, token, os.getpid(), sid, root)
        log("[단축키] 관리자 권한 단축키 도우미를 띄웁니다(Windows가 한 번 묻습니다).")
        try:
            process = (launch or run_elevated)(file, params, root)      # 부를 때 찾는다(시험에서 막아 둔 가짜를 쓰게)
        except Exception as err:        # 어떤 실패든 watch는 계속한다(대체 방식)
            k.CloseHandle(up)
            k.CloseHandle(down)
            return None, _reason(err)
        done, gone = threading.Event(), threading.Event()
        state = {}

        def connect():
            state["tid"] = threading.get_native_id()
            try:
                for h in (up, down):
                    if not k.ConnectNamedPipe(h, None) and ctypes.get_last_error() != ERROR_PIPE_CONNECTED:
                        raise OSError(ctypes.get_last_error(), "도우미가 파이프에 연결하지 못했습니다")
                state["reader"], state["writer"] = LineReader(up), LineWriter(down)
                state["hello"] = state["reader"].read()
            except OSError as err:
                state["error"] = err
            state["connected"] = True
            done.set()

        def exited():
            # 도우미가 끝날 때까지 막혀서 기다리고, 끝 코드를 남긴 뒤 핸들을 닫는다(이 스레드만 이 핸들을 닫는다)
            k.WaitForSingleObject(process, INFINITE)
            code = wintypes.DWORD()
            k.GetExitCodeProcess(process, ctypes.byref(code))
            state["exit"] = code.value
            k.CloseHandle(process)
            gone.set()
            done.set()
        connector = threading.Thread(target=connect, name="helper-connect", daemon=True)
        connector.start()
        threading.Thread(target=exited, name="helper-exit", daemon=True).start()
        done.wait(timeout)
        hello = state.get("hello")
        if not hello:
            # 연결이나 첫 줄을 막혀서 기다리는 스레드를 풀어 준다(그 스레드의 ConnectNamedPipe·ReadFile을 취소).
            # 막힌 채로 핸들을 닫으면 닫기도 같이 막힌다
            for _ in range(50):
                if "connected" in state:
                    break
                cancel_io(state.get("tid"))
                connector.join(0.1)
            if "reader" in state:
                state["reader"].close()
                state["writer"].close()
            else:
                k.CloseHandle(up)
                k.CloseHandle(down)
            code = state.get("exit")
            if code == EXIT_OTHER_USER:
                return None, "관리자 권한 도우미가 다른 Windows 계정으로 떴습니다(UAC에서 다른 관리자 계정으로 허락)"
            if code is not None:
                return None, f"관리자 권한 도우미가 연결 전에 끝났습니다(끝 코드 {code})"
            return None, "관리자 권한 도우미가 연결하지 않았습니다"
        link = cls(state["reader"], state["writer"])
        link.gone = gone
        if hello.get("t") != "hello" or hello.get("token") != token or hello.get("sid") != sid:
            link.close()
            if hello.get("sid") not in (None, sid):
                return None, "관리자 권한 도우미가 다른 Windows 계정으로 떴습니다(UAC에서 다른 관리자 계정으로 허락)"
            return None, "관리자 권한 도우미를 확인하지 못했습니다(토큰이 다름)"
        if require_elevated and not hello.get("elevated"):
            link.close()
            return None, "도우미가 관리자 권한으로 뜨지 않았습니다"
        link.helper_pid = hello.get("pid")
        link.helper_thread = hello.get("thread")
        link.thread = threading.Thread(target=link._read, name="helper-read", daemon=True)
        link.thread.start()
        return link, None

    def _read(self):
        while True:
            msg = self.reader.read()
            if msg is None:
                break
            if msg.get("t") == "key":
                try:
                    self.on_key(int(msg.get("id", 0)))
                except Exception:
                    pass
            else:
                self.replies.put(msg)
        self.reader.close()
        self._lose("관리자 권한 단축키 도우미가 끝났습니다")

    def _lose(self, why):
        if self.lost:
            return
        self.lost = why
        self.replies.put(None)
        try:
            self.on_lost(why)
        except Exception:
            pass

    def request(self, msg):
        """답을 기다린다. 도우미가 없거나 답이 늦으면 None."""
        if self.lost:
            return None
        try:
            self.writer.write(msg)
        except OSError:
            self._lose("관리자 권한 단축키 도우미에 쓰지 못했습니다")
            return None
        try:
            reply = self.replies.get(timeout=REPLY_SECONDS)
        except queue.Empty:
            self._lose("관리자 권한 단축키 도우미가 답하지 않습니다")
            self.close()
            return None
        return reply

    def register(self, n, mods, vk, copy=False):
        """(등록됐는지, 오류 코드). 도우미가 없으면 None. copy: 이 키를 누르면 Ctrl+C를 부탁할 수 있다(등록 키만)."""
        reply = self.request({"t": "reg", "id": n, "mods": mods, "vk": vk, "copy": copy})
        return None if reply is None else (bool(reply.get("ok")), int(reply.get("err") or 0))

    def unregister(self, n):
        self.request({"t": "unreg", "id": n})

    def trial(self, mods, vk):
        reply = self.request({"t": "trial", "mods": mods, "vk": vk})
        return None if reply is None else bool(reply.get("ok"))

    def copy(self, n, game_class):
        """방금 받은 단축키 n에 대해 게임 창(class)에 Ctrl+C를 한 번 보내 달라고 한다. copykey의 결과. 도우미가 없으면 None."""
        reply = self.request({"t": "copy", "id": n, "cls": game_class})
        return None if reply is None else str(reply.get("how"))

    def close(self):
        """도우미에 끝을 알린다(파이프를 닫으면 도우미가 키를 해제하고 끝난다)."""
        if self.lost is None:
            self.lost = "닫음"
        self.writer.close()
        if self.thread is None:
            self.reader.close()
        # 읽는 쪽은 _read가 끝날 때 닫는다(도우미가 끝나며 파이프를 닫으면 읽기가 끝난다). 막혀서 읽는 중에 닫으면
        # 닫기도 같이 막힌다


# ---- 도우미 쪽

def _user32():
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    u.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
                               wintypes.UINT]
    u.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    u.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    return u


def helper_main(argv, user32=None, elevated=None, send=None):
    """도우미 프로세스. 끝 코드: 0 정상, 3 다른 계정, 4 파이프를 열지 못함."""
    import argparse
    ap = argparse.ArgumentParser(prog=COMMAND)
    ap.add_argument("--pipe", required=True)
    ap.add_argument("--token", required=True)
    ap.add_argument("--pid", type=int, required=True)
    ap.add_argument("--sid", required=True)
    args = ap.parse_args(argv)
    sys.dont_write_bytecode = True
    if user_sid() != args.sid:
        return EXIT_OTHER_USER      # UAC에서 다른 관리자 계정으로 허락했다: 그 계정으로 키를 받지 않는다
    k = _kernel()
    try:
        up = open_pipe(rf"\\.\pipe\{args.pipe}-up", True)
        down = open_pipe(rf"\\.\pipe\{args.pipe}-down", False)
    except OSError:
        return EXIT_NO_PIPE
    u = user32 or _user32()
    writer, reader = LineWriter(up), LineReader(down)
    tid = ctypes.windll.kernel32.GetCurrentThreadId()
    msg = wintypes.MSG()
    u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)       # 메시지 큐를 먼저 만든다
    commands = queue.SimpleQueue()

    reading = {}

    def read():
        reading["tid"] = threading.get_native_id()
        while True:
            m = reader.read()
            if m is None:
                break
            commands.put(m)
            u.PostThreadMessageW(tid, WM_COMMAND_IN, 0, 0)
        u.PostThreadMessageW(tid, WM_QUIT, 0, 0)

    def wait_watch():
        # watch가 비정상으로 끝나도 끝나려고. 열지 못하면 파이프가 끊기는 것만 기다린다
        h = k.OpenProcess(SYNCHRONIZE, False, args.pid)
        if h:
            k.WaitForSingleObject(h, INFINITE)
            k.CloseHandle(h)
            u.PostThreadMessageW(tid, WM_QUIT, 0, 0)

    held, press = set(), CopyPress()
    try:
        writer.write({"t": "hello", "token": args.token, "sid": args.sid, "pid": os.getpid(), "thread": tid,
                      "elevated": is_elevated() if elevated is None else elevated})
        threading.Thread(target=read, name="read", daemon=True).start()
        threading.Thread(target=wait_watch, name="watch", daemon=True).start()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:        # 막혀서 기다린다
            if msg.message == WM_HOTKEY and msg.wParam in held:
                press.received(int(msg.wParam))
                writer.write({"t": "key", "id": int(msg.wParam)})
            elif msg.message == WM_COMMAND_IN:
                while True:
                    try:
                        m = commands.get_nowait()
                    except queue.Empty:
                        break
                    writer.write(_do(u, m, held, press, send))
    except OSError:
        pass            # watch 쪽이 닫았다
    finally:
        for n in list(held):
            u.UnregisterHotKey(None, n)
        writer.close()
        cancel_io(reading.get("tid"))       # 아직 막혀서 읽고 있으면 풀고 닫는다
        reader.close()
    return 0


class CopyPress:
    """Ctrl+C를 보내도 되는 누름 하나. keys: 등록 키로 등록된 번호. 가장 최근 누름만 유효하고 한 번 쓰면 없어진다."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.keys, self._last = clock, set(), None

    def received(self, n):
        self._last = (n, self.clock()) if n in self.keys else None      # 다른 단축키면 앞의 누름도 무효

    def forget(self, n):
        self.keys.discard(n)
        if self._last and self._last[0] == n:
            self._last = None

    def take(self, n):
        last, self._last = self._last, None
        return last is not None and last[0] == n and self.clock() - last[1] <= PRESS_SECONDS


def _do(u, m, held, press, send=None):
    t = m.get("t")
    if t == "reg":
        n = int(m["id"])
        if n in held:
            return {"t": t, "ok": True, "err": 0}
        ok = bool(u.RegisterHotKey(None, n, int(m["mods"]) | MOD_NOREPEAT, int(m["vk"])))
        err = 0 if ok else ctypes.get_last_error()
        if ok:
            held.add(n)
            if m.get("copy") is True:
                press.keys.add(n)
        return {"t": t, "ok": ok, "err": err}
    if t == "unreg":
        n = int(m["id"])
        if n in held:
            u.UnregisterHotKey(None, n)
            held.discard(n)
            press.forget(n)
        return {"t": t, "ok": True}
    if t == "trial":
        ok = bool(u.RegisterHotKey(None, TRIAL_ID, int(m["mods"]) | MOD_NOREPEAT, int(m["vk"])))
        if ok:
            u.UnregisterHotKey(None, TRIAL_ID)
        return {"t": t, "ok": ok}
    if t == "copy":
        if not press.take(int(m["id"])):    # 방금 받은 등록 키가 아니거나 그 누름에 이미 부탁받았다
            return {"t": t, "how": "refused"}
        if send is None:
            from .copykey import send_copy as send
        return {"t": t, "how": send(str(m.get("cls") or ""))}
    return {"t": t or "?", "ok": False, "err": 0}


if __name__ == "__main__":         # BOOT가 실행한다: 인자는 hotkey-helper --pipe ...
    sys.exit(helper_main(sys.argv[2:]))
