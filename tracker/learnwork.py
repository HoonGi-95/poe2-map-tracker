"""숫자를 익힌 뒤 미룬 캡처를 계산하는 별도 프로세스(숨은 명령 analyze-waiting)를 편집 서버가 띄운다(사용자 결정 2026-12-24).

편집 서버는 캡처를 분석하지 않는다. 띄운 명령은 저장된 캡처와 받아 둔 파일만 읽고, 밖으로 요청하지 않는다. 게임과 같이
돌 수 있어 우선순위를 낮추고 창 없이 띄운다. 한 번에 하나만 돌고, 도는 중에 또 부탁하면 끝난 뒤 한 번 더 돈다.
"""
import json
import os
import re
import subprocess
import threading

from .capturevalue import BELOW_NORMAL_PRIORITY_CLASS
from .menu import CREATE_NO_WINDOW, command

PREFIX = "[계산] "      # analyze-waiting이 결과(JSON)를 찍는 줄의 머리
STEP = re.compile(r"\[분석\] (\d+)/(\d+) ")


class Work:
    """state: idle(띄운 적 없음), running, done(계산함), map(맵 안이라 멈춤), data(아이템 데이터 없음), failed."""

    def __init__(self, cwd, popen=None, log=print):
        self.cwd, self.popen, self.log = cwd, popen or subprocess.Popen, log
        self._lock = threading.Lock()
        self._view = {"state": "idle", "done": 0, "total": 0}
        self._again = None
        self.fresh = False      # 끝났는데 서버가 아직 새 결과로 다시 읽지 않았다

    def view(self):
        with self._lock:
            return dict(self._view)

    def start(self, cell):
        with self._lock:
            if self._view["state"] == "running":
                self._again = cell
                return
            self._view = {"state": "running", "done": 0, "total": 0}
        threading.Thread(target=self._run, args=(cell,), name="learn-work", daemon=True).start()

    def _run(self, cell):
        while True:
            result = self._one(cell)
            with self._lock:
                cell, self._again = self._again, None
                self.fresh = True
                self._view = dict(self._view, **result) if cell is None else {"state": "running", "done": 0, "total": 0}
            if cell is None:
                return

    def _one(self, cell):
        result, last = None, ""
        try:
            process = self.popen(command("analyze-waiting", "--cell", str(cell)), cwd=self.cwd, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                                 creationflags=CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS)
        except OSError as err:
            self.log(f"[숫자 알려 주기] 계산할 프로세스를 띄우지 못했습니다: {err}")
            return {"state": "failed"}
        for raw in process.stdout:
            line = raw.decode("utf-8", errors="replace").strip()
            last = line or last
            step = STEP.match(line)
            if step:
                with self._lock:
                    self._view.update(done=int(step[1]), total=int(step[2]))
            elif line.startswith(PREFIX):
                try:
                    result = json.loads(line[len(PREFIX):])
                except ValueError:
                    pass
        code = process.wait()
        process.stdout.close()
        if code or not isinstance(result, dict):
            self.log(f"[숫자 알려 주기] 캡처를 계산하지 못했습니다(끝 코드 {code}): {last}")
            return {"state": "failed"}
        return result
