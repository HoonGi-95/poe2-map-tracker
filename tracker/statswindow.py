"""통계 화면을 여는 곳: 프로그램 창(Microsoft Edge의 앱 모드) 또는 기본 브라우저(docs/web-api.md "여는 방법").

- stats, 오버레이의 [통계], 트레이의 [통계 열기], 설정 창의 [알려 주기…]가 모두 show() 하나를 지난다. watch는 도는
  동안 이 모듈을 불러오지 않는다(stats와 setup이 따로 프로세스로 돈다). 끝날 때 한 번, 통계 창을 연 적이 있을 때만 불러와
  그 창을 닫는다(close_windows). Edge도 여는 그때만 찾는다.
- 앱 모드(--app)는 주소창과 탭이 없는 보통 창이다. 게임 위에 떠 있지 않고, 게임에 아무것도 보내지 않으며 화면을 읽지 않는다.
- 사용자의 평소 Edge 프로필로 연다. 전용 프로필은 디스크를 수십 MB 쓰고 Windows의 Microsoft 계정으로 저절로 로그인·동기화된다.
- 크기는 명령 줄(--window-size)로 주지 않는다. 그 값은 Edge 프로세스 전체에 걸려 사용자가 나중에 여는 창까지 바꾸고, Edge가 이미
  켜져 있으면 듣지 않는다. 대신 화면(web/api.js)이 처음 한 번 자기 창 크기만 정하고, 그 뒤는 Edge가 기억한다.
- 이미 떠 있는 통계 창은 앞으로 가져오기만 한다. 새 편집 서버가 같은 포트로 뜨므로, 그 창의 화면이 앞으로 오면 스스로 다시
  읽는다(web/edit.js, 읽기 전용은 web/api.js).
"""
import ctypes
import os
import pathlib
import subprocess
from ctypes import wintypes

APP, BROWSER = "app", "browser"             # 설정 stats_window
TITLE = "poe2-tracker 통계"                 # web/index.html의 <title>. 화면마다의 제목도 이것으로 끝난다(web/api.js title)
READ_ONLY_TITLE = TITLE + " (읽기 전용)"    # stats가 파일로 만든 화면(webdata.write_site)
APP_QUERY = "?window=app"                   # 프로그램 창으로 열었다는 표시. 화면이 처음 크기를 정하는 데만 쓴다
EDGE_APP_PATH = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"
WINDOW_CLASS = "Chrome_WidgetWin_1"         # Edge의 최상위 창
SW_SHOWNORMAL, SW_RESTORE = 1, 9
WM_CLOSE = 0x0010
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _registered_edge():
    import winreg
    out = []
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, EDGE_APP_PATH) as key:
                out.append(str(winreg.QueryValueEx(key, "")[0]).strip('"'))
        except OSError:
            pass
    return out


def find_edge(env=None, isfile=os.path.isfile, registered=None):
    """msedge.exe의 경로. 레지스트리의 App Paths, 없으면 알려진 설치 자리. 못 찾으면 None."""
    env = os.environ if env is None else env
    found = list(_registered_edge() if registered is None else registered)
    for name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        if env.get(name):
            found.append(os.path.join(env[name], "Microsoft", "Edge", "Application", "msedge.exe"))
    return next((path for path in found if path and isfile(path)), None)


def edge_args(url):
    """Edge에 넘길 명령 줄(실행 파일 이름은 빼고). --no-first-run: Edge를 써 본 적 없는 PC에서 처음 실행 안내를 띄우지 않는다."""
    return subprocess.list2cmdline([f"--app={url}", "--no-first-run"])


def process_name(pid):
    """프로세스의 실행 파일 이름(소문자). 없거나 볼 수 없으면 ""."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                             ctypes.POINTER(wintypes.DWORD)]
    handle = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        path = ctypes.create_unicode_buffer(size.value)
        ok = k.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size))
        return os.path.basename(path.value).lower() if ok else ""
    finally:
        k.CloseHandle(handle)


def edge_windows():
    """보이는 Edge 창들 [(창 핸들, 제목)]. 다른 프로그램의 창 제목은 읽지 않는다."""
    u = ctypes.WinDLL("user32", use_last_error=True)
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    u.EnumWindows.argtypes = [callback, wintypes.LPARAM]
    u.IsWindowVisible.argtypes = [wintypes.HWND]
    u.GetClassNameW.argtypes = u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    out, names = [], {}

    def each(hwnd, _):
        text = ctypes.create_unicode_buffer(512)
        if not u.IsWindowVisible(hwnd) or not u.GetClassNameW(hwnd, text, 512) or text.value != WINDOW_CLASS:
            return True
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in names:
            names[pid.value] = process_name(pid.value)
        if names[pid.value] == "msedge.exe":
            u.GetWindowTextW(hwnd, text, 512)
            out.append((hwnd, text.value))
        return True

    u.EnumWindows(callback(each), 0)
    return out


def find_window(title, windows=None):
    """제목이 title로 끝나는 Edge 창. 보통 탭으로 연 것은 제목 뒤에 브라우저 이름이 붙어 걸리지 않는다. 없으면 None."""
    return next((hwnd for hwnd, text in (edge_windows() if windows is None else windows) if text.endswith(title)), None)


def our_windows(windows=None):
    """프로그램이 띄운 통계 창 모두(고치는 화면과 읽기 전용). 고르는 기준은 find_window와 같다."""
    return [hwnd for hwnd, text in (edge_windows() if windows is None else windows)
            if text.endswith((TITLE, READ_ONLY_TITLE))]


def post_close(hwnd):
    """창의 [X]를 누른 것과 같은 닫기를 부친다. 답을 기다리지 않는다(창이 멈춰 있어도 걸리지 않게)."""
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    return bool(u.PostMessageW(hwnd, WM_CLOSE, 0, 0))


def close_windows(windows=None, post=post_close):
    """통계 창을 닫는다. 닫기를 부친 창의 수. Edge 프로세스는 건드리지 않는다(사용자의 다른 창도 그 프로세스에 있다)."""
    return sum(bool(post(hwnd)) for hwnd in our_windows(windows))


def bring_front(hwnd):
    """창을 앞으로. 내려 둔 창은 되돌린다. Windows가 허락하지 않으면 작업 표시줄에서 깜빡이기만 한다."""
    u = ctypes.WinDLL("user32", use_last_error=True)
    for name in ("IsIconic", "SetForegroundWindow"):
        getattr(u, name).argtypes = [wintypes.HWND]
    u.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
    if u.IsIconic(hwnd):
        u.ShowWindowAsync(hwnd, SW_RESTORE)
    u.SetForegroundWindow(hwnd)


def show(target, mode=APP, reuse=False, view="", start=None, edge=find_edge, find=find_window, front=bring_front):
    """통계 화면을 연다. target: 편집 서버의 주소 또는 파일 경로(읽기 전용). mode: 설정 stats_window. view: 열 화면("#/glyphs").
    reuse: 떠 있는 통계 창이 있으면 그 창을 쓴다(편집 서버가 전과 같은 포트일 때만 참. 다르면 옛 창은 새 서버를 모른다).
    무엇으로 열었는지: "front", "app", "browser". 기본 브라우저로도 열지 못하면 OSError."""
    start = start or os.startfile
    is_file = "://" not in target
    if mode != BROWSER:
        hwnd = find(READ_ONLY_TITLE if is_file else TITLE) if reuse else None
        if hwnd:
            front(hwnd)
            print("떠 있는 통계 창을 앞으로 가져왔습니다.")
            return "front"
        exe = edge()
        if exe:
            url = pathlib.Path(target).absolute().as_uri() if is_file else target
            try:
                # 작업 폴더를 Edge의 폴더로 둔다. 프로그램 폴더로 두면 Edge가 켜져 있는 동안 업데이트가 그 폴더를 바꾸지 못한다
                start(exe, "open", edge_args(url + APP_QUERY + view), os.path.dirname(exe), SW_SHOWNORMAL)
                return "app"
            except OSError as err:
                print(f"통계 창(Microsoft Edge)을 띄우지 못해 기본 브라우저로 엽니다: {err}")
        else:
            print("Microsoft Edge를 찾지 못해 통계를 기본 브라우저로 엽니다.")
    start(target if is_file else target + view)
    return "browser"
