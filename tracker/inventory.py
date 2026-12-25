"""인벤토리 스크린샷 한 장에서 칸마다 아이템, 개수, 등급 표시를 읽는다.

아이콘은 vision, 글자는 marks가 읽는다. 같은 아이콘을 쓰는 아이템이 여럿이면(등급 화폐,
레벨별 미가공 젬) 오른쪽 아래 표시를 읽어 그중 하나를 고른다.
결과에서 아이콘을 모르는 칸, 아이콘은 알지만 개수를 모르는 칸, 등급을 몰라 아이템을 못 고른 칸이
각각 구분된다.
"""
from dataclasses import dataclass, field
from typing import Optional

from . import large, marks_files, multicell, paths, remember, vet, vision
from .marks import MarkReader, pick_item

READ = "exact"      # captures.judged에 남긴다: 또렷한 글자를 픽셀 그대로 겹쳐 읽는 방법(marks._Line.placed_exact)까지 써서 읽었다. 없는 캡처의 모름 칸은 한 번 다시 읽는다(analysis.reread)


@dataclass
class Cell:
    row: int                    # 읽을 영역의 첫 칸부터 센 행과 열(0부터)
    col: int
    match: vision.Match         # 아이콘. match.key가 None이면 아이콘을 모른다
    count: Optional[int]        # 묶음 개수. None이면 개수를 모른다
    mark: Optional[str]         # 오른쪽 아래 표시('' 없음). 읽지 못했거나 읽을 필요가 없었으면 None
    candidates: list            # 아이콘이 같은 아이템들. 아이콘을 모르면 빈 목록
    item: Optional[dict]        # 고른 아이템. 아이콘이나 표시를 몰라 고르지 못했으면 None
    excluded: Optional[dict] = None     # 보상에서 뺄 아이템(경로석·서판·주얼)으로 알아봤으면 그것({"kind", "ko", ...}).
                                        # 여러 칸짜리면 "rows", "cols"도 있고 (row, col)은 첫 칸이다
    rows: int = 1               # 여러 칸짜리 시세 아이템(multicell)이 차지한 크기. (row, col)은 첫 칸이다
    cols: int = 1
    remembered: Optional[int] = None    # 사용자가 전에 답한 그림(remember.py)이라 그 답을 쓴 칸이면 answers.id

    @property
    def needs_mark(self):
        return len(self.candidates) > 1


class NotReady(Exception):
    """아이템 데이터가 없다."""


@dataclass
class Recognizer:
    """한 칸 크기에 맞춰 불러 둔 인식 도구들."""
    matcher: vision.Matcher
    reader: object          # marks.MarkReader
    names: dict             # {아이콘 키: [아이템]}
    rules: dict             # config의 item_marks
    empty_below: float
    excluded: dict = field(default_factory=dict)    # {아이콘 키: 뺄 아이템}. 비었으면 빼지 않는다
    large: Optional[dict] = None    # config의 large_items. None이면 여러 칸짜리를 찾지 않는다
    multi: Optional[multicell.MultiMatcher] = None      # 여러 칸짜리 시세 아이콘. None이면 덩어리를 모두 장비로 본다
    count_layout: object = None     # 기준 모양에 없는 숫자가 있을 때만: 개수 자리의 배치(marks_learn.LineLayout)
    vet: Optional[dict] = None      # 대조 결과를 따지는 기준(vet.params). None이면 따지지 않는다
    memory: Optional[remember.Memory] = None    # 사용자가 답한 그림들. None이면 쓰지 않는다

    @property
    def judged(self):
        """이 도구로 읽으면 가려 보는 뺄 종류들과 글자를 읽은 방법(captures.judged)."""
        return ({v["kind"] for v in self.excluded.values()} | (large.judged(self.large) if self.large is not None else set())
                | ({multicell.KIND} if self.multi is not None and self.large is not None else set())
                | ({vet.KIND, vet.DOUBT} if self.vet is not None else set())
                | ({READ} if isinstance(self.reader, MarkReader) else set()))

    def read(self, rows, grid, named=()):
        """named: 사용자가 아이템을 정한 칸들 {(행, 열)}. 이 칸이 든 여러 칸짜리는 만들지 않는다."""
        return read_inventory(rows, grid, self.matcher, self.reader, self.names, self.rules, self.empty_below,
                              self.excluded, self.large, named, self.multi, self.vet, self.memory)


# 글자 기준 모양 파일(assets/marks-53px.json)은 게임 화면에서 뽑은 것이라 실행 파일에 넣지 않는다(docs/decisions.md
# 2026-12-09, docs/distribution.md). 각 PC에서 통계 화면의 [숫자 알려 주기]로 만든다(marks_learn.py). 그 칸 크기의 것이
# 없으면 분석을 미룬다(캡처는 그대로 둔다). 사용자가 그 칸 크기를 '모양 없이 분석'으로 골랐으면 개수·등급은 모름으로
# 두고 아이콘만 알아본다(marks.NoGlyphs, 사용자 결정 2026-12-11). 어디서 읽는지는 marks_files.for_cell
MARKS_MISSING = ("칸 {cell}px의 개수·등급 표시를 읽을 글자 기준 모양이 아직 없어 캡처 분석을 미룹니다(캡처는 그대로 남습니다). "
                 "통계 화면의 [숫자 알려 주기]에서 캡처에 보이는 숫자를 알려 주거나, 그 화면의 [자세히]에서 '모양 없이 분석'을 고르세요")
MARKS_WITHOUT = ("칸 {cell}px은 숫자를 읽지 않고 분석합니다(고른 설정): 아이템 종류는 알아보고 개수·등급 표시는 '모름'으로 둡니다. "
                 "개수는 통계 화면의 [정리할 것]에서 적을 수 있습니다")


def marks_file(cfg, root, cell):
    """칸 크기 cell에 쓸 기준 모양 파일. 없으면 None."""
    return marks_files.for_cell(cfg, root, cell)[0]


def _icon_data(grid, log):
    """(GameData, 칸 크기 grid.cell의 아이콘 서명). 저장된 서명이 칸 크기와 다르면 다시 계산한다."""
    from .gamedata import GameData

    data = GameData(paths.path("gamedata"))
    if not data.exists():
        raise NotReady("아이템 데이터가 아직 없습니다. 오버레이를 켠 watch가 자동으로 받습니다.")
    sigs = data.signatures(grid.cell)
    if sigs is None:
        log(f"칸 크기({grid.cell}px)가 저장된 아이콘 서명과 달라 다시 계산합니다.")
        data.build_signatures(grid.pitch, log)
        sigs = data.signatures(grid.cell)
    return data, sigs


def _matcher(cfg, data, sigs):
    many = load_multi(cfg, data)
    if many:        # 여러 칸짜리 아이콘은 한 칸과 견주지 않는다
        sigs = {k: v for k, v in sigs.items() if k not in many.icons}
    excluded = {k: v for k, v in data.excluded().items() if k in sigs}
    m = cfg["match"]
    return vision.Matcher(sigs, data.load_icon, m["max_score"], m["min_margin"], excluded), excluded


def load_multi(cfg, data):
    """여러 칸짜리 시세 아이콘의 대조 도구. 덩어리를 찾지 않는 설정이거나 그런 아이콘이 없으면 None."""
    params = large_items(cfg)
    icons = data.multi_icons({**multicell.DEFAULTS, **params}["icon_px"]) if params is not None else {}
    if not icons:
        return None
    shared = {k for k, items in data.names_by_icon().items() if k in icons and len(items) > 1}
    return multicell.MultiMatcher(icons, data.load_icon, {**params, "checked": (params.get("count") or {}).get("checked") or ()}, shared)


def load_matcher(cfg, grid, log=print):
    """아이콘만 대조할 때(지난 캡처의 모름 칸을 다시 볼 때, 글자 기준 모양이 없어도 된다): (Matcher, 뺄 아이콘)."""
    return _matcher(cfg, *_icon_data(grid, log))


def load_recognizer(cfg, root, grid, log=print):
    """칸 크기 grid.cell에 맞는 인식 도구(아이콘 대조와 글자 읽기)."""
    from .marks import MarkReader, crisp_height

    data, sigs = _icon_data(grid, log)
    marks = marks_file(cfg, root, grid.cell)
    if marks is None and grid.cell not in marks_files.without_cells(cfg):
        raise NotReady(MARKS_MISSING.format(cell=grid.cell))
    matcher, excluded = _matcher(cfg, data, sigs)
    if marks is None:
        from .marks import NoGlyphs
        reader = NoGlyphs(grid.cell)
    else:
        reader = MarkReader.load(marks, grid.cell, crisp_height(cfg, grid.cell))
    layout = None
    if reader.supported and not reader.counts_complete:
        from .marks_learn import layouts
        layout = layouts(cfg, grid.cell)["count"]
    if not reader.supported:
        log(reader.unsupported_message(grid.cell))
    return Recognizer(matcher, reader, data.names_by_icon(), cfg["item_marks"],
                      cfg["match"]["empty_below"], excluded, large=large_items(cfg), multi=load_multi(cfg, data), count_layout=layout,
                      vet=vet.params(cfg))


def large_items(cfg):
    """설정 large_items에 개수 숫자의 자리(marks_learn.layout)를 더한 것. 껐으면 None."""
    p = cfg.get("large_items") or {}
    if not p.get("enabled", True):
        return None
    learn = cfg.get("marks_learn") or {}
    layout = learn.get("layout")
    return {**p, "count": {"cell": layout["cell"], "checked": learn.get("checked_cells"), **layout["count"]}} if layout else p


def excluded_cells(cells):
    """보상에서 뺀 칸 [[행, 열, 종류]](captures.excluded에 저장할 모양). 여러 칸짜리는 [행, 열, "large", 행 수, 열 수]."""
    return [[c.row, c.col, c.excluded["kind"], *(c.excluded[k] for k in ("rows", "cols") if k in c.excluded)]
            for c in cells if c.excluded]


def to_records(cells, names_by_icon, excluded=None):
    """저장할 칸 목록. 보상에서 뺀 칸(excluded_cells)은 넣지 않는다. 모름 칸(아이템을 모름)에는 1순위 후보를 붙인다.
    그림은 캡처 이미지에 있으므로 칸 위치(행, 열, 옮긴 양)만 남긴다."""
    out = []
    for c in cells:
        if c.excluded:
            continue
        item = c.item
        rec = {"row": c.row, "col": c.col, "dx": c.match.shift[0], "dy": c.match.shift[1], "count": c.count,
               "item_id": item["id"] if item else None, "category": item["category"] if item else None,
               "name": item["ko"] if item else None, "guess": None}
        if c.rows * c.cols > 1:
            rec.update(rows=c.rows, cols=c.cols)
        if c.remembered:
            rec["remembered"] = c.remembered
        if item is None:
            key = c.match.key or c.match.best
            group = names_by_icon.get(key, []) if key else []
            if excluded and key in excluded:        # 뺄 아이템과 가장 비슷하지만 확실하지 않아 모름으로 둔 칸
                rec["guess"] = excluded[key]["ko"]
            elif group:
                rec["guess"] = group[0]["ko"] + (f" 외 {len(group) - 1}종" if len(group) > 1 else "")
        out.append(rec)
    return out


def read_inventory(rows, grid, matcher, reader, names_by_icon, rules, empty_below=60.0,
                   excluded=None, large_params=None, named=(), multi=None, vet_params=None, memory=None):
    """rows: 스크린샷, grid: 읽을 영역, matcher: 아이콘 대조, reader: 글자 읽기(MarkReader),
    names_by_icon: {아이콘 키: [아이템]}, rules: config의 item_marks,
    excluded: {아이콘 키: 뺄 아이템}(matcher의 excluded와 같은 키).
    large_params: 설정 large_items. 주면 여러 칸짜리 아이템(large.find)의 칸들을 Cell 하나로 묶는다.
    named: 사용자가 아이템을 정한 칸들(large.find의 named).
    multi: 여러 칸짜리 시세 아이콘(MultiMatcher). 덩어리가 그 아이템이면 빼지 않고 보상 한 줄로 둔다.
    vet_params: 대조 결과를 따지는 기준(vet). 붉은 바탕의 모르는 칸은 뺀 것으로 둔다.
    memory: 사용자가 답한 그림들(remember.Memory). 아이콘을 모르는 칸에만 쓴다."""
    cells, dropped = [], {}
    for row, col, match in vision.scan(rows, grid, matcher, empty_below):
        if excluded and match.key in excluded:      # 경로석·서판·주얼: 개수와 표시는 읽지 않는다
            cells.append(Cell(row, col, match, None, None, [], None, excluded[match.key]))
            continue
        match = vet.look(rows, grid, row, col, match, matcher, reader, vet_params)
        x0, y0 = grid.origin(col, row)
        candidates = names_by_icon.get(match.key, []) if match.key else []
        count = reader.count(rows, x0, y0)
        mark = reader.mark(rows, x0, y0) if len(candidates) > 1 else None
        item = pick_item(candidates, mark, rules, reader.mark_letters) if candidates else None
        told = memory.find(rows, x0, y0, grid.cell, match, matcher) if memory is not None and match.key is None else None
        if told and told["kind"] == remember.OUT:
            dropped[row, col] = told["id"]
        elif told:      # 그림이 같은 아이템이 여럿이면 등급 표시로 고른다. 못 읽으면 모름으로 둔다
            candidates = names_by_icon.get(memory.icons.get((told["category"], told["item_id"])), [])
            mark = reader.mark(rows, x0, y0) if len(candidates) > 1 else None
            item = (pick_item(candidates, mark, rules, reader.mark_letters) if len(candidates) > 1
                    else {"id": told["item_id"], "category": told["category"], "ko": told["name"]})
        cells.append(Cell(row, col, match, count, mark, candidates, item, remembered=told["id"] if told and item else None))

    def without_red(cells):     # 덩어리로 묶이지 않은 붉은 칸. 사용자가 정한 칸은 저장할 때 남는다(store.save_rewards)
        return [Cell(c.row, c.col, c.match, None, None, [], None, {"kind": vet.KIND, "ko": "붉은 바탕 장비"})
                if not c.excluded and not c.item and vet.unusable(rows, grid, c.row, c.col, c.match, c.count, names_by_icon, vet_params) else c for c in cells]

    def without_told(cells):    # 덩어리도 붉은 바탕도 아닌 칸 가운데 사용자가 '보상 아님'으로 답한 그림
        return [Cell(c.row, c.col, c.match, None, None, [], None, {"kind": remember.KIND, "ko": "전에 '보상 아님'으로 답한 그림"},
                     remembered=dropped[c.row, c.col]) if (c.row, c.col) in dropped and not c.excluded else c for c in cells]

    if large_params is None:
        return without_told(without_red(cells))
    known = {(c.row, c.col) for c in cells if c.match.key or c.item}      # 뺄 아이콘(경로석 등)으로 알아본 칸도 든다
    boxes, items = multicell.pick(rows, grid, large.find(rows, grid, large_params, known, named), multi,
                                  [(c.row, c.col) for c in cells if not c.match.key and not c.item], known, named)
    inside = {at for b in (*boxes, *(b for b, _ in items)) for at in large.cells_of(b)}
    found = [Cell(b.row, b.col, match, multicell.count_of(rows, grid, b, large_params.get("count")), None, names_by_icon[match.key],
                  names_by_icon[match.key][0], rows=b.rows, cols=b.cols) for b, match in items]
    return sorted(without_told(without_red([c for c in cells if (c.row, c.col) not in inside])) + found + [
        Cell(b.row, b.col, vision.Match(None, None, 999.0, 0.0), None, None, [], None,
             {"kind": large.KIND, "ko": f"장비({b.cols}x{b.rows}칸)", "rows": b.rows, "cols": b.cols}) for b in boxes],
        key=lambda c: (c.row, c.col))
