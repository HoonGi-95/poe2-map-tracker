# -*- mode: python -*-
# PyInstaller 설정: 폴더 형태(onedir) 하나에 실행 파일 둘(docs/distribution.md "실행 파일 만들기").
#   poe2-tracker.exe      창 없음(더블클릭 = watch, 오버레이만 보인다)
#   poe2-tracker-cli.exe  콘솔(명령 줄에서 쓰기, 프로그램이 스스로 띄우는 명령)
# 직접 부르지 말고 tools/build_exe.py로 만든다(넣을 파일을 먼저 골라 두고, 만든 뒤 넣지 말아야 할 것이 없는지 본다).
import os
import re

from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                 VarFileInfo, VarStruct, VSVersionInfo)

REPO = os.path.dirname(SPECPATH)
STAGE = os.environ.get("POE2_BUILD_STAGE")
if not STAGE or not os.path.isdir(STAGE):
    raise SystemExit("tools/build_exe.py로 만드세요(넣을 파일을 고른 폴더 POE2_BUILD_STAGE가 없습니다).")

ICON = os.environ.get("POE2_BUILD_ICON")     # 트레이 아이콘과 같은 그림(build_exe.write_icon이 만든다)
if not ICON or not os.path.isfile(ICON):
    raise SystemExit("tools/build_exe.py로 만드세요(아이콘 파일 POE2_BUILD_ICON이 없습니다).")

with open(os.path.join(REPO, "tracker", "__init__.py"), encoding="utf-8") as f:
    VERSION = re.search(r'__version__\s*=\s*"([^"]+)"', f.read()).group(1)
NUMS = tuple((list(map(int, re.findall(r"\d+", VERSION))) + [0, 0, 0, 0])[:4])

# 넣지 않는 모듈. 프로그램이 쓰지 않는 개발·시험용 표준 라이브러리다
# (빌드 뒤 warn 파일에서 tracker가 부르는 것이 빠지지 않았는지 build_exe.py가 본다)
EXCLUDES = ["unittest", "pydoc", "pydoc_data", "test", "lib2to3", "pip", "setuptools", "distutils",
            "xmlrpc", "asyncio", "multiprocessing", "concurrent", "tkinter.test", "idlelib", "turtledemo", "turtle"]

a = Analysis(
    [os.path.join(SPECPATH, "exe_entry.py")],
    pathex=[REPO],
    binaries=[],
    datas=[(os.path.join(STAGE, "config.json"), "."), (os.path.join(STAGE, "web"), "web")],
    hiddenimports=collect_submodules("tracker"),    # 함수 안에서 늦게 부르는 모듈까지 모두
    hookspath=[],
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,     # assert·docstring을 그대로 둔다(argparse 도움말 등)
)
pyz = PYZ(a.pure)


def version_info(name, description):
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=NUMS, prodvers=NUMS),
        kids=[StringFileInfo([StringTable("041204B0", [
                  StringStruct("ProductName", "poe2-tracker"),
                  StringStruct("FileDescription", description),
                  StringStruct("FileVersion", VERSION),
                  StringStruct("ProductVersion", VERSION),
                  StringStruct("OriginalFilename", name + ".exe"),
                  StringStruct("InternalName", name)])]),
              VarFileInfo([VarStruct("Translation", [0x0412, 1200])])])


def program(name, console, description):
    # UPX는 쓰지 않는다(백신 오탐). 매니페스트는 PyInstaller 기본(asInvoker): uac_admin을 켜지 않는다
    # (관리자 권한은 단축키 도우미만 runas로, docs/overlay.md)
    return EXE(pyz, a.scripts, [], exclude_binaries=True, name=name, debug=False, bootloader_ignore_signals=False,
               strip=False, upx=False, console=console, disable_windowed_traceback=False, uac_admin=False,
               icon=ICON, version=version_info(name, description))


gui = program("poe2-tracker", False, "poe2-tracker")
cli = program("poe2-tracker-cli", True, "poe2-tracker (console)")

coll = COLLECT(gui, cli, a.binaries, a.datas, strip=False, upx=False, name="poe2-tracker")
