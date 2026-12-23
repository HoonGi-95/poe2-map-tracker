"""맵 한 판(run)의 시작/종료를 판정하는 상태 기계.

규칙
- 맵 지역에 들어가면 판이 시작된다.
- 은신처로 돌아오면 판이 끝난다(completed).
- 단, 사망 직후 은신처로 돌아온 경우는 종료로 보지 않는다(died).
  같은 맵(지역+시드)에 다시 들어가면 그 판을 이어서 재고(끝내면 정상 판),
  다른 맵을 시작하면 맵을 잃은 것으로 보고 그 판을 기록에서 지운다(on_discard).
- 제외 지역(excluded_prefixes)은 맵 접두사로 시작해도 맵으로 보지 않는다. 경로석 없이 가는 곳
  (마을, 심연의 구덩이 등)을 판으로 치지 않기 위한 것이다. 맵도 은신처도 아닌 지역과 같이 다룬다.
- 완료 후 같은 맵에 다시 들어가면(창고 정리 후 재입장 등) 그 판을 다시 연다.
- 소요 시간은 맵 안에 있던 시간만 더한다(은신처 체류 시간 제외).
"""
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Optional

from .parser import AreaEvent, DeathEvent

ACTIVE, COMPLETED, DIED, ABANDONED = "active", "completed", "died", "abandoned"


def _iso(ts):
    return ts.isoformat(sep=" ") if ts else None


def _ts(text):
    return datetime.fromisoformat(text) if text else None


@dataclass
class Run:
    area: str
    seed: int
    level: int
    started_at: datetime
    status: str = ACTIVE
    seconds: float = 0.0
    deaths: int = 0
    ended_at: Optional[datetime] = None
    id: Optional[int] = None
    batch_id: Optional[int] = None
    changed_at: Optional[datetime] = None   # 이 판을 마지막으로 바꾼 로그 줄의 시각(기록 구간 판단에 쓴다)


class RunTracker:
    def __init__(self, map_prefixes, home_prefixes, death_window_seconds=120,
                 on_change=None, on_new=None, on_discard=None, excluded_prefixes=()):
        self.map_prefixes = tuple(map_prefixes)
        self.home_prefixes = tuple(home_prefixes)
        self.excluded_prefixes = tuple(excluded_prefixes)
        self.death_window = death_window_seconds
        self.on_change = on_change or (lambda run: None)
        self.on_new = on_new or (lambda run: None)
        self.on_discard = on_discard or (lambda run: None)
        self.run: Optional[Run] = None
        self.in_map = False
        self.seg_start: Optional[datetime] = None
        self.last_death: Optional[datetime] = None
        self.last_ts: Optional[datetime] = None

    def snapshot(self):
        """프로그램을 껐다 켜도 이어 갈 수 있도록 현재 상태를 JSON으로 저장할 수 있는 dict로 만든다."""
        run = None
        if self.run:
            run = asdict(self.run)
            run["started_at"] = _iso(self.run.started_at)
            run["ended_at"] = _iso(self.run.ended_at)
            run["changed_at"] = _iso(self.run.changed_at)
        return {
            "run": run,
            "in_map": self.in_map,
            "seg_start": _iso(self.seg_start),
            "last_death": _iso(self.last_death),
        }

    def restore(self, snap):
        run = snap["run"]
        if run:
            run = dict(run, started_at=_ts(run["started_at"]), ended_at=_ts(run["ended_at"]),
                       changed_at=_ts(run.get("changed_at")))
            self.run = Run(**run)
        else:
            self.run = None
        self.in_map = snap["in_map"]
        self.seg_start = _ts(snap["seg_start"])
        self.last_death = _ts(snap["last_death"])

    def feed(self, event):
        self.last_ts = event.ts
        if self.run:
            self.run.changed_at = event.ts
        if isinstance(event, DeathEvent):
            if self.run and self.in_map:
                self.run.deaths += 1
                self.last_death = event.ts
                self.on_change(self.run)
        elif isinstance(event, AreaEvent):
            if event.area.startswith(self.excluded_prefixes):
                pass    # 판으로 치지 않는 지역. 그 외 지역과 같다
            elif event.area.startswith(self.map_prefixes):
                self._enter_map(event)
            elif event.area.startswith(self.home_prefixes):
                self._enter_home(event)
            # 그 외 지역(맵 안의 하위 지역 등)은 판이 계속되는 것으로 본다.

    def _enter_map(self, ev):
        run = self.run
        if run and (run.area, run.seed) == (ev.area, ev.seed):
            if not self.in_map:  # 같은 맵 재입장: 이어서 잰다
                run.status = ACTIVE
                run.ended_at = None
                self.in_map = True
                self.seg_start = ev.ts
                self.on_change(run)
            # 맵 안에서 다시 로딩(체크포인트 부활)된 경우 사망 대기 상태를 푼다
            self.last_death = None
            return
        if run and self.in_map:  # 은신처 복귀 없이 다른 맵이 시작됨(게임 종료 등)
            run.status = ABANDONED
            self.on_change(run)
        elif run and run.status == DIED:  # 죽어서 돌아온 뒤 다른 맵: 맵을 잃었다
            self.on_discard(run)
        self.run = Run(ev.area, ev.seed, ev.level, ev.ts, changed_at=ev.ts)
        self.in_map = True
        self.seg_start = ev.ts
        self.last_death = None
        self.on_new(self.run)

    def _enter_home(self, ev):
        run = self.run
        if not run or not self.in_map:
            return
        run.seconds += (ev.ts - self.seg_start).total_seconds()
        self.in_map = False
        died = (
            self.last_death is not None
            and (ev.ts - self.last_death).total_seconds() <= self.death_window
        )
        self.last_death = None
        run.status = DIED if died else COMPLETED
        run.ended_at = ev.ts
        self.on_change(run)
