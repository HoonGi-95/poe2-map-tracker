"""옵션 단위 분석: 어떤 서판·경로석 옵션이 있는 판이 시간당 가치가 높은지(상관, 인과가 아님).

stats가 통계 화면을 만들 때 같이 계산해 stats/options.js로 쓴다(webdata.write_site). watch는 이 모듈을 부르지 않는다.
응답 모양은 docs/web-api.md의 "옵션 분석".

정한 것(주 세션 결정 2026-12-10, 사용자가 바꿀 수 있다. docs/decisions.md):
- 옵션의 단위: 해석된 옵션 문구의 틀(숫자를 #로 바꾼 것, itemtext의 template). 같은 틀이면 같은 옵션이다.
  서판 옵션과 경로석 옵션은 따로 센다. 서판 종류(tablet_key)도 옵션 하나처럼 본다. 수치 크기별로 나누지 않고
  수치 범위만 보여 준다.
- 붙는 곳: 서판 옵션은 그 묶음의 모든 판에, 경로석 옵션은 그 판에.
- 지표: 시간당 가치 = 판들의 가치 합 / 맵 안 시간 합(시간 가중). 같은 리그에서 그 옵션이 있는 판과 없는 판을 비교한다.
  경로석 옵션의 '없는 판'은 경로석을 등록한 판 중 그 옵션이 없는 판이다(등록하지 않은 판은 옵션을 모르므로 뺀다).
  서판 옵션의 '없는 판'은 서판이 없는 묶음의 판도 넣는다(서판 없음도 정상 기록).
- 불확실성: 묶음 단위 부트스트랩(클러스터 부트스트랩, 고정 씨앗)으로 차이의 95% 구간. 서판은 묶음 전체에 붙고 같은
  묶음의 판끼리는 얽혀 있어서(캐릭터, 시간대, 그날의 운) 판 하나씩 다시 뽑으면 구간이 너무 좁다(리뷰 #34, 주 세션 결정
  2026-12-10). 묶음을 층(있는 쪽만, 없는 쪽만, 두 쪽이 섞인 묶음)마다 다시 뽑고, 섞인 묶음은 두 쪽이 함께 움직인다.
  묶음이 적을 때 구간을 넓히는 보정(웰치 자유도의 t, 한쪽 묶음이 적으면 그 쪽을 따른다)을 하고, 묶음이 BOOT_CAP보다
  많으면 묶음 합계로 만든 비율 추정량 차이의 정규 근사(델타 방법)로 뽑는다.
  '표본 적음'은 판 수와 묶음 수를 함께 본다(MIN_RUNS, MIN_BATCHES. 수치는 docs/web-api.md).
- 판 집합은 report.collect와 같다: 캡처가 있는 완료 판 중 캡처를 모두 분석한 판(분석 전 판은 빼고 수를 알린다).
  죽어서 끝난 판도 캡처했으면 넣는다(사용자 결정 2026-12-25). 가치는 지금 시세(개수 x 단가, 단가가 min_unit_divine 미만이면 뺌, 시세 없는 아이템은 뺌).
  큰 드롭도 빼지 않는다. '가장 큰 판 하나를 뺐을 때'는 참고로만 같이 싣는다.
- 서판 조합 비교(report.combos와 같은 묶음 방식)도 여기서 만든다.
- 판당 시간·판당 가치(사용자 요청 2026-12-12, 시간이 많이 드는 옵션 찾기): 옵션마다 있는 쪽·없는 쪽의
  판당 시간(시간 합 / 판 수, 초)과 판당 가치(가치 합 / 판 수, div)를 더하고, 차이·비율·95% 구간을 시간당 가치와 같은
  방법(같은 묶음 층, 같은 다시 뽑기 표본, 같은 보정)으로 낸다. 시간당 가치의 값은 바뀌지 않는다(같은 난수를 같은 순서로 쓴다).

DB는 필요한 열만 읽는다: 묶음 머리, 서판 해석 결과, 완료 판(번호, 묶음, 시간, 경로석 해석 결과, 캡처 분석 여부),
판·아이템별 개수 합. 메모리는 판 수에 비례한다(판마다 숫자 몇 개와 옵션 번호 묶음).
"""
import json
import math
import random
import zlib

from .itemtext import tablet_label
from .runs import COMPLETED

MIN_RUNS = 10           # 있는 쪽이나 없는 쪽 판이 이보다 적으면 '표본 적음'
# 있는 쪽이나 없는 쪽 묶음이 이보다 적으면 '표본 적음'(근거: docs/web-api.md "구간 계산")
MIN_BATCHES = {"tablet": 4, "waystone": 2}
BOOT_REPS = 400         # 부트스트랩 반복 수(재서 정함, docs/web-api.md)
BOOT_CAP = 100          # 묶음이 이보다 많으면 정규 근사로 뽑는다(재서 정함, docs/web-api.md)
SEED = 20261210
LEVEL = 0.95

TABLET_TYPE, TABLET, WAYSTONE = "tablet_type", "tablet", "waystone"


def _info(text):
    try:
        value = json.loads(text) if text else None
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _mods(info):
    """해석 결과의 옵션 [(문구 틀, 값들)]. 틀이 없는 옵션은 건너뛴다."""
    out = []
    for m in info.get("mods") or []:
        if isinstance(m, dict) and m.get("template"):
            values = [v for v in m.get("values") or [] if isinstance(v, (int, float))]
            out.append((m["template"], values))
    return out


class _Registry:
    """옵션 (종류, 틀) -> 번호, 그리고 옵션마다 본 수치들의 범위."""

    def __init__(self):
        self.ids = {}
        self.keys = []
        self.labels = []
        self.ranges = []

    def get(self, kind, key, label=None):
        k = (kind, key)
        if k not in self.ids:
            self.ids[k] = len(self.keys)
            self.keys.append(k)
            self.labels.append(label or key)
            self.ranges.append([])
        return self.ids[k]

    def see(self, oid, values):
        ranges = self.ranges[oid]
        for i, v in enumerate(values):
            if i < len(ranges):
                lo, hi = ranges[i]
                ranges[i] = [min(lo, v), max(hi, v)]
            else:
                ranges.append([v, v])


class _Run:
    __slots__ = ("id", "batch", "seconds", "divine", "chaos", "options", "waystone", "values", "master")

    def __init__(self, rid, batch, seconds):
        self.id, self.batch, self.seconds = rid, batch, seconds or 0.0
        self.divine = self.chaos = 0.0
        self.options = ()
        self.waystone = False
        self.values = ()
        self.master = None      # 대가 id(판에 붙는다). None이면 모름


def _read(db, basis, min_unit):
    """{리그: 상태}. 상태: runs(분석이 끝난 판), unanalyzed, registry, batch 정보."""
    leagues = {}
    batch_league = {}
    for bid, league, name in db.execute("SELECT id, league, name FROM batches ORDER BY id"):
        league = league or None               # NULL과 ""는 같은 '리그 기록 없음'
        batch_league[bid] = league
        st = leagues.setdefault(league or "", {"runs": [], "unanalyzed": 0, "reg": _Registry(), "tablets": {},
                                         "combo": {}, "names": {}, "batches_with_runs": {}, "priced": basis.has(league)})
        st["tablets"][bid] = []
        st["names"][bid] = name
    # 서판: 묶음마다 옵션 번호들(서판 종류 포함)과 조합 키
    for bid, info in db.execute("SELECT batch_id, info FROM tablets WHERE batch_id IS NOT NULL ORDER BY id"):
        if bid not in batch_league:
            continue
        st = leagues[batch_league[bid] or ""]
        st["tablets"][bid].append(_info(info) or {})
    for st in leagues.values():
        reg = st["reg"]
        per_batch = {}
        for bid, infos in st["tablets"].items():
            ids, seen = set(), []
            pairs = sorted((t.get("tablet_key") or t.get("name") or "?", tablet_label(t)) for t in infos)
            st["combo"][bid] = (tuple(k for k, _ in pairs), " + ".join(n for _, n in pairs) or "(서판 없음)")
            for t in infos:
                if t.get("tablet_key") or t.get("name"):
                    ids.add(reg.get(TABLET_TYPE, t.get("tablet_key") or t.get("name"), tablet_label(t)))
                for template, values in _mods(t):
                    oid = reg.get(TABLET, template)
                    ids.add(oid)
                    seen.append((oid, values))
            per_batch[bid] = (tuple(sorted(ids)), seen)
        st["tablets"] = per_batch

    by_id = {}
    for rid, bid, seconds, waystone, master, caps, analyzed in db.execute(
            "SELECT r.id, r.batch_id, r.seconds, r.waystone_info, r.master, COUNT(c.id), SUM(c.analyzed_at IS NOT NULL)"
            " FROM runs r JOIN captures c ON c.run_id = r.id WHERE r.status=? GROUP BY r.id ORDER BY r.id",
            (COMPLETED,)):
        if bid not in batch_league:
            continue
        st = leagues[batch_league[bid] or ""]
        st["batches_with_runs"].setdefault(bid, 0)
        if analyzed != caps:
            st["unanalyzed"] += 1
            st["batches_with_runs"][bid] += 1
            continue
        run = _Run(rid, bid, seconds)
        run.master = master
        tablet_ids, _ = st["tablets"][bid]
        ids = set(tablet_ids)
        info = _info(waystone)
        if info:
            run.waystone = True
            vals = []
            for template, values in _mods(info):
                oid = st["reg"].get(WAYSTONE, template)
                ids.add(oid)
                vals.append((oid, values))
            run.values = tuple(vals)
        run.options = frozenset(ids)
        st["runs"].append(run)
        by_id[rid] = (run, st["priced"], batch_league[bid])
    # 가치: 판·아이템별 개수 합에 지금 단가를 곱한다(report.collect와 같은 규칙)
    for rid, category, item_id, count in db.execute(
            "SELECT c.run_id, w.category, w.item_id, SUM(w.count) FROM rewards w JOIN captures c ON c.id = w.capture_id"
            " WHERE w.item_id IS NOT NULL AND w.count IS NOT NULL GROUP BY c.run_id, w.category, w.item_id"):
        got = by_id.get(rid)
        if not got or not got[1]:
            continue
        run, _, league = got
        unit = basis.prices.get((league, category, item_id))
        if unit is not None and unit[0] >= min_unit:
            run.divine += count * unit[0]
            run.chaos += count * (unit[1] or 0)
    return leagues


def _per_hour(value, seconds):
    return value / (seconds / 3600) if value is not None and seconds else None


def _per_run(value, runs):
    return value / runs if value is not None and runs else None


def group(runs, priced):
    """판 묶음의 합계, 시간당 가치, 판당 시간(초)·판당 가치."""
    seconds = sum(r.seconds for r in runs)
    divine = sum(r.divine for r in runs) if priced else None
    chaos = sum(r.chaos for r in runs) if priced else None
    return {"runs": len(runs), "batches": len({r.batch for r in runs}), "seconds": seconds,
            "divine": divine, "chaos": chaos,
            "divine_per_hour": _per_hour(divine, seconds), "chaos_per_hour": _per_hour(chaos, seconds),
            "seconds_per_run": _per_run(seconds, len(runs)), "divine_per_run": _per_run(divine, len(runs)),
            "chaos_per_run": _per_run(chaos, len(runs))}


# 비교하는 지표: 묶음 합계 벡터(한쪽마다 가치 합 0, 시간 합 1, 판 수 2. 없는 쪽은 3을 더한 자리)의
# (분자 자리, 분모 자리, 곱). 모두 '합 ÷ 합'의 비율 추정량이라 같은 방법(층별 묶음 부트스트랩, 델타 방법)으로 구간을 낸다
HOUR, RUN_SECONDS, RUN_DIVINE = "hour", "run_seconds", "run_divine"
METRICS = {HOUR: (0, 1, 3600), RUN_SECONDS: (1, 2, 1), RUN_DIVINE: (0, 2, 1)}


def _clusters(with_runs, without_runs):
    """묶음마다 (있는 쪽 가치 합, 시간 합, 판 수, 없는 쪽 가치 합, 시간 합, 판 수)를 세 층으로 나눈다:
    있는 쪽 판만 있는 묶음, 없는 쪽 판만 있는 묶음, 두 쪽 판이 섞인 묶음(경로석 옵션). 묶음이 다시 뽑는 단위다.
    층은 시간으로 가른다(판당 지표를 더하기 전과 같게: 시간당 가치의 값이 바뀌지 않게)."""
    sums = {}
    for side, runs in ((0, with_runs), (3, without_runs)):
        for r in runs:
            c = sums.setdefault(r.batch, [0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
            c[side] += r.divine
            c[side + 1] += r.seconds
            c[side + 2] += 1
    strata = ([], [], [])
    for c in sums.values():
        has_w, has_o = c[1] > 0, c[4] > 0
        strata[0 if not has_o else 1 if not has_w else 2].append(c)
    return [s for s in strata if s]


def _diff_draws(strata, reps, rng, metrics):
    """층별 묶음 단위 부트스트랩: 층마다 그 층의 묶음 수만큼 복원 추출하고 묶음의 판을 통째로 넣어, 두 쪽의 비율 차이를
    reps번 뽑는다. 뽑은 표본 하나에서 metrics의 지표를 모두 낸다(지표끼리 같은 표본). 서판 옵션은 두 쪽을 따로 뽑는 것과
    같고, 경로석 옵션의 섞인 묶음은 두 쪽이 함께 움직인다. 한쪽 시간이 0인 표본은 버린다.
    반환: 지표마다 차이 목록 {지표: [..]}. 남은 표본이 reps의 절반보다 적으면 None."""
    out = []
    for _ in range(reps * 3):
        a = b = c = d = e = f = 0.0
        for stratum in strata:
            for k in rng.choices(stratum, k=len(stratum)):
                a += k[0]
                b += k[1]
                c += k[2]
                d += k[3]
                e += k[4]
                f += k[5]
        if b > 0 and e > 0:
            out.append((a, b, c, d, e, f))
            if len(out) == reps:
                break
    if len(out) < reps // 2:
        return None
    draws = {}
    for m in metrics:
        num, den, scale = METRICS[m]
        draws[m] = [(s[num] / s[den] - s[3 + num] / s[3 + den]) * scale for s in out]
    return draws


def _spread(strata, metric=HOUR):
    """델타 방법(묶음 합계로 만든 비율 추정량을 선형으로 근사)의 분산과 웰치 자유도.
    반환: (보정한 분산, 보정하지 않은 분산(부트스트랩이 보는 것), 자유도). 어느 쪽이든 묶음이 2개 미만이면 None.
    묶음 수(m)는 시간이 있는 묶음으로 센다(층과 같게)."""
    num, den, _ = METRICS[metric]
    allc = [c for s in strata for c in s]
    tw, to = sum(c[den] for c in allc), sum(c[3 + den] for c in allc)
    mw, mo = sum(1 for c in allc if c[1] > 0), sum(1 for c in allc if c[4] > 0)
    if mw < 2 or mo < 2 or not tw or not to:
        return None
    rw, ro = sum(c[num] for c in allc) / tw, sum(c[3 + num] for c in allc) / to
    var = raw = var_w = var_o = 0.0
    for s in strata:
        n = len(s)
        if n < 2:
            continue
        uw = [(c[num] - rw * c[den]) / tw for c in s]
        uo = [(c[3 + num] - ro * c[3 + den]) / to for c in s]
        u = [x - y for x, y in zip(uw, uo)]
        for vals, acc in ((u, "d"), (uw, "w"), (uo, "o")):
            mean = sum(vals) / n
            ss = sum((x - mean) ** 2 for x in vals)
            if acc == "d":
                var += ss * n / (n - 1)
                raw += ss
            elif acc == "w":
                var_w += ss * n / (n - 1)
            else:
                var_o += ss * n / (n - 1)
    if var <= 0:
        return var, raw, max(1, min(mw, mo) - 1)
    # 웰치-새터스웨이트 자유도: 묶음이 적은 쪽의 불확실성이 크면 자유도가 그 쪽 묶음 수 쪽으로 내려간다
    den = (var_w ** 2 / (mw - 1) if var_w else 0.0) + (var_o ** 2 / (mo - 1) if var_o else 0.0)
    df = (var_w + var_o) ** 2 / den if den else mw + mo - 2
    return var, raw, max(1.0, df)


# t 분포의 97.5% 분위수(자유도: 값). 사이는 선형으로, 120보다 크면 1.96 쪽으로 줄인다
T975 = ((1, 12.706), (2, 4.303), (3, 3.182), (4, 2.776), (5, 2.571), (6, 2.447), (7, 2.365), (8, 2.306),
        (9, 2.262), (10, 2.228), (12, 2.179), (15, 2.131), (20, 2.086), (25, 2.060), (30, 2.042), (40, 2.021),
        (60, 2.000), (120, 1.980))


def t975(df):
    if df >= 120:
        return 1.96 + 0.02 * 120 / df
    prev = T975[0]
    for d, v in T975:
        if df <= d:
            if d == prev[0]:
                return v
            return prev[1] + (v - prev[1]) * (df - prev[0]) / (d - prev[0])
        prev = (d, v)
    return 1.96


def _quantile(sorted_values, q):
    pos = q * (len(sorted_values) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def interval(with_runs, without_runs, key):
    """차이(있는 쪽 - 없는 쪽, div/시간)의 95% 구간. intervals의 시간당 가치 몫."""
    return intervals(with_runs, without_runs, key, (HOUR,))[HOUR]


def intervals(with_runs, without_runs, key, metrics=(HOUR, RUN_SECONDS, RUN_DIVINE)):
    """지표마다 차이(있는 쪽 - 없는 쪽)의 95% 구간(층별 묶음 단위 부트스트랩) {지표: [아래, 위] 또는 None}.
    지표: HOUR(div/시간), RUN_SECONDS(초/판), RUN_DIVINE(div/판). 어느 쪽이든 판이 든 묶음이 2개 미만이면 None.
    씨앗은 옵션 키에서 만들어 옵션 순서와 상관없이 같다. 다시 뽑은 표본은 지표끼리 같다(한 번 뽑아 모든 지표를 낸다).
    시간당 가치의 구간은 판당 지표를 더하기 전과 같은 난수를 같은 순서로 써서 값이 같다.

    묶음이 적을 때의 보정: 부트스트랩은 층마다 퍼짐을 (n-1)/n만큼 작게 보고, 정규 분위수(1.96)는 묶음이 적으면 좁다.
    뽑은 차이를 관측한 차이 둘레로 sqrt(보정한 분산 / 보정하지 않은 분산) x t(웰치 자유도)/1.96만큼 넓힌다(지표마다
    그 지표의 분산과 자유도로). 한쪽 묶음이 적고 다른 쪽이 많으면 자유도가 적은 쪽을 따른다(리뷰 #34. 시뮬레이션 근거는
    docs/web-api.md "구간 계산", tests/options_sim.py). 묶음이 BOOT_CAP보다 많으면 다시 뽑지 않고 델타 방법의 정규
    근사로 뽑는다(지표마다 같은 씨앗)."""
    out = {m: None for m in metrics}
    strata = _clusters(with_runs, without_runs)
    if not strata:
        return out
    spreads = {m: _spread(strata, m) for m in metrics}
    if any(s is None for s in spreads.values()):
        return out
    allc = [c for s in strata for c in s]
    seed = SEED ^ zlib.crc32(key.encode("utf-8"))
    tail = (1 - LEVEL) / 2
    draws = None
    if len(allc) <= BOOT_CAP:
        draws = _diff_draws(strata, BOOT_REPS, random.Random(seed), metrics)
        if not draws:
            return out
    for m in metrics:
        num, den, scale = METRICS[m]
        var, raw, df = spreads[m]
        center = (sum(c[num] for c in allc) / sum(c[den] for c in allc)
                  - sum(c[3 + num] for c in allc) / sum(c[3 + den] for c in allc)) * scale
        t = t975(df) / 1.96
        if draws is None:
            rng = random.Random(seed)
            se = math.sqrt(var) * scale
            diffs = sorted(rng.gauss(center, se * t) for _ in range(BOOT_REPS))
        else:
            k = (math.sqrt(var / raw) if raw > 0 else 1.0) * t
            diffs = sorted(center + (x - center) * k for x in draws[m])
        out[m] = [_quantile(diffs, tail), _quantile(diffs, 1 - tail)]
    return out


def _without_top(runs):
    """가치가 가장 큰 판 하나를 뺀 판들과 그 판."""
    top = max(runs, key=lambda r: (r.divine, -r.id))
    return [r for r in runs if r is not top], top


def few(w, wo, kind):
    """표본 적음: 어느 쪽이든 판이 MIN_RUNS 미만이거나 묶음이 MIN_BATCHES[종류] 미만."""
    least = MIN_BATCHES[WAYSTONE if kind == WAYSTONE else TABLET]
    return min(w["runs"], wo["runs"]) < MIN_RUNS or min(w["batches"], wo["batches"]) < least


def _clear(iv, is_few):
    """구간이 0을 포함하지 않고 표본이 적지 않음."""
    return bool(iv and not is_few and (iv[0] > 0 or iv[1] < 0))


def _side_by_side(a, b, iv, is_few):
    """판당 지표 하나의 {diff, ratio, interval, clear}(있을 때 − 없을 때, 있을 때 ÷ 없을 때)."""
    if a is None or b is None:
        return {"diff": None, "ratio": None, "interval": None, "clear": False}
    return {"diff": a - b, "ratio": a / b if b else None, "interval": iv, "clear": _clear(iv, is_few)}


def compare(with_runs, without_runs, priced, key, kind=TABLET):
    """있는 판과 없는 판의 비교. 시간당 가치(diff, ratio, interval, clear, top_excluded)는 예전 그대로이고,
    판당 시간(per_run_seconds, 초/판)과 판당 가치(per_run_divine, div/판)를 같은 모양으로 더한다. 판당 시간은 시세가
    없어도 낸다. few(표본 적음)는 세 지표가 같은 표본이라 하나다."""
    w, wo = group(with_runs, priced), group(without_runs, priced)
    is_few = few(w, wo, kind)
    out = {"with": w, "without": wo, "diff": None, "ratio": None, "interval": None, "clear": False,
           "few": is_few, "top_excluded": None}
    a, b = w["divine_per_hour"], wo["divine_per_hour"]
    value = a is not None and b is not None
    ivs = intervals(with_runs, without_runs, key, (HOUR, RUN_SECONDS, RUN_DIVINE) if value else (RUN_SECONDS,))
    out["per_run_seconds"] = _side_by_side(w["seconds_per_run"], wo["seconds_per_run"], ivs[RUN_SECONDS], is_few)
    out["per_run_divine"] = _side_by_side(w["divine_per_run"], wo["divine_per_run"], ivs.get(RUN_DIVINE), is_few)
    if not value:
        return out
    out["diff"] = a - b
    out["ratio"] = a / b if b else None
    out["interval"] = ivs[HOUR]
    out["clear"] = _clear(out["interval"], is_few)
    # 참고: 양쪽에서 가치가 가장 큰 판 하나씩 뺐을 때(계산에는 쓰지 않는다, 요구사항 7)
    if len(with_runs) >= 2 and len(without_runs) >= 2:
        rest_w, top_w = _without_top(with_runs)
        rest_wo, top_wo = _without_top(without_runs)
        a2, b2 = group(rest_w, priced)["divine_per_hour"], group(rest_wo, priced)["divine_per_hour"]
        out["top_excluded"] = {"with_run": top_w.id, "with_run_divine": top_w.divine,
                               "without_run": top_wo.id, "without_run_divine": top_wo.divine,
                               "with_divine_per_hour": a2, "without_divine_per_hour": b2,
                               "diff": a2 - b2 if a2 is not None and b2 is not None else None}
    return out


def league_report(st):
    """리그 하나의 옵션 분석(모든 묶음)."""
    runs, reg, priced = st["runs"], st["reg"], st["priced"]
    # 옵션마다 본 수치의 범위: 합계에 든 판이 있는 묶음의 서판, 합계에 든 판의 경로석(계산마다 새로)
    ranges = _Registry()
    ranges.ranges = [[] for _ in reg.keys]
    used = {r.batch for r in runs}
    for bid, (_, seen) in st["tablets"].items():
        if bid in used:
            for oid, values in seen:
                ranges.see(oid, values)
    for r in runs:
        for oid, values in r.values:
            ranges.see(oid, values)
    registered = [r for r in runs if r.waystone]
    options = []
    for oid, (kind, key) in enumerate(reg.keys):
        pool = registered if kind == WAYSTONE else runs
        with_runs = [r for r in pool if oid in r.options]
        if not with_runs:
            continue                        # 분석 전 판에만 있던 옵션
        without_runs = [r for r in pool if oid not in r.options]
        row = {"id": oid, "kind": kind, "label": reg.labels[oid], "template": key,
               "ranges": ranges.ranges[oid] if kind != TABLET_TYPE else []}
        row.update(compare(with_runs, without_runs, priced, f"{kind}\n{key}", kind))
        options.append(row)
    options.sort(key=lambda o: (o["diff"] is None, -(o["diff"] or 0), o["kind"], o["label"]))
    return {"priced": priced, "unanalyzed_runs": st["unanalyzed"],
            "all": group(runs, priced), "waystone_registered": group(registered, priced),
            "options": options, "combos": combos(st), "by_master": by_master(runs, priced)}


def by_master(runs, priced):
    """대가마다 그 대가로 시작한 판들의 합계(사용자 결정 2026-12-22: 대가는 판에 붙는다). 판이 있는 대가만, 판 많은 순,
    모름(id None)은 맨 뒤. 옵션 분석에 옵션처럼 넣지 않고 따로 낸다. few의 기준은 판에 붙는 경로석 옵션과 같다."""
    groups = {}
    for r in runs:
        groups.setdefault(r.master, []).append(r)
    out = []
    for master, members in groups.items():
        row = dict(group(members, priced), id=master)
        row["few"] = row["runs"] < MIN_RUNS or row["batches"] < MIN_BATCHES[WAYSTONE]
        out.append(row)
    out.sort(key=lambda g: (g["id"] is None, -g["runs"], g["id"] or ""))
    return out


def combos(st):
    """서판 종류 조합(순서 무시)이 같은 묶음끼리(report.combos와 같은 묶음 방식). 판이 있는 묶음만."""
    by_batch = {}
    for r in st["runs"]:
        by_batch.setdefault(r.batch, []).append(r)
    groups = {}
    for bid, unanalyzed in st["batches_with_runs"].items():
        key, label = st["combo"][bid]
        g = groups.setdefault(key, {"label": label, "batch_ids": [], "runs": [], "unanalyzed_runs": 0})
        g["batch_ids"].append(bid)
        g["runs"] += by_batch.get(bid, [])
        g["unanalyzed_runs"] += unanalyzed
    out = []
    for g in groups.values():
        row = group(g["runs"], st["priced"])
        row.update(label=g["label"], batches=len(g["batch_ids"]), batch_ids=sorted(g["batch_ids"]),
                   batch_names=[st["names"][bid] for bid in sorted(g["batch_ids"])],
                   unanalyzed_runs=g["unanalyzed_runs"],
                   few=row["runs"] < MIN_RUNS or len(g["batch_ids"]) < MIN_BATCHES[TABLET])
        out.append(row)
    out.sort(key=lambda c: (-c["batches"], c["label"]))
    return out


def build(db, basis, min_unit_divine=0.0):
    """{리그 이름: 옵션 분석}. 묶음이 있는 리그만. 리그가 기록되지 않은 묶음(NULL과 "")은 "" 하나로 합친다
    (report.collect가 "(리그 기록 없음)" 하나로 합치는 것과 같다)."""
    return {league: league_report(st) for league, st in _read(db, basis, min_unit_divine).items()}


def settings():
    """화면에 함께 보일 계산 조건."""
    return {"min_runs": MIN_RUNS, "min_batches": dict(MIN_BATCHES), "bootstrap_unit": "batch",
            "bootstrap_reps": BOOT_REPS, "bootstrap_cap": BOOT_CAP, "seed": SEED,
            "level": LEVEL}
