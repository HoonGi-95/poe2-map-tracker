"""캡처한 직후 그 판의 보상 가치를 알아보는 짧은 별도 프로세스(숨은 명령 analyze-capture)를 띄운다(사용자 결정 2026-12-24).

- 인식·시세 모듈은 watch에 불러오지 않는다. 이 모듈은 프로세스를 띄우고 그 출력의 PREFIX 줄(JSON 하나)만 읽는다.
- 화면을 다시 읽지 않는다. 띄운 명령이 읽는 것은 저장된 캡처 PNG와 받아 둔 시세 파일이고, 밖으로 요청하지 않는다.
- 게임과 같이 도므로 우선순위를 낮추고 한 번에 하나만 띄운다. 맵에 들어가면 끝낸다(stop). 분석은 캡처 하나씩 통째로
  저장되므로(store.save_rewards) 도중에 끝내도 반쯤 쓴 결과가 남지 않고, 못 한 캡처는 다음 캡처나 [통계] 때 분석된다.
- 끝나기를 기다리는 것은 출력에 막혀 있는 스레드 하나다. 주기적으로 확인하지 않는다.
"""
import json
import os
import subprocess
import threading

from .menu import CREATE_NO_WINDOW, command

PREFIX = "[가치] "       # analyze-capture가 결과를 찍는 줄의 머리
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000    # 유휴(IDLE)는 게임이 CPU를 다 쓰면 끝나지 않을 수 있어 한 단계만 낮춘다

# 띄우지 않고 쉬는 까닭(hold)
UPDATING = {"state": "updating"}    # 아이템 데이터를 받는 중: 바뀌는 중인 파일을 읽지 않게
STATS = {"state": "stats"}          # stats가 도는 중: 같은 캡처를 둘이 함께 분석하지 않게
FAILED = {"state": "failed"}


class Valuer:
    """on_result((캡처 id, taken_at), 결과 dict)는 기다리는 스레드나 부른 스레드에서 부른다(받는 쪽이 넘긴다)."""

    def __init__(self, cwd, on_result, popen=None, log=print):
        self.cwd = cwd
        self.on_result = on_result
        self.popen = popen or subprocess.Popen
        self.log = log
        self._lock = threading.Lock()
        self._next = None       # 띄울 차례인 캡처
        self._last = None       # 마지막으로 부탁받은 캡처. 맵에 들어가면 잊는다
        self._process = None
        self._thread = None
        self._told = None       # 값을 알린 캡처
        self._held = None       # 쉬는 까닭(UPDATING, STATS)

    def start(self, cid, taken_at):
        """그 캡처의 가치를 알아본다. 도는 중이면 끝난 뒤 한 번 더 띄운다(그 사이 여러 번 부르면 마지막 것만)."""
        with self._lock:
            self._last = self._next = (cid, taken_at)
            held = self._held
            self._wake()
        if held:
            self.on_result((cid, taken_at), held)

    def again(self):
        """마지막 캡처를 한 번 더 본다(시세나 아이템 데이터를 새로 받았거나 stats가 분석했다)."""
        with self._lock:
            last = self._last
        if last:
            self.start(*last)

    def hold(self, why):
        """쉰다: 도는 것을 끝내고, release까지 띄우지 않는다. why(UPDATING, STATS)는 기다리는 캡처에 알리는 상태다.
        stats 때문이면 이미 알린 값은 그대로 둔다(그 값은 맞고, 끝나면 새 시세로 바뀐다)."""
        with self._lock:
            self._held = why
            self._kill()
            last = self._last
            tell = last and (why is not STATS or self._told != last)
        if tell:
            self.on_result(last, why)

    def release(self):
        """그만 쉬고 마지막 캡처를 본다. 그 사이 맵에 들어갔으면 잊었으므로 아무것도 하지 않는다."""
        with self._lock:
            self._held = None
        self.again()

    def stop(self):
        """도는 것을 끝내고 기다리던 것을 잊는다(맵에 들어감, 프로그램을 끝냄)."""
        with self._lock:
            self._next = self._last = self._told = None
            self._kill()

    def _kill(self):
        process, self._process = self._process, None
        if process is not None:
            try:
                process.terminate()
            except OSError:         # 이미 끝났다
                pass

    def _wake(self):
        if self._next and not self._held and self._thread is None:
            self._thread = threading.Thread(target=self._work, name="capture-value", daemon=True)
            self._thread.start()

    def _work(self):
        while True:
            with self._lock:
                job = self._next
                if job is None or self._held:
                    self._thread = None
                    return
                self._next = None
                try:
                    process = self._process = self._launch(job[0])
                except OSError as err:
                    process, error = None, err
            if process is None:
                self.log(f"[가치] 계산할 프로세스를 띄우지 못했습니다: {error}")
                self.on_result(job, FAILED)
                continue
            self._read(job, process)

    def _launch(self, cid):
        return self.popen(command("analyze-capture", "--capture", str(cid)), cwd=self.cwd, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                          creationflags=CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS)

    def _read(self, job, process):
        told, last = False, ""
        for raw in process.stdout:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith(PREFIX):
                last = line or last
                continue
            try:
                result = json.loads(line[len(PREFIX):])
            except ValueError:
                continue
            if self._tell(job, process):
                told = True
                self.on_result(job, result)
        code = process.wait()
        process.stdout.close()
        with self._lock:
            stopped = self._process is not process
            if not stopped:
                self._process = None
        if not told and not stopped:
            self.log(f"[가치] 캡처를 분석하지 못했습니다(끝 코드 {code}): {last}")
            self.on_result(job, FAILED)

    def _tell(self, job, process):
        """이 프로세스의 결과를 알려도 되는지(끝내지 않았는지)."""
        with self._lock:
            if self._process is not process:
                return False
            self._told = job
            return True
