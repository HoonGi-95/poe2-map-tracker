"""등록 키를 한 번 더 누르면 '맞다'인 확인을 한곳에 모은다: 새 묶음 시작, 묶음 바꾸기, 같은 서판 한 장 더(actions._ask).

- 타이머로 무엇을 실행하지 않는다. 시간이 지났는지는 다음에 키나 [예]를 눌렀을 때 시각을 비교해서만 판단한다.
- 묻는 중에 다른 것(다른 서판, 경로석, 아이템이 아닌 글)을 등록하거나 시간이 지나면 묻던 것은 버린다.
"""
import time


class Confirm:
    def __init__(self, seconds=10.0, clock=time.monotonic):
        self.seconds = seconds
        self.clock = clock
        self._key = None
        self._asked_at = None

    def ask(self, key):
        """key(무엇을 묻는지)에 대해 묻기 시작한다. 이전에 묻던 것은 버린다."""
        self._key, self._asked_at = key, self.clock()

    def take(self, key):
        """이번 누름이 묻던 것에 대한 '맞다'인지. 맞든 아니든 묻던 것은 버린다(한 번만 쓴다)."""
        ok = (self._key is not None and key == self._key
              and self.clock() - self._asked_at <= self.seconds)
        self._key = self._asked_at = None
        return ok

    @property
    def waiting(self):
        return self._key is not None
