"""오버레이의 [통계]·[설정]: 이 프로그램의 다른 명령(stats, setup)을 따로 프로세스로 띄운다.

따로 띄우는 까닭
- 캡처 분석·시세 계산·통계 화면 모듈을 게임과 같이 켜 두는 watch에 불러오지 않는다. 끝나면 그 메모리는 프로세스와
  함께 운영체제로 돌아간다.
- 명령 줄을 만드는 곳은 command() 하나다. 실행 파일로 묶여도 같은 명령 이름으로 자기 자신을 띄운다
  (관리자 권한 단축키 도우미만 hotkey_helper.helper_command가 만들고, 실행 파일도 console_executable로 고른다).

끝나기를 기다리는 것은 띄운 프로세스마다 스레드 하나가 wait()로 막혀 기다린다. 주기적으로 확인하지 않는다.
띄운 명령의 출력은 데이터 폴더의 logs/<이름>.log에 남는다(띄울 때마다 새로 쓴다). 실패하면 그 마지막 줄을 알린다.
"""
import os
import subprocess
import sys
import threading
import time

CREATE_NO_WINDOW = 0x08000000   # 콘솔 창을 새로 띄우지 않는다(출력은 로그 파일로)
FROM_WATCH = "POE2_TRACKER_FROM_WATCH"    # watch가 띄운 명령에 붙이는 환경 변수(__main__.watch_has_quit)
CLI_SUFFIX = "-cli"     # 실행 파일 묶음의 콘솔용 실행 파일: poe2-tracker.exe 옆의 poe2-tracker-cli.exe(docs/distribution.md)


def console_executable(executable, isfile=os.path.isfile):
    """창 없는 실행 파일(poe2-tracker.exe)이면 같은 폴더의 콘솔용(poe2-tracker-cli.exe). 이미 콘솔용이거나 옆에 없으면
    그대로. 프로그램이 스스로 띄우는 명령은 표준 입출력이 있는 콘솔용으로 띄운다(소스에서 python.exe로 띄우는 것과 같다)."""
    folder, name = os.path.split(executable)
    stem, ext = os.path.splitext(name)
    if stem.lower().endswith(CLI_SUFFIX):
        return executable
    candidate = os.path.join(folder, stem + CLI_SUFFIX + ext)
    return candidate if isfile(candidate) else executable


def command(*args, frozen=None, executable=None, isfile=os.path.isfile):
    """이 프로그램의 명령 하나(예: "stats")를 실행할 명령 줄. 실행 파일로 묶였으면(sys.frozen) 그 콘솔용 실행 파일에
    명령 이름을 넘기고, 아니면 지금 파이썬으로 -m tracker를 실행한다. 다른 곳에서 명령 줄을 만들지 않는다."""
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    executable = executable or sys.executable
    return [console_executable(executable, isfile), *args] if frozen else [executable, "-m", "tracker", *args]


def last_line(path, limit=4096):
    """로그 파일의 마지막 글 줄(실패 이유). 파일 끝 limit 바이트만 읽는다. 없으면 ""."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - limit))
            tail = f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    lines = [line.strip() for line in tail.splitlines() if line.strip()]
    return lines[-1] if lines else ""


class Launcher:
    """명령마다 하나씩만 띄운다. on_end(name, returncode, log_path)는 기다리는 스레드에서 부른다(받는 쪽이 넘긴다).
    started(process)는 띄운 직후 부른다(설정 창이 앞으로 올 수 있게 허락하는 데 쓴다).
    on_line(name, line)을 주면 출력을 파이프로 받아 한 줄씩 로그 파일에 쓰고 on_line을 부른다(기다리는 스레드에서,
    막혀서 읽으므로 주기적으로 확인하지 않는다). update-data의 진행을 보이는 데 쓴다."""

    def __init__(self, cwd, log_dir, on_end, popen=None, started=None, clock=None, on_line=None):
        self.cwd = cwd
        self.log_dir = log_dir
        self.on_end = on_end
        self.on_line = on_line
        self.popen = popen or subprocess.Popen
        self.started = started or (lambda process: None)
        self.clock = clock or (lambda: time.strftime("%Y-%m-%d %H:%M:%S"))
        self._lock = threading.Lock()
        self._running = {}

    def running(self, name):
        with self._lock:
            return name in self._running

    def log_path(self, name):
        return os.path.join(self.log_dir, f"{name}.log")

    def start(self, name, args):
        """name을 띄운다. 이미 돌고 있으면 False, 띄웠으면 True. 띄우지 못하면 OSError."""
        with self._lock:
            if name in self._running:
                return False
            self._running[name] = None      # 자리를 먼저 잡는다(띄우는 동안 다시 눌러도 하나만)
        out = None
        piped = self.on_line is not None
        try:
            cmd = command(*args)
            os.makedirs(self.log_dir, exist_ok=True)
            log = self.log_path(name)
            out = open(log, "w", encoding="utf-8")
            out.write(f"[{self.clock()}] {' '.join(cmd)}\n")
            out.flush()
            env = dict(os.environ, PYTHONIOENCODING="utf-8", **{FROM_WATCH: "1"})
            process = self.popen(cmd, cwd=self.cwd, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE if piped else out,
                                 stderr=subprocess.STDOUT, env=env, creationflags=CREATE_NO_WINDOW)
        except BaseException:
            if out is not None:
                out.close()
            with self._lock:
                self._running.pop(name, None)
            raise
        if not piped:
            out.close()     # 자식이 자기 핸들로 쓴다
            out = None
        with self._lock:
            self._running[name] = process
        try:
            self.started(process)
        except Exception:
            pass
        threading.Thread(target=self._wait, args=(name, process, log, out), name=f"menu-{name}",
                         daemon=True).start()
        return True

    def _wait(self, name, process, log, out=None):
        if out is not None:
            try:
                for raw in process.stdout:
                    line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                    out.write(line + "\n")
                    out.flush()
                    try:
                        self.on_line(name, line)
                    except Exception:
                        pass
            finally:
                out.close()
        code = process.wait()
        with self._lock:
            self._running.pop(name, None)
        self.on_end(name, code, log)


# 설정 창(setup)이 저장할 수 있는 값 중 watch가 켜져 있는 동안 바로 쓰지 못하는 것: 로그는 켤 때 연 파일을 계속 따라가고,
# 리그는 열린 묶음과 기록을 나누는 기준이라 켤 때 정한다
RESTART_KEYS = (("league", "리그"), ("log_path", "로그 파일"))


def settings_diff(cfg, fresh):
    """설정 창이 끝난 뒤 다시 읽은 설정 fresh를 지금 쓰는 cfg와 비교한다.
    (바로 쓸 새 보상 칸 또는 None, 알릴 글, 다시 켜야 쓰는 것의 안내 또는 "")."""
    grid = fresh["inventory_grid"] if fresh["inventory_grid"] != cfg["inventory_grid"] else None
    names = [label for key, label in RESTART_KEYS if fresh.get(key) != cfg.get(key)]
    later = f"{'·'.join(names)} 변경은 프로그램을 끄고 다시 켜야 적용됩니다." if names else ""
    notes = (["보상을 읽을 칸을 바꿨습니다(바로 적용)."] if grid else []) + ([later] if later else [])
    old, new = cfg.get("overlay", {}), fresh.get("overlay", {})
    for key, label in (("capture_banner", "캡처 알림 띠"), ("next_step", "다음 할 일 안내"),
                       ("icon_capture", "아이콘 오른쪽 클릭 캡처"),
                       ("capture_confirm", "캡처한 뒤 저장할지 묻기"),
                       ("capture_value", "캡처한 뒤 이번 판의 가치 보이기")):
        if old.get(key, True) != new.get(key, True):
            notes.append(f"{label}: {'켬' if new.get(key, True) else '끔'}(바로 적용).")
    send = fresh.get("register_sends_copy", True)
    if send != cfg.get("register_sends_copy", True):
        notes.append("등록 키가 게임에 Ctrl+C를 대신 보내게 했습니다(바로 적용)." if send else
                     "등록 키가 게임에 Ctrl+C를 보내지 않게 했습니다(바로 적용). 아이템에 Ctrl+C를 누른 뒤 등록 키를 누르세요.")
    app = fresh.get("stats_window") != "browser"
    if app != (cfg.get("stats_window") != "browser"):
        notes.append(f"통계 화면: {'프로그램 창' if app else '기본 브라우저'}으로 엽니다(다음에 열 때부터).")
    check = fresh.get("update_check", True)
    if check != cfg.get("update_check", True):
        notes.append(f"켤 때 새 버전 확인: {'켬' if check else '끔'}(다음에 켤 때부터).")
    return grid, " ".join(notes) or "바뀐 설정이 없습니다.", later


def auto_update_plan(reason, out_of_map, stats_running, block=None):
    """아이템 데이터를 자동으로 받을지(사용자 결정 2026-12-10). reason: datastate.missing의 결과.
    out_of_map: 맵 밖(경로석 맵이 아닌 모든 지역)임을 로그로 알고 있는지. 맵 안이거나 아직 모르면(켤 때) 받지 않고, 처음으로
    맵 밖임을 알게 될 때 받는다(기록 상태와 상관없이). block: datastate.blocked의 결과(4xx 뒤 멈춤).
    None(받을 것 없음), "blocked"(멈춤), "later"(맵 밖으로 가면), "wait"(통계가 끝난 뒤), "start"."""
    if not reason:
        return None
    if block:
        return "blocked"
    if not out_of_map:
        return "later"
    if stats_running:
        return "wait"
    return "start"
