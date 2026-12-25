"""묶음별·판별 통계를 계산하고 터미널 글로 만든다.

- 효율은 맵 안에 있던 시간 대비 가치다. 소모 비용은 계산하지 않는다.
- 판은 캡처가 있는 완료 판만 센다. 캡처 없이 지나간 판(skipped)은 '뺀 판'으로 수만 보여 준다.
  한 판에 캡처가 여럿이면(캡처 뒤 같은 맵에 다시 들어갔다 옴) 보상은 캡처들의 합이다.
- 가치는 개수 x 지금 시세(pricing.current_prices). 기록에는 가격이 없고, 볼 때마다 그때 시세로 계산한다.
  모든 묶음에 같은 시세를 쓰고, 시세 기준 시각을 함께 보여 준다.
- 단가가 min_unit_divine보다 낮은 아이템은 뺀다(기본 0: 빼지 않음).
- 모름 칸(아이템이나 개수를 모름)과 시세가 없는 아이템은 가치에 넣지 않고 칸 수만 보여 준다.
- 분석 전 캡처가 있는 판은 시간과 가치 모두 묶음 합계, 시간당 가치, 조합 비교에서 빼고 "분석 전 판 N개 제외"로
  알린다(사용자 결정 2026-12-09). 분석이 끝나면 들어간다. stats가 분석을 먼저 하므로 분석이 실패한 캡처에서만 생긴다.
- 묶음의 서판(종류와 옵션)과 판의 경로석(등급, 요약 수치)을 함께 보여 주고, 서판 종류 조합(순서 무시)이 같은
  묶음끼리 묶어 시간당 가치를 비교한다. 옵션 단위 비교는 tracker/options_report.py(통계 화면의 옵션 분석).
"""
import json
from dataclasses import dataclass, field

from .itemtext import mods_text, tablet_label, waystone_label
from .pricing import PriceBasis
from .runs import COMPLETED
from .store import AREA_NAME, SKIPPED, excluded_kinds

KIND_LABELS = {"waystone": "경로석", "tablet": "서판", "jewel": "주얼", "unusable": "붉은 바탕 장비", "remembered": "답한 그림"}      # 한 칸짜리 뺀 종류의 이름


def kind_names(kinds):
    """한 칸짜리 종류들의 이름을 정해 둔 순서로: "경로석·서판"."""
    return "·".join(KIND_LABELS.get(k, k) for k in (*KIND_LABELS, *sorted(set(kinds) - {*KIND_LABELS, "large"})) if k in kinds)


def excluded_text(kinds):
    """종류마다 센 것(store.excluded_kinds)을 한 줄로: "뺀 것 5: 경로석 2 · 서판 1 · 장비 2". 장비는 여러 칸이어도 하나로 센다. 없으면 빈 글."""
    kinds = {k: n for k, n in kinds.items() if n}
    parts = [f"{KIND_LABELS.get(k, k)} {kinds[k]}" for k in (*KIND_LABELS, *sorted(set(kinds) - {*KIND_LABELS, "large"})) if k in kinds]
    parts += [f"장비 {kinds['large']}"] if "large" in kinds else []
    return f"뺀 것 {sum(kinds.values())}: {' · '.join(parts)}" if parts else ""


@dataclass
class RunRow:
    run_id: int
    taken_at: str           # 마지막 캡처 시각
    area: str               # 맵 이름(모르면 지역 ID)
    seconds: float
    captures: int
    analyzed: bool          # 캡처를 모두 분석했는지
    unknown: int = 0
    excluded: dict = field(default_factory=dict)    # 보상에서 뺀 것 {종류: 개수}(store.excluded_kinds)
    known: int = 0          # 아이템과 개수를 아는 칸(시세가 없는 것도)
    unpriced: int = 0
    divine: float = None
    chaos: float = None
    items: dict = field(default_factory=dict)   # {이름: 개수}
    waystone: dict = None   # 경로석 해석 결과. 등록하지 않았으면 None
    died: bool = False      # 죽어서 끝난 판


@dataclass
class BatchRow:
    id: int
    league: str
    started_at: str
    closed_at: str
    runs: list
    skipped: int            # 캡처가 없어 뺀 판
    priced: bool            # 이 리그의 시세가 있는지
    tablets: list = field(default_factory=list)     # 서판 해석 결과
    name: str = None        # 사용자가 붙인 이름

    @property
    def counted(self):
        """합계에 넣는 판: 캡처를 모두 분석한 판."""
        return [r for r in self.runs if r.analyzed]

    @property
    def seconds(self):
        return sum(r.seconds for r in self.counted)

    def _sum(self, attr):
        return sum(getattr(r, attr) or 0 for r in self.counted) if self.priced else None

    @property
    def divine(self):
        return self._sum("divine")

    @property
    def chaos(self):
        return self._sum("chaos")

    @property
    def unknown(self):
        return sum(r.unknown for r in self.counted)

    @property
    def excluded(self):
        out = {}
        for r in self.counted:
            for kind, n in r.excluded.items():
                out[kind] = out.get(kind, 0) + n
        return out

    @property
    def unpriced(self):
        return sum(r.unpriced for r in self.counted)

    @property
    def unanalyzed(self):
        return sum(1 for r in self.runs if not r.analyzed)

    def per_hour(self, value):
        return value / (self.seconds / 3600) if value is not None and self.seconds else None


def collect(db, basis=None, min_unit_divine=0.0, batch=None):
    """{리그: [BatchRow]}. 리그 안에서는 묶음 순서대로. basis: 지금 시세(없으면 가치 없이). batch: 그 묶음만."""
    basis = basis or PriceBasis()
    out = {}
    for bid, league, started, closed, name in db.execute(
            "SELECT id, league, started_at, closed_at, name FROM batches WHERE ? IS NULL OR id=? ORDER BY id", (batch, batch)):
        priced = basis.has(league)
        runs = []
        for run_id, area, seconds, captures, analyzed, unknown, taken, waystone, excluded, died in db.execute(
                f"SELECT runs.id, COALESCE({AREA_NAME}, runs.area), runs.seconds, COUNT(c.id), SUM(c.analyzed_at IS NOT NULL),"
                " SUM(COALESCE(c.unknown, 0)), MAX(c.taken_at), runs.waystone_info,"
                " json_group_array(c.excluded), runs.died"
                " FROM runs JOIN captures c ON c.run_id = runs.id"
                " WHERE runs.batch_id=? AND runs.status=? GROUP BY runs.id ORDER BY runs.started_at, runs.id",
                (bid, COMPLETED)):
            row = RunRow(run_id, taken, area, seconds, captures, analyzed == captures, unknown, excluded_kinds(json.loads(excluded)),
                         waystone=json.loads(waystone) if waystone else None, died=bool(died))
            if priced:
                row.divine = row.chaos = 0.0
            for item, count, category, item_id in db.execute(
                    "SELECT w.name, w.count, w.category, w.item_id FROM rewards w"
                    " JOIN captures c ON c.id = w.capture_id WHERE c.run_id=? ORDER BY c.id, w.row, w.col",
                    (run_id,)):
                if item_id is None or count is None:
                    continue
                row.known += 1
                row.items[item] = row.items.get(item, 0) + count
                if not priced:
                    continue
                unit = basis.prices.get((league, category, item_id))
                if unit is None:
                    row.unpriced += 1
                elif unit[0] >= min_unit_divine:
                    row.divine += count * unit[0]
                    row.chaos += count * (unit[1] or 0)
            runs.append(row)
        skipped = db.execute("SELECT COUNT(*) FROM runs WHERE batch_id=? AND status=?",
                             (bid, SKIPPED)).fetchone()[0]
        tablets = [json.loads(info) for (info,) in db.execute(
            "SELECT info FROM tablets WHERE batch_id=? ORDER BY id", (bid,))]
        out.setdefault(league or "(리그 기록 없음)", []).append(
            BatchRow(bid, league, started, closed, runs, skipped, priced, tablets, name))
    return out


@dataclass
class ComboRow:
    label: str              # 서판 이름들(종류 순)
    batches: list

    @property
    def runs(self):
        return sum(len(b.counted) for b in self.batches)

    @property
    def unanalyzed(self):
        return sum(b.unanalyzed for b in self.batches)

    @property
    def seconds(self):
        return sum(b.seconds for b in self.batches)

    def _sum(self, attr):
        values = [getattr(b, attr) for b in self.batches]
        return None if any(v is None for v in values) else sum(values)

    @property
    def divine(self):
        return self._sum("divine")

    @property
    def chaos(self):
        return self._sum("chaos")

    def per_hour(self, value):
        return value / (self.seconds / 3600) if value is not None and self.seconds else None


def combos(batches):
    """서판 종류 조합(순서 무시)이 같은 묶음끼리 묶는다. 판이 있는 묶음만. 서판이 없는 묶음은 '(서판 없음)'."""
    groups = {}
    for b in batches:
        if not b.runs:
            continue
        pairs = sorted((t.get("tablet_key") or t.get("name") or "?", tablet_label(t)) for t in b.tablets)
        key = tuple(k for k, _ in pairs)
        label = " + ".join(name for _, name in pairs) or "(서판 없음)"
        groups.setdefault(key, ComboRow(label, [])).batches.append(b)
    return sorted(groups.values(), key=lambda c: (-len(c.batches), c.label))


def tablet_line(t):
    mods = mods_text(t.get("mods") or [])
    return tablet_label(t) + (f" [{mods}]" if mods else "")


def basis_lines(leagues, basis):
    """리그마다 시세 기준 시각과, 새로 받지 못했거나 없는 시세를 알리는 줄."""
    lines = []
    for league in leagues:
        span = basis.span(league)
        if span is None:
            lines.append(f"[{league}] 시세 없음: 가치 없이 아이템 개수만 보여 줍니다.")
            continue
        when = span[0] if span[0] == span[1] else f"{span[0]} ~ {span[1]}"
        lines.append(f"[{league}] 시세 기준 시각: {when} (poe.ninja)")
        stale = [c for lg, c in basis.stale if lg == league and (lg, c) in basis.times]
        if stale:
            lines.append(f"  새로 받지 못해 받아 둔 시세를 썼습니다: {', '.join(stale)}")
        missing = [c for lg, c in basis.missing if lg == league]
        if missing:
            lines.append(f"  시세가 없어 가치에 넣지 않은 분류: {', '.join(missing)}")
    if basis.error:
        lines.append(f"시세를 받지 못했습니다({basis.error}). 다시 시도하지 않았습니다.")
    return lines


def fmt_time(seconds):
    if seconds is None:
        return "-"
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_value(v, digits=2):
    return "-" if v is None else f"{v:,.{digits}f}"


def _state(b):
    if b.closed_at is None:
        return "진행 중"
    return "분석 전" if b.unanalyzed else "끝"


def text(leagues, basis=None):
    basis = basis or PriceBasis()
    lines = basis_lines([lg for lg in leagues if not lg.startswith("(")], basis) + [""]
    for league, batches in leagues.items():
        lines.append(f"[{league}]")
        lines.append(f"{'묶음':>4}  {'상태':<6}  {'판':>3}  {'맵 시간':>8}  {'가치(div)':>10}  {'가치(c)':>10}"
                     f"  {'div/시간':>9}  {'c/시간':>9}  {'모름 칸':>6}  {'뺀 판':>4}")
        for b in batches:
            lines.append(
                f"{b.id:>4}  {_state(b):<6}  {len(b.counted):>3}  {fmt_time(b.seconds):>8}  "
                f"{fmt_value(b.divine):>10}  {fmt_value(b.chaos, 0):>10}  "
                f"{fmt_value(b.per_hour(b.divine)):>9}  {fmt_value(b.per_hour(b.chaos), 0):>9}  "
                f"{b.unknown:>6}  {b.skipped:>4}")
            if b.name:
                lines.append(f"      이름: {b.name}")
            died = sum(1 for r in b.counted if r.died)
            if died:
                lines.append(f"      사망한 판 {died}개가 들어 있습니다.")
            if b.unanalyzed:
                lines.append(f"      분석 전 판 {b.unanalyzed}개 제외(시간·가치에 넣지 않음. 분석되면 들어감)")
            if b.excluded:
                lines.append(f"      캡처에서 {excluded_text(b.excluded)} (보상도 모름 칸도 아님)")
            for t in b.tablets:
                lines.append(f"      서판: {tablet_line(t)}")
            for r in b.runs:
                if r.waystone:
                    lines.append(f"      경로석: {r.area} {waystone_label(r.waystone)}")
        groups = combos(batches)
        if groups:
            lines.append("")
            lines.append("  서판 조합별 비교")
            for c in groups:
                lines.append(f"    {c.label} · 묶음 {len(c.batches)} · 판 {c.runs} · {fmt_time(c.seconds)}"
                             f" · {fmt_value(c.per_hour(c.divine))} div/시간 · {fmt_value(c.per_hour(c.chaos), 0)} c/시간"
                             + (f" · 분석 전 판 {c.unanalyzed}개 제외" if c.unanalyzed else ""))
        lines.append("")
    return "\n".join(lines)
