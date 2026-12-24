"""새 버전 확인, 받기, 검증, 폴더 바꾸기(docs/distribution.md "프로그램 안에서 업데이트"). watch는 이 모듈을 불러오지 않는다.

모두 따로 띄운 프로세스에서 한다(숨은 명령). https 모듈이 게임과 같이 켜 두는 watch의 메모리에 남지 않게 하려는 것이다.
- check-update: watch를 켤 때 한 번. 릴리스 정보 하나를 묻고 끝난다. 받지 않는다.
- fetch-update: 사용자가 업데이트를 누를 때만. zip을 데이터 폴더에 받아 크기와 SHA-256을 보고, 프로그램 폴더 옆에 푼다.
- apply-update: 새 폴더의 poe2-tracker-cli.exe가 한다. watch가 끝나기를 기다려 폴더 이름을 바꾸고 다시 켠다.

프로그램 폴더 이름 바꾸기로 하는 까닭: Windows는 실행 중인 exe를 덮어쓰지 못하지만, 작업 폴더가 그 밖이면 실행 중인 exe가 든
폴더의 이름은 바꿀 수 있다(실측). 그래서 새 폴더의 exe가 자기 폴더를 제자리로 옮긴다. 임시 폴더에 실행 파일을 따로 만들지 않는다.
이름을 바꾼 뒤에는 PyInstaller가 모듈을 옛 경로에서 찾으므로 apply가 쓰는 모듈은 모두 이 파일 위에서 불러 둔다.
"""
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile

from .selfupdate import EXES, HARMLESS, OWN, read_old, same, write_old

NAME = "poe2-tracker"
FOUND = "[새 버전] "         # check-update가 찾은 것을 알리는 줄의 머리(JSON)
PROGRESS = "[진행] "
STAGED = "[받음] "           # fetch-update가 새 폴더를 알리는 줄의 머리(JSON)
READY = "[준비] "            # apply-update가 떴다고 알리는 줄의 머리(버전)
CHECK_SECONDS = 5
DOWNLOAD_SECONDS = 30        # 받는 동안 답이 없는 시간의 한계
CHUNK = 256 * 1024
MAX_INFO = 2 * 1024 * 1024
MAX_ZIP = 200 * 1024 * 1024
MAX_FILES, MAX_UNPACKED = 20000, 600 * 1024 * 1024
RESULT = "result.json"       # apply가 남기고 다음 watch가 한 번 읽는다
FOLDER_BUSY = 32             # ERROR_SHARING_VIOLATION


class UpdateError(Exception):
    """사용자에게 그대로 보일 까닭."""


# ---- 버전과 릴리스 정보

def parse_version(text):
    """'v0.1.1' -> (0, 1, 1). 숫자 마디가 아니면 None."""
    m = re.fullmatch(r"v?(\d{1,9}(?:\.\d{1,9}){0,5})", text.strip(), re.ASCII) if isinstance(text, str) else None
    if not m:
        return None
    parts = [int(p) for p in m.group(1).split(".")]
    while len(parts) > 1 and parts[-1] == 0:        # 0.1과 0.1.0은 같다
        parts.pop()
    return tuple(parts)


def newer(tag, current):
    new, now = parse_version(tag), parse_version(current)
    return bool(new and now and new > now)


def find_update(release, current, download_url):
    """릴리스 정보에서 새 버전 {"version", "asset"}. 없으면 None. asset이 None이면 받을 수 없는 릴리스라 페이지만 연다."""
    if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
        return None
    tag = release.get("tag_name")
    if not newer(tag, current):
        return None
    version = tag.strip().removeprefix("v")
    return {"version": version, "asset": find_asset(release.get("assets"), tag.strip(), version, download_url)}


def find_asset(assets, tag, version, download_url):
    """{"url", "size", "sha256"} 또는 None. 주소는 설정의 저장소의 그 태그, 그 파일이어야만 받아들인다."""
    name = f"{NAME}-{version}.zip"
    for a in assets if isinstance(assets, list) else ():
        if not isinstance(a, dict) or a.get("name") != name:
            continue
        digest = re.fullmatch(r"sha256:([0-9a-f]{64})", str(a.get("digest")).lower())
        size = a.get("size")
        if (digest and type(size) is int and 0 < size <= MAX_ZIP
                and a.get("browser_download_url") == f"{download_url}{tag}/{name}"):
            return {"url": a["browser_download_url"], "size": size, "sha256": digest.group(1)}
    return None


def source(cfg):
    """(확인 주소, 받는 주소의 머리)."""
    u = cfg["update"]
    return tuple(u[key].format(repository=u["repository"]) for key in ("api_url", "download_url"))


# ---- 요청

def _opener(first):
    """처음 주소와 같은 곳, 또는 GitHub가 릴리스 파일을 두는 https 호스트(*.githubusercontent.com)로만 넘어간다."""
    import urllib.parse
    import urllib.request

    class Follow(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            to = urllib.parse.urlsplit(newurl)
            if to[:2] != urllib.parse.urlsplit(first)[:2] and not (
                    to.scheme == "https" and (to.hostname or "").endswith(".githubusercontent.com")):
                raise UpdateError("받는 주소가 GitHub가 아닌 곳으로 넘어가 멈췄습니다.")
            return super().redirect_request(req, fp, code, msg, headers, newurl)
    return urllib.request.build_opener(Follow())


def _open(url, user_agent, timeout, accept):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept": accept})
    return _opener(url).open(req, timeout=timeout)


def check(cfg, current):
    """요청 하나. 새 버전이 없으면 None. 실패하면 예외(다시 시도하지 않는다)."""
    api, download = source(cfg)
    with _open(api, cfg["user_agent"], CHECK_SECONDS, "application/vnd.github+json") as res:
        data = res.read(MAX_INFO + 1)
    if len(data) > MAX_INFO:
        raise ValueError("릴리스 정보가 너무 큽니다")
    return find_update(json.loads(data), current, download)


def download(asset, path, user_agent, progress=lambda done, total: None):
    """조각내어 받아 path에 쓰며 크기와 SHA-256을 본다. 다르면 지우고 UpdateError."""
    total, done, sha = asset["size"], 0, hashlib.sha256()
    try:
        with _open(asset["url"], user_agent, DOWNLOAD_SECONDS, "application/octet-stream") as res, open(path, "wb") as f:
            while chunk := res.read(CHUNK):
                done += len(chunk)
                if done > total:
                    break
                sha.update(chunk)
                f.write(chunk)
                progress(done, total)
        if done != total:
            raise UpdateError("받은 파일의 크기가 릴리스에 적힌 것과 달라 지웠습니다.")
        if sha.hexdigest() != asset["sha256"]:
            raise UpdateError("받은 파일이 릴리스에 올린 것과 달라(SHA-256) 지웠습니다.")
    except BaseException:
        _remove(path)
        raise


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


# ---- 풀기

def _members(z):
    """[(ZipInfo, 새 폴더 안의 경로 조각들)]. 폴더를 벗어나거나 Windows에서 다른 이름이 되는 항목이 하나라도 있으면 거부한다."""
    infos = z.infolist()
    if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_UNPACKED:
        raise UpdateError("받은 zip이 너무 커서 풀지 않았습니다.")
    out = []
    for info in infos:
        parts = info.filename.removesuffix("/").split("/")
        if parts[0] != NAME or any(p.rstrip(" .") != p or not p or re.search(r'[\x00-\x1f<>:"|?*\\]', p) for p in parts):
            raise UpdateError("받은 zip에 프로그램 폴더를 벗어나는 항목이 있어 풀지 않았습니다.")
        if len(parts) > 1:
            out.append((info, parts[1:]))
    return out


def unpack(zip_path, target):
    """이미 만들어 둔 빈 폴더 target에 zip 안의 poe2-tracker/ 내용을 푼다."""
    try:
        with zipfile.ZipFile(zip_path) as z:
            members = _members(z)
            names = {"/".join(parts).lower() for _, parts in members}
            if not {*EXES, "_internal/config.json"} <= names or {n.partition("/")[0] for n in names} - OWN:
                raise UpdateError("받은 zip의 내용이 이 프로그램의 것과 달라 풀지 않았습니다.")
            for info, parts in members:
                path = os.path.join(target, *parts)
                if info.is_dir():
                    os.makedirs(path, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with z.open(info) as src, open(path, "xb") as dst:
                    shutil.copyfileobj(src, dst, CHUNK)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError) as err:
        raise UpdateError(f"받은 zip을 풀지 못했습니다({err}).")


# ---- 프로그램 폴더

def _can_rename(folder):
    """폴더의 이름을 바꿀 권한이 있는지. 지금 쓰는 중이라 못 여는 것은 권한 문제가 아니다."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = ctypes.c_void_p
    k.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32,
                              ctypes.c_uint32, ctypes.c_void_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.CreateFileW(folder, 0x00010000, 7, None, 3, 0x02000000, None)     # DELETE, 폴더 열기
    if h in (None, ctypes.c_void_p(-1).value):
        return ctypes.get_last_error() == FOLDER_BUSY
    k.CloseHandle(h)
    return True


def install_problem(install):
    """이 프로그램 폴더를 통째로 바꾸면 안 되는 까닭 또는 None."""
    if os.path.dirname(install) == install:
        return "프로그램이 드라이브 바로 아래에 있어 스스로 바꿀 수 없습니다."
    names = {n.lower() for n in os.listdir(install)}
    if not OWN <= names:
        return "프로그램 폴더의 모양이 달라 스스로 바꿀 수 없습니다."
    if names - OWN - HARMLESS:
        return "프로그램 폴더에 다른 파일이 함께 있어 스스로 바꾸지 않습니다."
    if not _can_rename(install):
        return "프로그램 폴더를 바꿀 권한이 없습니다."
    return None


def new_folder(prefix):
    for n in range(1, 100):
        path = prefix if n == 1 else f"{prefix}-{n}"
        if not os.path.exists(path):
            return path
    raise UpdateError("프로그램 폴더 옆에 새 폴더를 만들 이름이 없습니다.")


def fetch(cfg, info, install, work, progress=lambda done, total: None):
    """받아서 확인하고 프로그램 폴더 옆에 푼다. 푼 폴더의 경로. 실패하면 만든 것을 지우고 UpdateError나 OSError."""
    asset, version = info["asset"], info["version"]
    if parse_version(version) is None or not asset["url"].startswith(source(cfg)[1]):
        raise UpdateError("받는 주소가 설정한 저장소의 릴리스가 아니라 받지 않았습니다.")
    problem = install_problem(install)
    if problem:
        raise UpdateError(problem)
    staged = new_folder(os.path.join(os.path.dirname(install), f"{NAME}-new-{version}"))
    os.makedirs(work, exist_ok=True)
    zip_path = os.path.join(work, f"{NAME}-{version}.zip")
    note = os.path.join(work, f"staged-{os.getpid()}.txt")      # 쓰지 못하고 남으면 다음 watch가 이 이름만 보고 지운다
    try:
        os.mkdir(staged)        # 받기 전에 쓸 수 있는지 안다
    except OSError:
        raise UpdateError("프로그램 폴더가 있는 곳에 쓸 수 없습니다.")
    try:
        with open(note, "w", encoding="utf-8") as f:
            f.write(staged)
        download(asset, zip_path, cfg["user_agent"], progress)
        unpack(zip_path, staged)
    except BaseException:
        shutil.rmtree(staged, ignore_errors=True)
        _remove(note)
        raise
    finally:
        _remove(zip_path)
    return staged


# ---- 폴더 바꾸기(새 폴더의 poe2-tracker-cli.exe가 한다)

def move(src, dst, seconds, rename=os.rename, sleep=time.sleep):
    """이름을 바꾼다. 막 끝난 프로그램이나 백신이 아직 잡고 있을 수 있어 seconds 동안만 다시 해 본다."""
    end = time.monotonic() + seconds
    while True:
        try:
            return rename(src, dst)
        except OSError:
            if time.monotonic() >= end:
                raise
            sleep(0.25)


def swap(target, new, old, seconds=20, rename=os.rename):
    """target을 old로, new를 target으로. 두 번째가 실패하면 되돌리고 OSError."""
    move(target, old, seconds, rename)
    try:
        move(new, target, seconds / 2, rename)
    except OSError:
        move(old, target, seconds, rename)
        raise


def child_env():
    """다른 폴더의 실행 파일을 띄울 때의 환경. PyInstaller가 자식에게 물려주는 자기 폴더의 값을 뺀다."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("_PYI_")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def wait_exit(pid, seconds):
    """그 프로세스가 끝날 때까지 막혀서 기다린다. 끝났으면 True. 권한이 없어 열지 못한 것은 끝난 것으로 보지 않는다."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.OpenProcess(0x00100000, False, pid)       # SYNCHRONIZE
    if not h:
        return ctypes.get_last_error() == 87        # ERROR_INVALID_PARAMETER: 그런 프로세스가 없다
    try:
        return k.WaitForSingleObject(h, int(seconds * 1000)) == 0
    finally:
        k.CloseHandle(h)


def start(folder, exe, args, settle=6):
    """그 폴더의 프로그램을 켠다. 곧바로 오류로 끝나면 OSError."""
    console = subprocess.CREATE_NEW_CONSOLE if exe.lower().endswith("-cli.exe") else 0
    process = subprocess.Popen([os.path.join(folder, exe), *args], cwd=folder, env=child_env(), creationflags=console)
    try:
        ctypes.windll.user32.AllowSetForegroundWindow(process.pid)      # 관리자 권한을 묻는 창이 앞에 뜨게
        code = process.wait(settle)
    except subprocess.TimeoutExpired:
        return
    if code:
        raise OSError(f"새 버전이 켜지자마자 끝났습니다(끝 코드 {code})")


FOLDER_FAILED = ("프로그램 폴더를 바꾸지 못해 예전 버전을 다시 켰습니다. 그 폴더의 파일을 다른 프로그램이 쓰고 있었을 수 있습니다.")
HELPER_FAILED = "관리자 권한 단축키 도우미가 끝나지 않아 바꾸지 않고 예전 버전을 다시 켰습니다."


def apply(job, seconds=20, rename=os.rename, launch=start, log=print, released=True):
    """watch가 끝난 뒤의 일. job: target, new, old, exe, args, version, origin, work, listing. 남긴 결과를 돌려준다.
    released: 관리자 권한 도우미가 끝난 것을 watch가 봤는지. 아니면 폴더를 건드리지 않고 예전 것을 켠다."""
    target, new, old = job["target"], job["new"], job["old"]
    result = {"state": "done", "version": job["version"], "old": old, "origin": job["origin"], "pid": os.getpid()}

    def leave():
        with open(os.path.join(job["work"], RESULT), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False)

    def remember(folders):      # 새 버전이 목록을 보기 전(켜기 전)에 적는다. 적지 못하면 그 폴더를 지우지 않을 뿐이다
        try:
            write_old(job["listing"], folders)
        except OSError as err:
            log(f"예전 폴더를 적지 못했습니다: {err!r}")
    try:
        if not released:
            raise OSError("도우미가 끝나지 않음")
        swap(target, new, old, seconds, rename)
        leave()
        listed = [p for p in read_old(job["listing"]) if not same(p, target)]   # 예전 폴더에서 켜 쓰던 것이면 이제 쓰는 폴더다
        remember(listed + [old])
        try:
            launch(target, job["exe"], job["args"])
        except OSError:
            remember(listed)
            move(target, new, seconds, rename)
            move(old, target, seconds, rename)
            raise
        log(f"바꿨습니다: {target} (예전 것: {old})")
    except OSError as err:
        log(f"바꾸지 못했습니다: {err!r}")
        result.update(state="failed", text=FOLDER_FAILED if released else HELPER_FAILED)
        leave()
        # 되돌리기까지 막혔으면 이름만 바뀐 예전 폴더에서 켠다
        launch(target if os.path.isdir(target) else old, job["exe"], job["args"])
    return result


def apply_main(argv):
    """숨은 명령 apply-update. 인자는 JSON 하나(selfupdate.Updater가 만든다). 표준 출력의 한 줄로 떴다고 알린 뒤 기다린다."""
    from . import __version__
    from .filelog import FileLog
    job = json.loads(argv[0])
    log = FileLog(job["log"], warn=lambda text: None).write
    os.chdir(os.path.dirname(job["target"]))        # 두 폴더의 이름을 바꿀 수 있게 그 밖에 선다
    sys.stdout.reconfigure(encoding="utf-8")
    print(READY + __version__, flush=True)
    if not wait_exit(job["pid"], 60):
        log("프로그램이 끝나지 않아 바꾸지 않았습니다.")
        return 1
    word = sys.stdin.readline().strip()     # Updater.release가 끝나기 직전에 적은 말
    if word not in ("go", "helper"):
        log("업데이트하지 않고 끝난 프로그램이라 바꾸지 않았습니다.")     # 그 사이 사용자가 [끝내기]를 누름 등
        return 1
    return 0 if apply(job, log=log, released=word == "go")["state"] == "done" else 1


# ---- 숨은 명령(받기까지)

def check_main(cfg, log):
    from . import __version__
    try:
        info = check(cfg, __version__)
    except Exception as err:        # 인터넷이 없음, 요청 한도 등. 다음에 켤 때 다시 본다
        log(f"새 버전을 확인하지 못했습니다: {err!r}")
        return 1
    if info:
        print(FOUND + json.dumps(info), flush=True)
    return 0


def fetch_main(cfg, info, install, work, log):
    shown = [-1]

    def progress(done, total):
        step = done * 10 // total
        if step != shown[0]:
            shown[0] = step
            print(f"{PROGRESS}{done / 1e6:.1f} / {total / 1e6:.1f} MB", flush=True)
    try:
        staged = fetch(cfg, info, install, work, progress)
    except UpdateError as err:
        log(f"업데이트를 멈췄습니다: {err}")
        print(err)
        return 1
    except Exception as err:
        log(f"업데이트를 받지 못했습니다: {err!r}")
        print("새 버전을 받지 못했습니다. 인터넷 연결이나 디스크 공간을 확인하세요.")
        return 1
    print(STAGED + json.dumps({"path": staged}), flush=True)
    return 0
