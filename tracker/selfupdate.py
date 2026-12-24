"""watch 쪽의 업데이트(docs/distribution.md "프로그램 안에서 업데이트"). 새 버전을 찾았거나 지난 업데이트의 결과가 있을 때만
불러온다. 요청과 파일 일은 따로 띄운 프로세스가 한다(update_files.py). 사용자가 누르기 전에는 받지 않는다."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time

from . import __version__
from . import overlay_view as view
from . import paths

EXES = ("poe2-tracker.exe", "poe2-tracker-cli.exe")
OWN = {*EXES, "_internal"}      # 프로그램 폴더에 있는 것. 다른 것이 섞인 폴더는 바꾸지도 지우지도 않는다
HARMLESS = {"desktop.ini", "thumbs.db"}
HELPER_SECONDS = 20     # 끝낼 때 관리자 권한 단축키 도우미가 끝나기를 기다리는 시간
READY_SECONDS = 30      # 새 버전이 떴다고 알릴 때까지 기다리는 시간(처음에는 백신이 검사한다)


def take_result(work):
    """지난 업데이트의 결과를 한 번 읽고 지운다. 없으면 None."""
    path = os.path.join(work, "result.json")
    try:
        with open(path, encoding="utf-8") as f:
            result = json.load(f)
        os.remove(path)
    except (OSError, ValueError):
        return None
    if not isinstance(result, dict) or (result.get("state") == "done" and result.get("version") != __version__):
        return None
    return result


def clean_up(work, tries=20):
    """쓰지 않은 채 남은 새 폴더를 지운다. 이름은 받을 때 적어 둔 것만 본다. 예전 버전의 폴더는 remove_older가 맡는다."""
    for name in os.listdir(work):
        path = os.path.join(work, name)
        try:
            if name.startswith("staged-"):
                with open(path, encoding="utf-8") as f:
                    staged = f.read()
                for _ in range(tries):      # 폴더를 바꾸던 프로그램이 곧 끝난다
                    if (not os.path.isdir(staged) or "-new-" not in os.path.basename(staged)
                            or os.path.normcase(staged) == os.path.normcase(os.path.dirname(sys.executable))):
                        break
                    shutil.rmtree(staged, ignore_errors=True)
                    if os.path.isdir(staged):
                        time.sleep(1)
            os.remove(path)
        except OSError:
            pass
    try:
        os.rmdir(work)
    except OSError:
        pass


def read_old(listing):
    """업데이트가 만든 예전 버전 폴더의 목록."""
    try:
        with open(listing, encoding="utf-8") as f:
            found = json.load(f)
    except (OSError, ValueError):
        return []
    return [p for p in found if isinstance(p, str) and os.path.isabs(p)] if isinstance(found, list) else []


def write_old(listing, folders):
    tmp = listing + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(folders, f, ensure_ascii=False)
    os.replace(tmp, listing)


def same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def older(listing, last):
    """목록에 있고 아직 남아 있는 폴더 가운데 바로 앞 버전(last)과 지금 실행 중인 폴더가 아닌 것. 다른 파일이 섞인 것은 뺀다."""
    running, found = os.path.dirname(sys.executable), []
    for path in read_old(listing):
        try:
            if not same(path, last) and not same(path, running) and not (
                    {n.lower() for n in os.listdir(path)} - OWN - HARMLESS):
                found.append(path)
        except OSError:
            pass
    return found


def remove_older(listing, last):
    """업데이트가 끝난 그 한 번에만 부른다(사용자 결정 2026-12-24: 바로 앞 버전 하나만 남긴다). 쓰는 중이라 지우지 못한 것은
    목록에 두어 다음 업데이트 때 다시 해 본다."""
    for path in older(listing, last):
        try:
            gone = path
            if not path.endswith("-removing"):      # 쓰는 중이면 여기서 막혀 폴더가 반만 지워지지 않는다
                gone = path + "-removing"
                if os.path.exists(gone):
                    continue
                os.rename(path, gone)
                write_old(listing, read_old(listing) + [gone])
            shutil.rmtree(gone, ignore_errors=True)
        except OSError:
            pass
    try:
        write_old(listing, [p for p in read_old(listing) if os.path.isdir(p)])
    except OSError:
        pass


class Updater:
    """누름 하나를 받기 → 확인 → 프로그램 끝내기 → 폴더 바꾸기 → 다시 켜기로 잇는다. 실패하면 한 번 알리고 멈춘다.

    post(fn, *args): 이 객체의 스레드로 넘긴다. tell(이벤트, 어디서 눌렀는지): 진행과 결과를 보인다.
    status(): 기록 상태. refusal(): 지금 바꾸면 안 되는 까닭 또는 None(맵 안, 다른 창이 열려 있음).
    before_quit(): 같은 폴더의 다른 프로세스(편집 서버)를 끈다. quit(): [끝내기]와 같은 길."""

    def __init__(self, info, cfg, root, work, log_path, post, tell, status, refusal, before_quit, quit, changed,
                 frozen=None, popen=subprocess.Popen, open_page=None):
        frozen = getattr(sys, "frozen", False) if frozen is None else frozen
        self.info, self.cfg, self.root, self.work, self.log_path = info, cfg, root, work, log_path
        self.post, self.tell_to, self.status, self.refusal = post, tell, status, refusal
        self.before_quit, self.quit, self.changed, self.popen = before_quit, quit, changed, popen
        self.open_page = open_page or (lambda: os.startfile(page_url(cfg)))
        self.can = bool(frozen and info["asset"])       # 소스로 돌 때는 바꾸지 않고 페이지만 연다
        self.busy = False
        self.staged = None
        self.process = None     # 이 프로그램이 끝나기를 기다리는 apply-update
        self.agreed = None
        self.origin = "overlay"

    @property
    def offer(self):
        return {"version": self.info["version"], "current": __version__, "can": self.can,
                "size": self.info["asset"]["size"] if self.info["asset"] else None}

    def tell(self, state, **more):
        self.tell_to(dict(more, type="menu", name="app_update", state=state, version=self.info["version"]), self.origin)

    def click(self, origin="overlay", agreed=None):
        """agreed: 끝내면 잃는 것을 보고 받아들인 글(overlay_view.quit_question)."""
        self.origin = origin
        if not self.can:
            return self.open_page()
        if self.busy:
            return self.tell("busy")
        why = self.refusal()
        if why:
            return self.tell("refused", text=why)
        question = view.quit_question(self.status())
        if question and question != agreed:
            return self.tell("ask", text=question)
        self.agreed = question
        self.busy = True
        if self.staged:
            return self.apply()
        self.tell("started")
        threading.Thread(target=self._fetch, name="update-fetch", daemon=True).start()

    def fail(self, text):
        self.busy, self.can = False, False      # 이번에는 더 하지 않는다. 페이지 열기만 남긴다
        self.changed()
        self.tell("failed", text=text)

    def _run(self, cmd, cwd, env=None, stdin=subprocess.DEVNULL):
        from .menu import CREATE_NO_WINDOW
        return self.popen(cmd, cwd=cwd, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env=dict(env or os.environ, PYTHONIOENCODING="utf-8"), creationflags=CREATE_NO_WINDOW)

    def _fetch(self):
        from .menu import command
        staged, last = None, ""
        try:
            process = self._run(command("fetch-update", "--info", json.dumps(self.info)), self.root)
            for raw in process.stdout:
                line = raw.decode("utf-8", errors="replace").strip()
                if line.startswith("[진행] "):
                    self.post(lambda text=line[5:]: self.tell("progress", text=text))
                elif line.startswith("[받음] "):
                    staged = json.loads(line[5:])["path"]
                elif line:
                    last = line
            code = process.wait()
        except (OSError, ValueError) as err:
            code, last = 1, f"받기를 띄우지 못했습니다: {err}"
        if code or not staged:
            self.post(self.fail, last or f"새 버전을 받지 못했습니다(끝 코드 {code}).")
        else:
            self.post(self.fetched, staged)

    def fetched(self, staged):
        self.staged = staged
        if not self.hold():
            self.apply()

    def hold(self):
        """받는 사이에 맵에 들어갔거나 잃을 것이 새로 생겼으면 바꾸지 않고 다시 누르기를 기다린다."""
        why = self.refusal()
        question = None if why else view.quit_question(self.status())
        if why or (question and question != self.agreed):
            self.busy = False
            self.tell("waiting", text=why or question)
            return True
        return False

    def apply(self):
        self.tell("restarting")
        threading.Thread(target=self._start_helper, name="update-apply", daemon=True).start()

    def job(self):
        install, exe = os.path.split(sys.executable)
        old = base = f"{install}-old-{__version__}"
        n = 1
        while os.path.exists(old):
            n += 1
            old = f"{base}-{n}"
        args = [a for a in sys.argv[1:] if a != "--replay"]     # 로그를 다시 읽는 것은 한 번 시킨 일이다
        return {"target": install, "new": self.staged, "old": old, "exe": exe, "args": args, "pid": os.getpid(),
                "version": self.info["version"], "origin": self.origin, "work": self.work, "log": self.log_path,
                "listing": paths.path("update_old")}

    def _start_helper(self):
        """새 폴더의 콘솔용 실행 파일을 띄우고, 떴다는 줄을 받은 뒤에만 이 프로그램을 끝낸다."""
        import ctypes
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("_PYI_")}
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        process, got = None, []
        try:
            exe = os.path.join(self.staged, "poe2-tracker-cli.exe")
            process = self._run([exe, "apply-update", json.dumps(self.job())], os.path.dirname(self.staged), env,
                                subprocess.PIPE)
            reader = threading.Thread(target=lambda: got.append(process.stdout.readline()), daemon=True)
            reader.start()
            reader.join(READY_SECONDS)
        except OSError as err:
            got.append(repr(err).encode())
        line = got[0].decode("utf-8", errors="replace").strip() if got else ""
        if line != f"[준비] {self.info['version']}":
            if process is not None:
                process.kill()
            return self.post(self.fail, "받은 새 버전이 이 PC에서 켜지지 않아 바꾸지 않았습니다.")
        ctypes.windll.user32.AllowSetForegroundWindow(process.pid)
        self.before_quit()
        self.post(self._leave, process)

    def _leave(self, process):
        if self.hold():
            process.kill()
        else:
            self.process = process
            self.quit()

    def release(self, helper_gone, seconds=HELPER_SECONDS):
        """watch가 정리를 마친 뒤 끝나기 직전에 부른다. 관리자 권한 도우미도 프로그램 폴더의 exe로 돌므로, 그 프로세스가 끝난 것을
        본 뒤에만 바꾸라고 알린다. 끝나지 않으면 바꾸지 말고 예전 것을 다시 켜라고 알린다. 업데이트로 끝내는 것이 아니면 아무 일도 없다."""
        if self.process is None:
            return
        try:
            self.process.stdin.write(b"go\n" if helper_gone(seconds) else b"helper\n")
            self.process.stdin.close()
        except OSError:
            pass


def page_url(cfg):
    return cfg["update"]["page_url"].format(repository=cfg["update"]["repository"])
