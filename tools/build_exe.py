"""실행 파일 묶음 만들기: dist/poe2-tracker/(폴더 형태)와 dist/poe2-tracker-<버전>.zip.

    python tools/build_exe.py          (PyInstaller가 설치된 파이썬으로. requirements-build.txt)

하는 일(docs/distribution.md "실행 파일 만들기"):
1. 넣을 파일을 build/stage에 고른다: config.json, web/(모의 데이터 mock-*.js는 빼고 index.html의 모의 데이터 줄도 뺀다).
   assets/는 넣지 않는다(글자 기준 모양 marks-53px.json은 게임 화면에서 뽑은 것, docs/decisions.md 2026-12-09).
2. 실행 파일 아이콘 build/poe2-tracker.ico를 트레이 아이콘과 같은 그림(tracker/tray.py의 draw)으로 만든다.
3. PyInstaller로 tools/poe2-tracker.spec을 만든다(창 없는 poe2-tracker.exe와 콘솔용 poe2-tracker-cli.exe, 한 폴더).
4. 만든 폴더에 넣지 말아야 할 것(게임 데이터, 기록·설정, 시험·문서)이 없는지 보고, 파일 수·크기·큰 파일을 알린다.
5. zip으로 묶는다.
표준 라이브러리만 쓴다(PyInstaller는 이 스크립트가 따로 프로세스로 부른다).
"""
import os
import re
import shutil
import struct
import subprocess
import sys
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(REPO, "build")
STAGE = os.path.join(BUILD, "stage")
DIST = os.path.join(REPO, "dist")
NAME = "poe2-tracker"
SPEC = os.path.join(REPO, "tools", f"{NAME}.spec")
ICON = os.path.join(BUILD, f"{NAME}.ico")
ICON_SIZES = (16, 24, 32, 48, 256)
EXES = (f"{NAME}.exe", f"{NAME}-cli.exe")

MOCK_SLOT = '<script src="mock-data.js"></script>'     # tracker/webdata.py의 MOCK_SLOT, PACKED_SLOT과 같다
PACKED_SLOT = "<!-- tracker-data -->"

# 만든 폴더에 있으면 안 되는 것. 경로의 한 부분(폴더 이름)이 이것이면 안 된다
FORBIDDEN_DIRS = {"tests", "docs", ".git", ".claude", "data", "gamedata", "captures", "assets", "stats", "logs",
                  "__pycache__"}
# 파일 이름(소문자)이 이 모양이면 안 된다: 모의 데이터, 글자 기준 모양, 기록·설정, 받아 둔 이름표·시세
FORBIDDEN_FILES = [r"^mock-", r"^marks-", r"\.sqlite", r"^settings\.json$", r"\.ndjson$",
                   r"^update-block\.json$", r"\.spec$"]


def version():
    with open(os.path.join(REPO, "tracker", "__init__.py"), encoding="utf-8") as f:
        return re.search(r'__version__\s*=\s*"([^"]+)"', f.read()).group(1)


def stage():
    """넣을 파일만 build/stage에 모은다. 웹 화면 파일 목록."""
    shutil.rmtree(STAGE, ignore_errors=True)
    os.makedirs(os.path.join(STAGE, "web"))
    shutil.copyfile(os.path.join(REPO, "config.json"), os.path.join(STAGE, "config.json"))
    web = os.path.join(REPO, "web")
    names = []
    for name in sorted(os.listdir(web)):
        path = os.path.join(web, name)
        if not os.path.isfile(path) or name.startswith("mock-"):
            continue
        if name == "index.html":
            with open(path, encoding="utf-8", newline="") as f:
                page = f.read()
            if page.count(MOCK_SLOT) != 1:
                raise SystemExit("web/index.html에서 모의 데이터 줄을 하나만 찾아야 합니다.")
            with open(os.path.join(STAGE, "web", name), "w", encoding="utf-8", newline="") as f:
                f.write(page.replace(MOCK_SLOT, PACKED_SLOT))
        else:
            shutil.copyfile(path, os.path.join(STAGE, "web", name))
        names.append(name)
    return names


def icon_file():
    """트레이 아이콘의 그림으로 만든 .ico의 내용. 256은 PNG로, 나머지는 아이콘 자원 그대로 넣는다."""
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from tracker.png import encode_png
    from tracker.tray import draw, icon_resource
    images = []
    for size in ICON_SIZES:
        if size < 256:
            images.append(icon_resource(size))
            continue
        rgba = bytearray(draw(size))
        rgba[0::4], rgba[2::4] = rgba[2::4], rgba[0::4]
        images.append(encode_png(size, size, [bytes(rgba[y * size * 4:(y + 1) * size * 4]) for y in range(size)]))
    head, offset = struct.pack("<HHH", 0, 1, len(images)), 6 + 16 * len(images)
    for size, data in zip(ICON_SIZES, images):
        head += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return head + b"".join(images)


def write_icon():
    os.makedirs(BUILD, exist_ok=True)
    with open(ICON, "wb") as f:
        f.write(icon_file())


def pyinstaller():
    env = dict(os.environ, POE2_BUILD_STAGE=STAGE, POE2_BUILD_ICON=ICON)
    work = os.path.join(BUILD, "pyinstaller")
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN",
           "--distpath", DIST, "--workpath", work, SPEC]
    print("[만들기] " + " ".join(cmd))
    code = subprocess.call(cmd, cwd=REPO, env=env)
    if code != 0:
        raise SystemExit(f"PyInstaller가 실패했습니다(끝 코드 {code}).")
    return os.path.join(work, NAME, f"warn-{NAME}.txt")


def missing_tracker_imports(warn_file):
    """PyInstaller가 찾지 못한 모듈 중 이 프로그램(tracker)이 부르는 것."""
    out = []
    try:
        with open(warn_file, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return out
    for line in lines:
        m = re.match(r"missing module named '?([\w.]+)'? - imported by (.*)", line.strip())
        if not m:
            continue
        importers = [part.strip().split(" ")[0] for part in m.group(2).split(",")]
        if any(name == "tracker" or name.startswith("tracker.") for name in importers):
            out.append(line.strip())
    return out


def files_of(top):
    out = []
    for folder, _, names in os.walk(top):
        for name in names:
            path = os.path.join(folder, name)
            out.append((os.path.relpath(path, top), os.path.getsize(path)))
    return sorted(out)


def problems(top, web_names):
    """만든 폴더에서 넣지 말아야 할 것과 빠진 것."""
    found = []
    files = files_of(top)
    for rel, _ in files:
        parts = rel.replace("\\", "/").split("/")
        if FORBIDDEN_DIRS.intersection(parts[:-1]):
            found.append(f"넣지 않는 폴더: {rel}")
        elif any(re.search(p, parts[-1].lower()) for p in FORBIDDEN_FILES):
            found.append(f"넣지 않는 파일: {rel}")
    for exe in EXES:
        if not os.path.isfile(os.path.join(top, exe)):
            found.append(f"없음: {exe}")
    internal = os.path.join(top, "_internal")
    web = os.path.join(internal, "web")
    have = sorted(os.listdir(web)) if os.path.isdir(web) else []
    if have != sorted(web_names):
        found.append(f"웹 화면 파일이 다릅니다: {have}")
    page = os.path.join(web, "index.html")
    if os.path.isfile(page):
        with open(page, encoding="utf-8") as f:
            text = f.read()
        if "mock-data" in text or PACKED_SLOT not in text:
            found.append("_internal/web/index.html에 모의 데이터 줄이 남았거나 자리 표시가 없습니다")
    if not os.path.isfile(os.path.join(internal, "config.json")):
        found.append("없음: _internal/config.json")
    return found, files


def make_zip(top, target):
    if os.path.exists(target):
        os.remove(target)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel, _ in files_of(top):
            z.write(os.path.join(top, rel), os.path.join(NAME, rel))
    return target


def mb(n):
    return f"{n / 1024 / 1024:.1f} MB"


def main():
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    try:
        import PyInstaller      # noqa: F401
    except ImportError:
        raise SystemExit("PyInstaller가 없습니다. 빌드용 가상 환경에서 pip install -r requirements-build.txt")
    ver = version()
    print(f"[만들기] {NAME} {ver}")
    web_names = stage()
    write_icon()
    warn_file = pyinstaller()
    missing = missing_tracker_imports(warn_file)
    top = os.path.join(DIST, NAME)
    found, files = problems(top, web_names)
    if missing:
        found += ["tracker가 부르는데 빠진 모듈: " + line for line in missing]
    total = sum(size for _, size in files)
    print(f"[결과] {top}: 파일 {len(files)}개, {mb(total)}")
    for rel, size in sorted(files, key=lambda f: -f[1])[:10]:
        print(f"  {mb(size):>9}  {rel}")
    if found:
        for line in found:
            print(f"[문제] {line}")
        raise SystemExit("넣지 말아야 할 것이 있거나 빠진 것이 있어 zip을 만들지 않았습니다.")
    target = make_zip(top, os.path.join(DIST, f"{NAME}-{ver}.zip"))
    print(f"[zip] {target}: {mb(os.path.getsize(target))}")


if __name__ == "__main__":
    main()
