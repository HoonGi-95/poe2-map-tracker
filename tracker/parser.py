"""게임 로그 한 줄을 이벤트로 바꾼다."""
import re
from dataclasses import dataclass
from datetime import datetime

LINE_RE = re.compile(
    r"^(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d) \d+ \w+ \[\w+ Client \d+\] (.*)$"
)
SCENE_RE = re.compile(r"^\[SCENE\] Set Source \[(.*)\]$")
AREA_RE = re.compile(r'^Generating level (\d+) area "([^"]+)" with seed (\d+)')


@dataclass
class AreaEvent:
    ts: datetime
    level: int
    area: str
    seed: int


@dataclass
class DeathEvent:
    ts: datetime
    text: str


@dataclass
class SceneEvent:
    """화면에 보이는 지역 이름이 바뀐 줄. name은 게임 언어로 된 이름이거나 "(null)" 같은 값(mapnames.py)."""
    ts: datetime
    name: str


class LogParser:
    def __init__(self, death_patterns, character_name=None):
        self.death_res = [re.compile(p) for p in death_patterns]
        self.character_name = character_name

    def parse(self, line):
        m = LINE_RE.match(line.rstrip("\r\n"))
        if not m:
            return None
        ts = datetime.strptime(m.group(1), "%Y/%m/%d %H:%M:%S")
        body = m.group(2)
        a = AREA_RE.match(body)
        if a:
            return AreaEvent(ts, int(a.group(1)), a.group(2), int(a.group(3)))
        s = SCENE_RE.match(body)
        if s:
            return SceneEvent(ts, s.group(1))
        if any(r.search(body) for r in self.death_res):
            # 파티원의 사망 메시지를 걸러내려면 config의 character_name을 지정한다.
            if self.character_name and self.character_name not in body:
                return None
            return DeathEvent(ts, body)
        return None
