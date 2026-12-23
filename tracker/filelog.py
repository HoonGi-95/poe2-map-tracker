"""진단 줄을 파일에도 남긴다(데이터 폴더의 logs/watch.log). 콘솔 창을 닫으면 사라지는 줄을 나중에 보려고.

- 줄이 생길 때만 쓴다(주기적으로 쓰지 않는다). 부르는 쪽이 상태가 바뀔 때만 줄을 만든다(hotkeys의 등록 상태 줄,
  받은 키, 등록 실패). 쓸 때마다 열고 닫는다(줄이 드물다).
- 파일이 limit 바이트를 넘으면 watch.log.1로 바꾸고(있던 .1은 지운다) 새로 쓴다. 그래서 많아야 limit의 두 배다.
- 쓰다가 실패해도(디스크, 권한) 부른 쪽을 멈추지 않는다. 처음 실패만 콘솔에 한 번 알린다.
"""
import os
import time

LIMIT = 256 * 1024


class FileLog:
    def __init__(self, path, limit=LIMIT, clock=time.time, warn=print):
        self.path = path
        self.limit = limit
        self.clock = clock
        self.warn = warn
        self.failed = False

    def write(self, text):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            try:
                if os.path.getsize(self.path) >= self.limit:
                    os.replace(self.path, self.path + ".1")
            except FileNotFoundError:
                pass
            stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.clock()))
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(f"{stamp} {text}\n")
        except OSError as err:
            if not self.failed:
                self.failed = True
                self.warn(f"  [진단 기록] {self.path}에 쓰지 못했습니다(콘솔에만 남깁니다): {err}")
