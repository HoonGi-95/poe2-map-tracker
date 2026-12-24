"""통계를 볼 때 지금 시세를 얻는다. 기록에는 가격을 저장하지 않는다(사용자 결정, 2026-12-09).

- stats 명령을 실행한 그 한 번에서만 요청한다. watch는 시세를 요청하지 않는다.
- 요청은 update-data와 같다(poe.ninja 시세 항목, 60분 캐시, ETag, 1초 간격, 같은 UA).
  기록된 보상에 있는 분류만, 리그마다 받는다. 모든 묶음에 같은 시세를 적용한다.
- 시세 기준 시각은 쓴 시세 파일을 받은(또는 바뀌지 않았음을 확인한) 시각이다. 캐시 파일을 그대로 썼으면 그 파일의 시각이다.
- 받지 못하면 다시 시도하지 않는다. 그 뒤의 분류도 요청하지 않고 받아 둔 파일로만 계산한다.
  받아 둔 파일도 없는 분류는 가치를 매기지 않는다.
"""
from dataclasses import dataclass, field


class PriceError(Exception):
    pass


def unit_prices(category, table):
    """poe.ninja 시세표 하나를 {id: (디바인, 카오스)}로. 값은 디바인 기준으로 온다."""
    core = table.get("core") or {}
    if core.get("primary") != "divine":
        raise PriceError(f"{category} 시세표의 기준 화폐가 디바인이 아닙니다({core.get('primary')}).")
    chaos_per_divine = (core.get("rates") or {}).get("chaos")
    out = {}
    for line in table.get("lines", []):
        value = line.get("primaryValue")
        if value is not None:
            out[line["id"]] = (value, value * chaos_per_divine if chaos_per_divine else None)
    return out


@dataclass
class PriceBasis:
    prices: dict = field(default_factory=dict)      # {(리그, 분류, id): (디바인, 카오스)}
    times: dict = field(default_factory=dict)       # {(리그, 분류): 시세 기준 시각}
    stale: list = field(default_factory=list)       # 새로 받지 못해 받아 둔 파일을 쓴 (리그, 분류)
    missing: list = field(default_factory=list)     # 시세가 아예 없는 (리그, 분류)
    error: str = None                               # 받지 못한 까닭(처음 실패한 것)

    def has(self, league):
        return any(lg == league for lg, _ in self.times)

    def span(self, league):
        """그 리그의 시세 기준 시각 (가장 이른, 가장 늦은). 없으면 None."""
        times = sorted(t for (lg, _), t in self.times.items() if lg == league)
        return (times[0], times[-1]) if times else None


def current_prices(needed, fetch, cached):
    """needed: {리그: [분류]}. fetch(리그, 분류) -> (시세표, 기준 시각): 요청(캐시 규칙대로).
    cached(리그, 분류) -> (시세표, 기준 시각) 또는 None: 요청 없이 받아 둔 파일만."""
    basis = PriceBasis()
    for league, categories in needed.items():
        for category in categories:
            got = None
            if basis.error is None:
                try:
                    got = fetch(league, category)
                except Exception as err:    # 네트워크·응답 오류. 다시 시도하지 않는다
                    basis.error = f"{league} {category}: {err}"
            if got is None:
                got = cached(league, category)
                if got is None:
                    basis.missing.append((league, category))
                    continue
                basis.stale.append((league, category))
            table, at = got
            try:
                prices = unit_prices(category, table)
            except PriceError as err:
                basis.error = basis.error or str(err)
                basis.missing.append((league, category))
                continue
            basis.times[league, category] = at
            for item_id, value in prices.items():
                basis.prices[league, category, item_id] = value
    return basis


class ReceivedPrices:
    """받아 둔 시세 파일로만 만드는 시세(요청하지 않는다). 통계 화면이 떠 있는 동안 기록의 분류가 늘거나 파일이 바뀌면 다시 읽는다."""

    def __init__(self, categories, data):
        """categories(): {리그: [분류]}. data: gamedata.GameData."""
        self.categories = categories
        self.data = data
        self._seen = None

    def changed(self):
        """전에 읽은 뒤로 분류나 파일이 달라졌으면(처음이면 늘) 새로 읽은 PriceBasis, 아니면 None(파일의 시각만 본다)."""
        needed = self.categories()
        seen = [(league, c, self.data.price_file_time(league, c)) for league, cats in needed.items() for c in cats]
        if seen == self._seen:
            return None
        self._seen = seen
        basis = current_prices(needed, self.data.cached_price_table, self.data.cached_price_table)
        basis.stale.clear()     # 일부러 받아 둔 것을 읽었다. 새로 받지 못한 것이 아니다
        return basis
