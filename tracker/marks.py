"""칸에 찍힌 글자를 읽는다: 왼쪽 위의 묶음 개수, 오른쪽 아래의 등급·레벨 표시.

게임은 이 글자를 흰 획에 검은 테두리를 둘러 아이콘 위에 그린다. 그래서 글자의 기준 모양을
'획이어야 하는 픽셀'과 '테두리(어두워야 하는) 픽셀'로 적어 두고, 칸 안의 정해진 영역에서
가장 잘 맞는 자리를 찾는다. 테두리까지 보므로 밝은 아이콘 위에서도 글자와 아이콘이 갈린다.

- 기준 모양과 영역(칸 크기 기준의 픽셀 위치)은 코드에 두지 않고 따로 둔 파일(`marks_path`)에서 읽는다.
  게임 화면에서 뽑은 것이고 1080p(칸 53픽셀)에서만 쟀다.
- 가장 잘 맞는 글자 하나를 먼저 찾고, 거기서 양옆으로 이어지는 글자를 붙여 나간다.
- 틀리게 읽느니 '모름'으로 둔다. 다음 경우는 모름이다.
  - 글자가 덜 맞거나, 다른 글자와 점수 차가 작을 때
  - 읽은 글자 옆에 글자 비슷한 것이 더 있을 때(한 글자를 놓쳤을 수 있다)
- 영역 어디에도 글자 비슷한 것이 없으면 '표시 없음'이다. 개수라면 1개다.
- 기준 모양에 숫자가 다 없거나 확인이 덜 된 것이면(careful) 읽은 것을 한 번 더 의심한다. 획이 기준 모양과 거의 그대로
  겹치고, 둘레에 설명하지 못한 글자 같은 덩어리가 없을 때만 읽는다. 없는 숫자를 닮은 숫자로 읽거나(8을 3으로)
  못 보고 지나치지(18을 1로, 8을 '표시 없음'으로) 않게.
- 등급 표시의 기준 모양(I, V, X)이 없으면 배우지 않은 규칙으로 읽는다(marks_parts.roman).
"""
import json
import re
from dataclasses import dataclass
from typing import Optional

from . import marks_parts

INK_MIN = 110       # 글자 획: 가장 어두운 채널이 이 이상(흰색~밝은 회색)
INK_SPREAD = 70     # 글자 획: 채널 사이 차이가 이 이하(색이 없음)
DARK_MAX = 60       # 글자 테두리: 가장 밝은 채널이 이 이하
CRISP_SPREAD = 4    # 또렷한 획: 채널 사이 차이가 이 이하(게임은 글자를 무채색으로 그린다. 실제 1080p 캡처에서 0~2)
CRISP_DARK = 8      # 또렷한 테두리: 가장 밝은 채널이 이 이하(실제 1080p 캡처에서 0)
CRISP_HEIGHT = 8    # 획의 높이가 이보다 낮으면(칸 40px 아래) 획이 한두 픽셀이라 테두리로 가리지 못한다. 또렷한 픽셀만으로 보지 않는다
HUE_INK_MIN = 150   # 색 있는 글자(쓸 수 없는 아이템의 빨간 표시 등): 가장 밝은 채널이 이 이상
STRICT = 0.12       # 글자 하나가 맞았다고 볼 최대 어긋남 비율
LOOSE = 0.30        # 이보다 덜 어긋나면 '글자 비슷한 것'이 있다고 본다
MARGIN = 0.08       # 다른 글자가 이만큼 더 어긋나야 그 글자로 본다
NEAR = 2            # 같은 자리를 두고 다투는 글자로 볼 거리(px)
PAIR_MIN = 4        # 점수 차가 작은 두 글자를 가를 때: 이긴 쪽 편을 드는 픽셀이 이 이상이고
PAIR_RATIO = 0.25   # 진 쪽 편을 드는 픽셀이 이긴 쪽의 이 비율 이하여야 한다
JOIN = range(-1, 4)     # 이웃한 글자 상자가 겹치는 픽셀 수(테두리를 같이 쓰거나 획이 닿는다)
LOOK = range(-4, 4)     # 더 붙은 글자가 있는지 살피는 범위. JOIN보다 넓다
CAREFUL = 0.12          # careful: 기준 모양의 획과 화면의 획이 다른 픽셀이 획의 이 비율 이하여야 한다(가장 닮은 3과 8이 0.27)
APART = 7               # careful: 53px에서 읽은 글자들 둘레 이만큼 안에 글자 같은 덩어리가 더 있으면 모름


class _Glyph:
    """기준 모양 하나. '#'는 획, '.'는 테두리, ' '는 보지 않는 픽셀."""

    def __init__(self, name, rows):
        self.name = name
        self.h = len(rows)
        self.w = max(len(r) for r in rows)
        self.ink = [sum(1 << x for x, c in enumerate(r) if c == "#") for r in rows]
        self.dark = [sum(1 << x for x, c in enumerate(r) if c == ".") for r in rows]
        self.total = sum(v.bit_count() for v in self.ink + self.dark)
        # 획이 많은 행부터 본다. 바탕은 대개 어두워 테두리 행은 아무 데서나 잘 맞으므로,
        # 획 행을 먼저 봐야 맞지 않는 자리에서 일찍 멈춘다.
        self.order = sorted(range(self.h), key=lambda r: -self.ink[r].bit_count())

    def miss(self, area, x, y, limit=1.0):
        """(x, y)에 놓았을 때 맞지 않는 픽셀의 비율. limit을 넘으면 계산을 멈추고 1을 넘는 값을 돌려준다."""
        if x < 0 or y < 0 or x + self.w > area.w or y + self.h > area.h:
            return 9.0
        cap = limit * self.total
        missed = 0
        for r in self.order:
            missed += (((self.ink[r] << x) & ~area.ink[y + r]).bit_count()
                       + ((self.dark[r] << x) & ~area.dark[y + r]).bit_count())
            if missed > cap:
                return 9.0
        return missed / self.total


class _Area:
    """칸 안의 한 영역. 행마다 획 픽셀과 테두리 픽셀을 비트로 가진다. 이미지 밖은 둘 다 아니다.
    any_hue: 색이 있는 밝은 픽셀도 획으로 본다(빨간 글자가 있는지 살필 때).
    crisp: 무채색 획과 아주 검은 테두리만 센다. 아이콘의 밝은 무늬와 어두운 그늘이 거의 다 빠진다."""

    def __init__(self, rows, x0, y0, w, h, any_hue=False, crisp=False):
        spread, black = (CRISP_SPREAD, CRISP_DARK) if crisp else (INK_SPREAD, DARK_MAX)
        self.w, self.h = w, h
        self.ink, self.dark = [], []
        height = len(rows)
        width = len(rows[0]) // 4 if rows else 0
        for y in range(y0, y0 + h):
            ink = dark = 0
            if 0 <= y < height:
                row = rows[y]
                for i in range(w):
                    x = x0 + i
                    if 0 <= x < width:
                        r, g, b = row[4 * x], row[4 * x + 1], row[4 * x + 2]
                        lo, hi = min(r, g, b), max(r, g, b)
                        if (lo >= INK_MIN and hi - lo <= spread) or (any_hue and hi >= HUE_INK_MIN):
                            ink |= 1 << i
                        elif hi <= black:
                            dark |= 1 << i
            self.ink.append(ink)
            self.dark.append(dark)

    def pixels(self):
        """(획, 테두리) 픽셀의 (x, y) 집합."""
        return tuple({(x, y) for y, bits in enumerate(line) for x in range(self.w) if bits >> x & 1}
                     for line in (self.ink, self.dark))


def checked(cells, cell):
    """실제 게임 화면으로 확인한 칸 크기들 cells(설정 marks_learn.checked_cells)에 드는지. 1픽셀까지는 같다고 본다."""
    return any(abs(cell - c) <= 1 for c in cells or ())


def crisp_height(cfg, cell):
    """칸 크기 cell에서 또렷한 픽셀만 볼 때의 개수 획 높이(px). 문턱(CRISP_*)을 실제 화면으로 재지 않은 칸 크기면 None이고,
    그때는 또렷한 픽셀로 의심을 줄이지 않는다."""
    learn = cfg.get("marks_learn") or {}
    layout = learn.get("layout")
    if not layout or not checked(learn.get("checked_cells"), cell):
        return None
    return layout["count"]["ink_height"] * cell / layout["cell"]


def crisp_area(rows, x0, y0, w, h, height):
    """또렷한 픽셀만 본 영역. 여기서 온전한 글자(획의 높이 height쯤)가 그렇게 보이지 않으면 None:
    글자가 없거나, 화면이 흐리거나 색이 바뀌어 또렷한 픽셀만으로는 글자를 가릴 수 없는 PC다."""
    if height is None or height < CRISP_HEIGHT:
        return None
    area = _Area(rows, x0, y0, w, h, crisp=True)
    return area if marks_parts.crisp(*area.pixels(), w, h, height) else None


UNKNOWN = None      # 읽지 못함


@dataclass(frozen=True)
class _Placed:
    miss: float
    glyph: _Glyph
    x: int
    y: int


def _rows_at(p, y):
    """놓인 글자 p의 (획, 테두리) 비트 중 영역의 y행에 걸치는 것."""
    r = y - p.y
    if 0 <= r < p.glyph.h:
        return p.glyph.ink[r] << p.x, p.glyph.dark[r] << p.x
    return 0, 0


def _wins(area, a, b):
    """비슷하게 맞은 두 글자 a, b를 둘이 다르게 말하는 픽셀만으로 가른다. a가 확실히 이기면 True.

    3과 8처럼 대부분이 같은 글자는 전체 어긋남 비율로는 차이가 작다. 한쪽은 획, 다른 쪽은
    테두리라고 하는 픽셀만 보면 화면이 어느 쪽인지 뚜렷하다.
    """
    for_a = for_b = 0
    for y in range(min(a.y, b.y), max(a.y + a.glyph.h, b.y + b.glyph.h)):
        a_ink, a_dark = _rows_at(a, y)
        b_ink, b_dark = _rows_at(b, y)
        ink, dark = area.ink[y], area.dark[y]
        for_a += ((a_ink & b_dark & ink) | (a_dark & b_ink & dark)).bit_count()
        for_b += ((a_ink & b_dark & dark) | (a_dark & b_ink & ink)).bit_count()
    return for_a >= PAIR_MIN and for_b <= for_a * PAIR_RATIO


class _Line:
    """한 종류의 표시(개수 또는 등급). 영역과 글자 모양들."""

    def __init__(self, spec, scale, cell_scale=1.0, crisp=None):
        x0, y0, x1, y1 = spec["area"]
        self.x0, self.y0 = round(x0 * scale), round(y0 * scale)
        self.w, self.h = round(x1 * scale) - self.x0, round(y1 * scale) - self.y0
        self.scale = cell_scale
        self.crisp_height = crisp
        self.max_glyphs = spec["max_glyphs"]
        self.anchor = spec["anchor"]
        a, b = spec["anchor_at"]
        self.anchor_at = (round(a * scale) - self.x0, round(b * scale) - self.x0)
        self.glyphs = [_Glyph(name, rows) for name, rows in spec["glyphs"].items()]
        self.exact = [_Glyph(name, rows) for name, rows in (spec.get("exact") or {}).items()]

    def _best(self, area, spots, limit=LOOSE):
        """spots: [(x, y)]. 글자마다 limit 안에서 가장 잘 맞은 자리, 어긋남 순."""
        out = []
        for g in self.glyphs:
            best = None
            for x, y in spots(g):
                m = g.miss(area, x, y, limit if best is None else min(limit, best.miss))
                if m <= limit and (best is None or m < best.miss):
                    best = _Placed(m, g, x, y)
            if best:
                out.append(best)
        return sorted(out, key=lambda p: p.miss)

    def _decide(self, area, found):
        """가장 잘 맞은 글자를 받아들일지. (글자, 계속 읽을지) 또는 모름이면 (None, False)."""
        if not found:
            return None, True           # 글자 비슷한 것도 없다: 여기서 끝
        top = found[0]
        if top.miss > STRICT:
            return None, False          # 무언가 있지만 어느 글자인지 확실하지 않다
        for other in found[1:]:
            near = abs(other.x + other.glyph.w / 2 - top.x - top.glyph.w / 2) <= NEAR
            if near and other.miss - top.miss < MARGIN and not _wins(area, top, other):
                return None, False
        return top, True

    def _anchor_spots(self, g):
        """첫 글자(왼쪽 정렬) 또는 끝 글자(오른쪽 정렬)가 놓일 수 있는 자리."""
        a, b = self.anchor_at
        for y in range(self.h - g.h + 1):
            for edge in range(a, b + 1):
                yield (edge if self.anchor == "left" else edge - g.w), y

    def _next(self, area, line, right):
        """line의 오른쪽(또는 왼쪽)에 붙은 글자. (글자, 계속 읽을지). 확실하지 않으면 (None, False)."""
        end = line[-1] if right else line[0]

        def x_at(g, k):     # 겹침 k: 다음 글자 상자가 앞 글자 상자에 k픽셀 겹친다
            return end.x + end.glyph.w - k if right else end.x - g.w + k

        def spots(overlaps):
            return lambda g: ((x_at(g, k), end.y + dy) for k in overlaps for dy in (-1, 0, 1))

        glyph, ok = self._decide(area, self._best(area, spots(JOIN)))
        if glyph is not None or not ok:
            return glyph, ok
        # 바로 옆에는 없다. 조금 떨어진 곳에 글자 비슷한 것이 있으면 놓친 글자일 수 있으므로 모름
        apart = [k for k in LOOK if k not in JOIN]
        return None, not self._best(area, spots(apart))

    def read(self, rows, cx, cy, careful=False):
        """칸(왼쪽 위 cx, cy)에서 이 표시를 읽는다. '' 표시 없음, 문자열, 또는 UNKNOWN."""
        area = self.area(rows, cx, cy)
        line = self._placed(rows, cx, cy, area)
        if line is UNKNOWN:
            return UNKNOWN
        if careful:
            crisp = self.crisp(rows, cx, cy)
            if not self._explained(crisp or area, line, marks_parts.CRISP_TRACE if crisp else marks_parts.TRACE):
                return UNKNOWN
        return "".join(p.glyph.name for p in line)

    def area(self, rows, cx, cy, any_hue=False, crisp=False):
        return _Area(rows, cx + self.x0, cy + self.y0, self.w, self.h, any_hue, crisp)

    def crisp(self, rows, cx, cy):
        return crisp_area(rows, cx + self.x0, cy + self.y0, self.w, self.h, self.crisp_height)

    def read_exact(self, rows, cx, cy):
        line = self.placed_exact(rows, cx, cy)
        return "".join(p.glyph.name for p in line) if line else None

    def placed_exact(self, rows, cx, cy):
        """또렷한 화면에서 숫자 줄을 픽셀 그대로 겹쳐 읽는다(marks_learn.exact). 한 픽셀도 어긋나지 않을 때만 놓인 글자들을, 아니면 None(다른 방법으로 읽는다).
        게임은 같은 숫자를 늘 같은 픽셀로 그리고 검은 테두리를 두른다. 획과 테두리가 모두 맞으면, 획에 닿은 밝은 아이콘은 숫자가 아니다."""
        if not self.exact or self.crisp_height is None or self.crisp_height < CRISP_HEIGHT:
            return None
        area = self.area(rows, cx, cy, crisp=True)
        line = []
        spots = self._anchor_spots
        while True:
            hits = [_Placed(0.0, g, x, y) for g in self.exact for x, y in spots(g) if g.miss(area, x, y, 0.0) == 0]
            if not hits:
                break
            first = min(hits, key=lambda p: p.x)
            if any(p.x < first.x + first.glyph.w // 2 for p in hits if p is not first):
                return None         # 같은 자리에 둘이 맞는다
            line.append(first)
            if len(line) > self.max_glyphs:
                return None
            end = first.x + first.glyph.w

            def spots(g, end=end, y=first.y):
                return ((end - k, y + dy) for k in JOIN for dy in (-1, 0, 1))
        if not line:
            return None
        # 줄 옆에 글자일 수 있는 것이 남았으면(익히지 않은 숫자 등) 여기서 읽지 않는다. 줄의 위나 아래로 벗어난 획은 아이콘이다
        top, bottom = min(p.y for p in line), max(p.y + p.glyph.h for p in line)
        ink, dark = area.pixels()
        used = {(x, y) for p in line for y in range(p.y, p.y + p.glyph.h) for x in range(p.x, p.x + p.glyph.w)
                if p.glyph.ink[y - p.y] >> (x - p.x) & 1}
        rest = marks_parts.components({(x, y) for x, y in ink - used if top <= y < bottom}, False)
        apart = max(1, round(APART * self.scale))
        if marks_parts.anything(rest, ink, dark, area.w, area.h, self.crisp_height, line[0].x - apart,
                                line[-1].x + line[-1].glyph.w + apart, marks_parts.CRISP_TRACE):
            return None
        return line

    def _explained(self, area, line, trace=marks_parts.TRACE):
        """놓인 글자들이 영역의 글자 같은 획을 다 설명하는가. 기준 모양에 없는 숫자가 있으면 False가 된다:
        닮은 숫자로 읽었으면 획이 남거나 모자라고, 못 보고 지나쳤으면 글자 같은 덩어리가 남는다."""
        ink, dark = area.pixels()
        comps = marks_parts.components(ink, trace != marks_parts.CRISP_TRACE)
        drawn = {}
        for p in line:
            drawn[p] = {(p.x + x, p.y + y) for y, bits in enumerate(p.glyph.ink) for x in range(p.glyph.w) if bits >> x & 1}
        used = set().union(*drawn.values())
        mine = [c for c in comps if c & used]
        rest = [c for c in comps if not c & used]
        if line:
            extra = set().union(*mine) - used
            if trace == marks_parts.CRISP_TRACE:      # 숫자는 모두 같은 줄에 선다. 줄의 위나 아래로 이어진 것은 획에 닿은 아이콘이다
                top, bottom = min(p.y for p in line), max(p.y + p.glyph.h for p in line)
                extra = {(x, y) for x, y in extra if top <= y < bottom}
            for p, pixels in drawn.items():
                near = sum(1 for x, y in extra if p.x - 1 <= x <= p.x + p.glyph.w)
                if len(pixels - ink) + near > CAREFUL * len(pixels):
                    return False
            if any(not line[0].x - 1 <= x <= line[-1].x + line[-1].glyph.w for x, _ in extra):
                return False
        heights = sorted(sum(1 for bits in g.ink if bits) for g in self.glyphs)
        apart = max(1, round(APART * self.scale))
        lo = line[0].x - apart if line else min(self.anchor_at) - apart
        hi = line[-1].x + line[-1].glyph.w + apart if line else max(self.anchor_at) + apart
        return not marks_parts.anything(rest, ink, dark, area.w, area.h, heights[len(heights) // 2], lo, hi, trace)

    def _placed(self, rows, cx, cy, area):
        """읽은 글자들의 자리(왼쪽부터). 빈 목록은 표시 없음."""
        found = self._best(area, self._anchor_spots)
        if not found:
            # 흰 글자는 없다. 색 있는 글자(빨간 표시 등)가 뚜렷하면 표시 없음이 아니라 모름이다.
            # 색 있는 밝은 픽셀은 아이콘에도 흔하므로 이쪽은 확실히 맞을 때만 본다.
            colored = self.area(rows, cx, cy, any_hue=True)
            return UNKNOWN if self._best(colored, self._anchor_spots, STRICT) else []
        seed, ok = self._decide(area, found)
        if seed is None:
            return UNKNOWN
        line = [seed]
        for right in (True, False):
            while True:
                glyph, ok = self._next(area, line, right)
                if not ok:
                    return UNKNOWN
                if glyph is None:
                    break
                if right:
                    line.append(glyph)
                else:
                    line.insert(0, glyph)
                if len(line) > self.max_glyphs:
                    return UNKNOWN
        return line


@dataclass
class CellMarks:
    count: Optional[int]    # 묶음 개수. 숫자가 없으면 1, 읽지 못하면 None
    mark: Optional[str]     # 오른쪽 아래 표시('' 없음, 'II', 'XIX' 등). 읽지 못하면 None


BASE_CELL = 53      # 픽셀로 적은 여유 값들을 잰 칸 크기
MARK_HEIGHT = 10    # 그 크기에서 등급 표시 글자의 획 높이
CELL_TOLERANCE = 1  # 기준 모양의 칸 크기와 이만큼(px)까지 달라도 읽는다


class MarkReader:
    def __init__(self, profile, cell, crisp=None):
        """profile: 기준 모양 파일의 내용. cell: 지금 칸 크기(px). crisp: crisp_height의 값. None이면 또렷한 픽셀로 보지 않는다.

        기준 모양은 크기를 바꾸지 않으므로, 칸 크기가 기준과 CELL_TOLERANCE보다 많이 다르면
        (다른 해상도) 어느 글자도 맞지 않아 '표시 없음'(개수 1)으로 잘못 읽힌다. 그래서 그때는
        읽지 않고 개수와 표시를 모두 모름으로 둔다. supported가 False면 이 경우다.
        """
        self.profile_cell = profile["cell"]
        self.supported = abs(cell - profile["cell"]) <= CELL_TOLERANCE
        scale = cell / profile["cell"]
        size = cell / BASE_CELL
        self.count_line = _Line(profile["count"], scale, size, crisp)
        self.mark_line = _Line(profile["mark"], scale, size)
        # 이 PC에서 만든 기준 모양(marks_learn.py)은 숫자가 다 없을 수 있다. 없는 숫자가 든 칸을 닮은 숫자나 '표시 없음'(1개)으로
        # 읽지 않게 더 의심하며 읽는다. 숫자는 다 있어도 견본이 모자라 확인이 덜 된 것(profile["careful"])도 같다
        self.digits = {g.name for g in self.count_line.glyphs}
        self.counts_complete = self.digits >= set("0123456789")
        self.careful = not self.counts_complete or bool(profile.get("careful"))
        self.by_rule = not {g.name for g in self.mark_line.glyphs} >= set("IVX")

    @classmethod
    def load(cls, path, cell, crisp=None):
        with open(path, encoding="utf-8") as f:
            return cls(json.load(f), cell, crisp)

    def unsupported_message(self, cell):
        return (f"칸 크기 {cell}px에 맞는 글자 기준 모양이 없습니다(기준은 {self.profile_cell}px). "
                f"이 해상도에서는 개수와 등급 표시를 읽지 않고 '모름'으로 둡니다.")

    def count(self, rows, x0, y0):
        if not self.supported or not self.digits:
            return None
        text = self.count_line.read_exact(rows, x0, y0) or self.count_line.read(rows, x0, y0, self.careful)
        if text is UNKNOWN:
            return None
        if text == "":
            return 1
        if not text.isdigit() or text[0] == "0":
            return None
        return int(text)

    def count_box(self, rows, x0, y0):
        """그대로 겹쳐 읽은 숫자 줄의 (오른쪽 끝, 아래 끝)(칸 기준 px, 테두리까지). 그렇게 읽지 못했으면 None."""
        line = self.count_line.placed_exact(rows, x0, y0) if self.supported else None
        return line and (self.count_line.x0 + line[-1].x + line[-1].glyph.w, self.count_line.y0 + max(p.y + p.glyph.h for p in line))

    def mark(self, rows, x0, y0):
        if not self.supported:
            return UNKNOWN
        if not self.by_rule:
            return self.mark_line.read(rows, x0, y0)
        line = self.mark_line
        height = MARK_HEIGHT * line.scale
        # 표시 자체가 또렷한 픽셀만으로 온전한 글자로 보이면 그것부터 읽는다(미가공 젬에는 개수가 없다). 글자를 다 읽었을 때만 쓴다
        if self.count_line.crisp_height is not None and crisp_area(rows, x0 + line.x0, y0 + line.y0, line.w, line.h, height):
            sharp = line.area(rows, x0, y0, crisp=True)
            text = marks_parts.roman(*sharp.pixels(), sharp.w, sharp.h, height, line.anchor_at, line.scale, marks_parts.CRISP_TRACE)
            if text and from_roman(text) is not None:
                return text
        # 이 칸의 개수가 또렷한 픽셀만으로 보이면 등급 표시도 그렇게 본다: 밝은 아이콘의 무늬를 표시로 의심하지 않는다
        crisp = bool(self.count_line.crisp(rows, x0, y0))
        area = line.area(rows, x0, y0, crisp=crisp)
        args = area.w, area.h, height, line.anchor_at, line.scale
        text = marks_parts.roman(*area.pixels(), *args, marks_parts.CRISP_TRACE if crisp else marks_parts.TRACE)
        if text == "":      # 흰 글자는 없다. 색 있는 글자(빨간 표시 등)로 읽히면 표시 없음이 아니라 모름이다
            text = UNKNOWN if marks_parts.roman(*line.area(rows, x0, y0, any_hue=True).pixels(), *args) else ""
        return text if not text or from_roman(text) is not None else UNKNOWN

    def read(self, rows, x0, y0, need_mark=True):
        return CellMarks(self.count(rows, x0, y0), self.mark(rows, x0, y0) if need_mark else None)

    @property
    def mark_letters(self):
        return set("IVX") if self.by_rule else {g.name for g in self.mark_line.glyphs}


class NoGlyphs:
    """그 칸 크기의 글자 기준 모양이 없는데 사용자가 '모양 없이 분석'을 고른 때(docs/decisions.md 2026-12-11).
    개수와 등급 표시를 하나도 읽지 않고 모두 모름으로 둔다. 칸 크기가 맞지 않는 기준 모양(supported가 False)과 같다:
    아이콘으로 아이템은 고르고, 등급을 가려야 하는 아이템은 pick_item이 모름으로 둔다. '표시 없음 = 1개'로 읽는 일이 없다."""
    supported = False
    counts_complete = False
    mark_letters = frozenset()

    def __init__(self, cell):
        self.cell = cell

    def unsupported_message(self, cell):
        return (f"칸 {cell}px의 숫자를 익히지 않아 숫자를 읽지 않고 분석합니다(사용자가 고름). "
                "아이템 종류는 알아보고 개수와 등급 표시는 '모름'으로 둡니다.")

    def count(self, rows, x0, y0):
        return None

    def mark(self, rows, x0, y0):
        return UNKNOWN

    def read(self, rows, x0, y0, need_mark=True):
        return CellMarks(None, UNKNOWN if need_mark else None)


# ---- 표시로 같은 아이콘을 쓰는 아이템 중 하나 고르기

ROMAN = (("X", 10), ("IX", 9), ("V", 5), ("IV", 4), ("I", 1))


def to_roman(n):
    out = ""
    for letters, value in ROMAN:
        while n >= value:
            out += letters
            n -= value
    return out


def from_roman(text):
    """로마 숫자를 정수로. 올바른 표기가 아니면 None."""
    if not text or any(c not in "IVX" for c in text):
        return None
    total, i = 0, 0
    while i < len(text):
        for letters, value in ROMAN:
            if text.startswith(letters, i):
                total += value
                i += len(letters)
                break
    return total if to_roman(total) == text else None


def pick_item(items, mark, rules, readable="IVX"):
    """같은 아이콘을 쓰는 items 중 표시 mark에 맞는 하나. 정할 수 없으면 None.

    rules(config의 item_marks):
    - level_pattern: 영어 이름에서 레벨을 꺼내는 정규식. 모든 아이템이 맞으면 표시를 로마 숫자 레벨로 읽는다.
    - tiers: {표시: 영어 이름 앞말}. 표시 없음('')은 앞말 없는 아이템이다.
    readable: 기준 모양이 있는 로마 숫자 글자. 없는 글자(예: V)가 들어간 레벨은 읽은 것이
              그 일부일 수 있으므로(XV를 X로) 그런 레벨과 헷갈릴 수 있는 표시는 모름으로 둔다.
    """
    if len(items) == 1:
        return items[0]
    if mark is None:
        return None
    pattern = re.compile(rules["level_pattern"])
    levels = {}
    for item in items:
        found = pattern.search(item["en"])
        if found is None:
            levels = None
            break
        levels[int(found.group(1))] = item
    if levels is not None:
        level = from_roman(mark)
        if level is None or level not in levels:
            return None
        hidden = [to_roman(n) for n in levels if set(to_roman(n)) - set(readable)]
        if any(mark in numeral and mark != numeral for numeral in hidden):
            return None
        return levels[level]
    prefixes = rules["tiers"]
    if mark not in prefixes:
        return None
    named = [p for p in prefixes.values() if p]

    def tier_of(item):
        hits = [p for p in named if item["en"].startswith(p)]
        return hits[0] if len(hits) == 1 else ("" if not hits else None)

    chosen = [item for item in items if tier_of(item) == prefixes[mark]]
    return chosen[0] if len(chosen) == 1 else None
