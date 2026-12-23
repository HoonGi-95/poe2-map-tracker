"""글자 기준 모양을 이 PC의 캡처로 만든다(사용자 결정 2026-12-09, 2026-12-11. docs/recognition.md "기준 모양 만들기").

개수 숫자(0~9)와 등급 표시(I, V, X)의 기준 모양(marks.py가 읽는 파일)은 게임 화면에서 뽑은 것이라 실행 파일에 넣지
않는다. 대신 사용자가 이미 찍어 둔 보상 캡처의 칸에 "이 칸의 숫자는 34"라고 답하면, 그 칸에서 글자를 잘라 기준 모양을
만든다. 화면을 새로 읽지 않고, 캡처 파일만 읽는다.

자르기(칸 하나, 표시 한 줄)
- 영역(area) 안에서 흰 획 픽셀(marks.INK_*)을 8방향으로 이은 덩어리를 찾는다. 덩어리 둘레의 픽셀이 검은 테두리
  (marks.DARK_MAX)인 비율이 OUTLINE_MIN 이상인 것만 글자 조각으로 본다(테두리 없는 흰 아이콘 조각을 거른다).
- 가로로 겹치는 조각은 한 글자의 조각으로 합친다. 높이가 글자 높이(배치 기준값)의 MIN_HEIGHT배보다 낮은 것은 뺀다.
- 기준 쪽(개수는 왼쪽, 등급은 오른쪽)에서 시작하는 조각부터 GAP 안으로 붙은 조각을 이어 한 줄로 본다. 줄 바로 옆에
  글자 같은 조각이 더 있으면(LOOK) 어디까지가 글자인지 알 수 없으므로 그 칸은 쓰지 않는다.
- 답의 글자 수보다 조각이 적으면(글자끼리 획이 닿음) 가장 넓은 조각을 끊는다. 끊는 자리는 양쪽을 잇는 획이 가장
  적고 가운데에 가까운 세로줄이다. 조각이 답보다 많으면 그 칸은 쓰지 않는다.

모으기(글자 하나)
- 잘라 낸 글자마다 획 상자에 한 픽셀 테두리를 둔 칸을 '#'(이 글자의 획), '.'(검은 테두리), 그 밖으로 적는다.
  테두리는 획에서 한 픽셀 안의 것만 본다(글자 안쪽 구멍이나 바탕의 어두운 곳을 테두리로 배우지 않게).
- 같은 글자의 여러 견본은 가장 흔한 크기의 견본에 1픽셀 안에서 맞춰 겹치고, AGREE 비율 이상이 같다고 한 픽셀만
  '#'·'.'로 둔다. 나머지는 ' '(보지 않음). 아이콘 바탕 때문에 견본마다 다른 픽셀이 빠진다.

만든 뒤에는 답한 칸을 새 기준 모양으로 다시 읽어 답과 견준다(check). 틀리게 읽은 칸이 있으면 저장하지 않는다
(틀리게 기록하느니 모름).
"""
import json
import math
import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field

from . import marks

OUTLINE_MIN = 0.35      # 글자 조각으로 볼 최소 테두리 비율(기준 모양 53px에서 0.47~0.91)
MIN_HEIGHT = 0.55       # 글자 높이(배치 기준값) 대비 이보다 낮은 조각은 글자가 아니다
MAX_HEIGHT = 1.45       # 이보다 높은 것도 글자가 아니다(아이콘의 흰 테두리 등)
GAP = 3                 # 53px에서 이웃 글자의 획 사이 빈 칸(px)이 이 이하면 한 줄
LOOK = 7                # 53px에서 줄 끝에서 이만큼 안에 글자 같은 조각이 더 있으면 그 칸은 쓰지 않는다
ANCHOR_SLACK = 2        # 53px에서 기준 쪽 시작 자리의 여유(px)
GLYPH_HEIGHT = (0.75, 1.2)  # 견본 하나의 획 높이: 글자 높이(배치 기준값)의 이 범위 밖이면 쓰지 않는다
GLYPH_WIDTH_MAX = 1.0       # 견본 하나의 획 너비: 글자 높이의 이 배보다 넓으면 쓰지 않는다(둘이 붙었거나 아이콘)
MIN_INK = 0.12              # 견본 하나의 획 픽셀 수: 글자 높이 제곱의 이 배보다 적으면 조각이다(53px 원본은 0.15~0.31)
TWIN = 0.88                 # 서로 다른 두 글자의 기준 모양이 이만큼 겹치면 답이 틀렸을 수 있다(53px 원본의 최대는 3·8의 0.74)
OUTLIER = 0.6               # 견본이 셋 이상일 때, 다른 견본들과 획이 이 비율보다 덜 겹치는 견본은 뺀다
AGREE = 0.6           # 견본 중 이 비율 이상이 획이라고 한 픽셀만 기준 모양의 획('#')으로 둔다
AGREE_DARK = 0.8        # 테두리('.')는 더 엄하게: 어두운 바탕 위의 견본에서는 바탕도 어둡게 보이기 때문이다
DIGITS = "0123456789"
ROMAN = "IVX"


def _scaled(v, scale):
    return max(1, round(v * scale))


@dataclass
class LineLayout:
    """한 줄(개수 또는 등급)의 배치. 값은 칸 cell 크기 기준 픽셀."""
    name: str
    area: tuple             # (x0, y0, x1, y1)
    anchor: str             # "left" | "right"
    anchor_at: tuple        # 기준 쪽 글자 상자 끝이 놓일 수 있는 범위(칸 기준 x)
    max_glyphs: int
    letters: str
    ink_height: int         # 글자 획의 높이(대략)
    scale: float

    @classmethod
    def from_config(cls, name, spec, base_cell, cell):
        s = cell / base_cell
        x0, y0, x1, y1 = spec["area"]
        a, b = spec["anchor_at"]
        return cls(name, (round(x0 * s), round(y0 * s), min(cell, round(x1 * s)), min(cell, round(y1 * s))),
                   spec["anchor"], (round(a * s), round(b * s)), spec["max_glyphs"], spec["letters"],
                   _scaled(spec["ink_height"], s), s)


def layouts(cfg, cell):
    """config의 marks_learn.layout(53px에서 잰 배치)을 칸 크기 cell로 옮긴 {"count": LineLayout, "mark": LineLayout}."""
    spec = cfg["marks_learn"]["layout"]
    return {k: LineLayout.from_config(k, spec[k], spec["cell"], cell) for k in ("count", "mark")}


# ---- 자르기

@dataclass
class Piece:
    """영역 안의 글자 조각(들). pixels는 영역 기준 (x, y)."""
    pixels: set
    x0: int = 0
    x1: int = 0
    y0: int = 0
    y1: int = 0

    def __post_init__(self):
        self.box()

    def box(self):
        xs = [p[0] for p in self.pixels]
        ys = [p[1] for p in self.pixels]
        self.x0, self.x1, self.y0, self.y1 = min(xs), max(xs), min(ys), max(ys)
        return self

    @property
    def height(self):
        return self.y1 - self.y0 + 1

    @property
    def width(self):
        return self.x1 - self.x0 + 1


class AreaBits:
    """영역 하나의 획·테두리 픽셀(marks._Area와 같은 판정)."""

    def __init__(self, rows, x0, y0, w, h):
        a = marks._Area(rows, x0, y0, w, h)
        self.w, self.h = w, h
        self.ink = {(x, y) for y in range(h) for x in range(w) if a.ink[y] >> x & 1}
        self.dark = {(x, y) for y in range(h) for x in range(w) if a.dark[y] >> x & 1}


def _components(ink):
    out, seen = [], set()
    for p in sorted(ink):
        if p in seen:
            continue
        seen.add(p)
        stack, comp = [p], {p}
        while stack:
            x, y = stack.pop()
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    q = (x + dx, y + dy)
                    if q in ink and q not in seen:
                        seen.add(q)
                        comp.add(q)
                        stack.append(q)
        out.append(comp)
    return out


def _outline(bits, pixels):
    """조각 둘레(4방향 이웃 중 획이 아닌 픽셀) 중 검은 테두리의 비율. 영역 밖은 세지 않는다."""
    ring = {(x + dx, y + dy) for x, y in pixels for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))}
    ring = {(x, y) for x, y in ring - bits.ink if 0 <= x < bits.w and 0 <= y < bits.h}
    return sum(1 for p in ring if p in bits.dark) / len(ring) if ring else 0.0


def pieces(bits, layout):
    """영역 안의 글자 조각들(왼쪽부터). 가로로 겹치는 조각은 합친다."""
    comps = [c for c in _components(bits.ink) if _outline(bits, c) >= OUTLINE_MIN]
    comps = [Piece(c) for c in comps]
    comps.sort(key=lambda p: p.x0)
    merged = []
    for p in comps:
        # 가로로 겹치고 세로로 글자 높이 안에 있으면 한 글자(획이 끊긴 것)
        if merged and p.x0 <= merged[-1].x1 and max(p.y1, merged[-1].y1) - min(p.y0, merged[-1].y0) < layout.ink_height * MAX_HEIGHT:
            merged[-1] = Piece(merged[-1].pixels | p.pixels)
            continue
        merged.append(p)
    lo, hi = layout.ink_height * MIN_HEIGHT, layout.ink_height * MAX_HEIGHT
    return [p for p in merged if lo <= p.height <= hi]


@dataclass
class Found:
    """한 칸의 한 줄에서 찾은 글자 줄. units: 왼쪽부터 조각, clear: 줄 옆에 다른 글자 같은 것이 없다."""
    units: list
    clear: bool
    bits: AreaBits = field(repr=False)
    origin: tuple = (0, 0)      # 영역의 칸 기준 왼쪽 위

    @property
    def x0(self):
        return self.units[0].x0

    @property
    def x1(self):
        return self.units[-1].x1


def find_line(rows, cx, cy, layout):
    """칸(왼쪽 위 cx, cy)의 한 줄에서 기준 쪽부터 이어진 글자 조각. 없으면 None."""
    ax0, ay0, ax1, ay1 = layout.area
    bits = AreaBits(rows, cx + ax0, cy + ay0, ax1 - ax0, ay1 - ay0)
    found = pieces(bits, layout)
    if not found:
        return None
    gap, look, slack = _scaled(GAP, layout.scale), _scaled(LOOK, layout.scale), _scaled(ANCHOR_SLACK, layout.scale)
    a, b = layout.anchor_at[0] - ax0, layout.anchor_at[1] - ax0
    left = layout.anchor == "left"
    order = found if left else found[::-1]
    # 기준 쪽 글자 상자의 끝(획 상자 + 테두리 1픽셀)이 anchor_at 안에 있는 첫 조각
    edge = (lambda p: p.x0 - 1) if left else (lambda p: p.x1 + 2)
    start = next((i for i, p in enumerate(order) if a - slack <= edge(p) <= b + slack), None)
    if start is None:
        return None
    line = [order[start]]
    rest = order[start + 1:]
    while rest:
        p = rest[0]
        prev = line[-1]
        space = p.x0 - prev.x1 - 1 if left else prev.x0 - p.x1 - 1
        overlap = min(p.y1, prev.y1) - max(p.y0, prev.y0) + 1
        if space <= gap and overlap >= min(p.height, prev.height) / 2:
            line.append(p)
            rest = rest[1:]
        else:
            break
    clear = not rest or (rest[0].x0 - line[-1].x1 - 1 if left else line[-1].x0 - rest[0].x1 - 1) > look
    # 기준 쪽 앞(개수라면 줄의 왼쪽)에 글자 같은 것이 붙어 있어도 알 수 없다
    before = order[:start]
    if before:
        p = before[-1]
        clear = clear and ((line[0].x0 - p.x1 - 1) if left else (p.x0 - line[0].x1 - 1)) > look
    units = line if left else line[::-1]
    return Found(units, clear, bits, (ax0, ay0))


def _links(pixels, c):
    """세로줄 c-1과 c 사이를 잇는 획(8방향)의 수. 여기서 끊으면 끊어지는 이음의 수다."""
    return sum(1 for x, y in pixels if x == c - 1 for dy in (-1, 0, 1) if (c, y + dy) in pixels)


def _cut(piece, k, min_width):
    """글자 k개가 닿은 조각에서 맨 왼쪽 글자를 끊는다. 너비를 k로 나눈 자리 가까이에서 이음이 가장 적은 곳
    (글자 셋 이상이 닿으면 가운데를 끊으면 가운데 글자가 갈라진다). (왼쪽, 나머지) 또는 None."""
    best = None
    step = piece.width / k
    target = piece.x0 + step
    for c in range(piece.x0 + min_width, piece.x1 - min_width + 2):
        cost = _links(piece.pixels, c) + abs(c - target) / step
        if best is None or cost < best[0]:
            best = (cost, c)
    if best is None:
        return None
    c = best[1]
    left = {p for p in piece.pixels if p[0] < c}
    right = piece.pixels - left
    if not left or not right:
        return None
    return Piece(left), Piece(right)


def _cut_at(piece, width, min_width):
    """맨 왼쪽 글자의 획 너비(width)를 알 때: 그 자리 ±1 안에서 이음이 가장 적은 곳을 끊는다(더 넓게 보면
    0처럼 가운데가 빈 글자의 안쪽이 이음이 더 적어 그 안을 끊는다)."""
    best = None
    target = piece.x0 + width
    for c in range(max(piece.x0 + min_width, target - 1), min(piece.x1 - min_width + 2, target + 2)):
        cost = _links(piece.pixels, c) + abs(c - target) * 0.5
        if best is None or cost < best[0]:
            best = (cost, c)
    if best is None:
        return None
    left = {p for p in piece.pixels if p[0] < best[1]}
    right = piece.pixels - left
    if not left or not right:
        return None
    return Piece(left), Piece(right)


def _allot(units, text, widths):
    """조각마다 글자 몇 개가 닿았는지. widths(글자 -> 획 너비)를 알면 답의 글자 너비를 왼쪽부터 쌓아 맞추고,
    모르면 글자 하나당 너비가 가장 넓은 조각에 하나씩 더한다."""
    n = len(text)
    if widths and all(ch in widths for ch in text):
        counts, i = [], 0
        for k, unit in enumerate(units):
            left = len(units) - k - 1          # 뒤 조각마다 적어도 한 글자
            take, span = 1, widths[text[i]]
            while i + take < n - left and span + widths[text[i + take]] - 1 <= unit.width + 1:
                span += widths[text[i + take]] - 1     # 닿은 글자는 1픽셀쯤 겹친다
                take += 1
            counts.append(take)
            i += take
        if i == n:
            return counts
    counts = [1] * len(units)
    while sum(counts) < n:
        i = max(range(len(units)), key=lambda j: units[j].width / units[j].height / counts[j])
        counts[i] += 1
    return counts


def split(found, n, layout, text=None, widths=None):
    """찾은 줄을 글자 n개로 나눈다. [Piece] 또는 None(나눌 수 없음).
    먼저 조각마다 글자 몇 개가 닿았는지 정하고, 여러 글자인 조각을 왼쪽부터 끊는다. widths(다른 칸에서 떨어져
    보인 글자의 획 너비)를 알면 그 너비 자리에서, 모르면 너비를 글자 수로 나눈 자리 가까이에서 끊는다."""
    units = list(found.units)
    if len(units) > n:
        return None
    min_width = max(1, round(layout.ink_height * 0.15))
    counts = _allot(units, text, widths) if text else _allot(units, "?" * n, None)
    out, i = [], 0
    for unit, k in zip(units, counts):
        while k > 1:
            ch = text[i] if text else None
            got = (_cut_at(unit, widths[ch], min_width) if widths and ch in widths
                   else _cut(unit, k, min_width))
            if got is None:
                return None
            out.append(got[0])
            unit, k, i = got[1], k - 1, i + 1
        out.append(unit)
        i += 1
    return out


def sample(found, piece):
    """잘라 낸 글자 하나의 견본: 획 상자 + 테두리 1픽셀 칸의 행들. 1 획, 2 테두리, 0 그 밖.
    (견본, 칸 기준 상자 왼쪽 위 x, y)"""
    bits = found.bits
    x0, y0 = piece.x0 - 1, piece.y0 - 1
    w, h = piece.width + 2, piece.height + 2
    near = {(x + dx, y + dy) for x, y in piece.pixels for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
    grid = []
    for y in range(y0, y0 + h):
        row = []
        for x in range(x0, x0 + w):
            if (x, y) in piece.pixels:
                row.append(1)
            elif (x, y) in bits.dark and (x, y) in near:
                row.append(2)
            else:
                row.append(0)
        grid.append(row)
    return grid, found.origin[0] + x0, found.origin[1] + y0


# ---- 모으기

def _shifted_score(ref, s, dx, dy):
    """ref 위에 s를 (dx, dy)만큼 옮겨 놓았을 때 획이 겹치는 수."""
    score = 0
    for y, row in enumerate(s):
        ry = y + dy
        if not 0 <= ry < len(ref):
            continue
        for x, v in enumerate(row):
            rx = x + dx
            if v == 1 and 0 <= rx < len(ref[0]) and ref[ry][rx] == 1:
                score += 1
    return score


def _ink_count(s):
    return sum(row.count(1) for row in s)


def _align(ref, s):
    """s를 ref에 맞출 옮김 (dx, dy)와 그때 획이 겹치는 비율(합집합 대비)."""
    dx, dy = max(((dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)),
                 key=lambda d: (_shifted_score(ref, s, *d), -abs(d[0]) - abs(d[1])))
    both = _shifted_score(ref, s, dx, dy)
    return dx, dy, both / max(1, _ink_count(ref) + _ink_count(s) - both)


def merge(samples):
    """같은 글자의 견본들을 기준 모양 하나로. samples: [(견본, 끊어 나눈 것인지)].
    (행 문자열 목록, 쓴 견본 수, 견본끼리 어긋나는지). 끊지 않은 견본이 있으면 그것만 쓴다.
    어긋남: 견본 둘이 서로 많이 다르거나(어느 쪽이 맞는지 모른다), 셋 이상 중 기준 견본과 맞는 것이 반이 안 된다."""
    whole = [s for s, was_split in samples if not was_split]
    pool = whole or [s for s, _ in samples]
    sizes = Counter((len(s[0]), len(s)) for s in pool)
    (w, h), _ = sizes.most_common(1)[0]
    near = [s for s in pool if abs(len(s[0]) - w) <= 1 and abs(len(s) - h) <= 1]   # 크기가 많이 다른 것은 자르기가 어긋남
    # 기준 견본: 크기가 가장 흔한 견본 중 다른 견본들과 가장 잘 겹치는 것
    same = [s for s in near if (len(s[0]), len(s)) == (w, h)]
    ref = max(same, key=lambda r: sum(_align(r, s)[2] for s in near))
    used, apart = [], 0
    for s in near:
        dx, dy, iou = _align(ref, s)
        if iou < OUTLIER:
            apart += 1
            if len(near) >= 3:
                continue        # 다른 견본과 많이 다르다(아이콘이 붙었거나 답이 틀렸을 수 있다)
        used.append((s, dx, dy))
    conflict = (len(near) == 2 and apart > 0) or (len(near) >= 3 and len(used) * 2 <= len(near))
    n = len(used)
    need = max(1, math.ceil(n * AGREE - 1e-9))
    need_dark = max(1, math.ceil(n * AGREE_DARK - 1e-9))
    ink = [[0] * w for _ in range(h)]
    dark = [[0] * w for _ in range(h)]
    for s, dx, dy in used:
        for y, row in enumerate(s):
            for x, v in enumerate(row):
                rx, ry = x + dx, y + dy
                if 0 <= rx < w and 0 <= ry < h:
                    if v == 1:
                        ink[ry][rx] += 1
                    elif v == 2:
                        dark[ry][rx] += 1
    out = []
    for y in range(h):
        line = ""
        for x in range(w):
            line += "#" if ink[y][x] >= need else "." if dark[y][x] >= need_dark else " "
        out.append(line)
    return out, n, conflict


# ---- 칸 하나에 답한 것에서 견본 뽑기

@dataclass
class Cut:
    """칸 하나의 한 줄을 답에 맞춰 자른 결과. samples: [(글자, 견본, 상자 x, 상자 y)]. why: 못 쓴 까닭."""
    text: str
    samples: list
    why: str = ""
    split: bool = False     # 닿은 글자를 끊어 나눴다(끊은 자리가 1픽셀 어긋날 수 있어 끊지 않은 견본을 먼저 쓴다)


def cut_cell(rows, cx, cy, layout, text, widths=None):
    """답 text(예: "34", "XVII", 표시 없음은 "")에 맞춰 칸의 글자를 자른다.
    widths: 글자 -> 획 너비(닿은 글자를 끊을 자리. glyph_widths로 다른 칸에서 얻는다)."""
    if text == "":
        return Cut(text, [])
    bad = [c for c in text if c not in layout.letters]
    if bad:
        return Cut(text, [], f"{''.join(bad)}는 이 줄의 글자가 아닙니다")
    if len(text) > layout.max_glyphs:
        return Cut(text, [], f"{layout.max_glyphs}글자보다 깁니다")
    found = find_line(rows, cx, cy, layout)
    if found is None:
        return Cut(text, [], "글자를 찾지 못했습니다")
    if not found.clear:
        return Cut(text, [], "글자 옆에 글자 같은 것이 더 있어 어디까지인지 모릅니다")
    parts = split(found, len(text), layout, text, widths)
    if parts is None:
        return Cut(text, [], f"글자 {len(found.units)}개로 보여 답({len(text)}글자)과 맞추지 못했습니다")
    lo, hi = layout.ink_height * GLYPH_HEIGHT[0], layout.ink_height * GLYPH_HEIGHT[1]
    for p in parts:
        if (not lo <= p.height <= hi or p.width > layout.ink_height * GLYPH_WIDTH_MAX
                or len(p.pixels) < MIN_INK * layout.ink_height ** 2):
            return Cut(text, [], "글자 크기가 맞지 않습니다(아이콘이 붙었거나 글자가 가려졌을 수 있습니다)")
    out = []
    for ch, p in zip(text, parts):
        grid, x, y = sample(found, p)
        out.append((ch, grid, x, y))
    return Cut(text, out, split=len(found.units) < len(text))


def glyph_widths(cuts, known=None):
    """닿지 않고 떨어져 보인 견본들에서 글자별 획 너비(가장 흔한 값). cuts: [Cut].
    known(이미 아는 너비)을 주면 닿은 칸도 쓴다: 끊은 글자(각 조각의 마지막 글자 말고)의 너비를 모두 알고 끊었으면
    남은 글자의 너비도 믿을 만하다(0은 늘 다른 숫자 뒤에 오므로 닿는 글꼴이면 떨어져 보이는 일이 없다)."""
    seen = {}
    for cut in cuts:
        if cut.split and not (known and all(ch in known for ch in cut.text[:-1])):
            continue
        for ch, grid, _, _ in cut.samples:
            cols = [x for row in grid for x, v in enumerate(row) if v == 1]
            if cols:
                seen.setdefault(ch, []).append(max(cols) - min(cols) + 1)
    return {ch: max(set(ws), key=ws.count) for ch, ws in seen.items()}


def cut_all(items, layout_map):
    """items: [(key, rows, cx, cy, line, text)]. 두 번 자른다: 먼저 그냥 자르고, 떨어져 보인 글자들의 너비를 얻어
    닿은 글자가 든 칸을 그 너비로 다시 자른다(글자 셋이 닿은 1000 같은 칸을 가운데서 가르지 않게).
    ({"count": [Cut], "mark": [Cut]}, [(key, line, why)])"""
    done = [(item, cut_cell(item[1], item[2], item[3], layout_map[item[4]], item[5])) for item in items]
    widths = {line: {} for line in layout_map}
    for _ in range(2):      # 둘째 바퀴: 첫 바퀴에서 아는 너비로 끊어 새로 알게 된 글자(0 등)의 너비로 한 번 더
        widths = {line: glyph_widths([c for it, c in done if it[4] == line and not c.why], widths[line] or None)
                  for line in layout_map}
        again = []
        for item, cut in done:
            key, rows, cx, cy, line, text = item
            if (cut.why or cut.split) and widths[line]:
                new = cut_cell(rows, cx, cy, layout_map[line], text, widths[line])
                if not new.why or cut.why:
                    cut = new
            again.append((item, cut))
        done = again
    cuts, bad = {line: [] for line in layout_map}, []
    for item, cut in done:
        key, rows, cx, cy, line, text = item
        if cut.why:
            bad.append((key, line, cut.why))
        else:
            cuts[line].append(cut)
    return cuts, bad


# ---- 기준 모양 만들기

def _template_shape(rows):
    pts = {(x, y) for y, r in enumerate(rows) for x, c in enumerate(r) if c == "#"}
    if not pts:
        return None
    x0, y0 = min(p[0] for p in pts), min(p[1] for p in pts)
    return (max(p[0] for p in pts) - x0 + 1, max(p[1] for p in pts) - y0 + 1,
            frozenset((x - x0, y - y0) for x, y in pts))


def build(cell, cuts, layout_map, made_at, answers=()):
    """cuts: {"count": [Cut], "mark": [Cut]}. (기준 모양 파일의 내용(dict), 문제 목록).
    문제: {"line", "letters", "why"}. why "conflict"는 한 글자의 견본끼리 어긋남, "twin"은 두 글자의 모양이 거의 같음
    (어느 쪽이든 답이 틀렸거나 아이콘이 붙은 칸이 섞였을 수 있다). 글자별 견본 수는 profile["made"]["samples"]."""
    problems = []
    profile = {
        "about": [
            "인벤토리 칸에 찍히는 글자의 기준 모양. tracker/marks.py가 읽는다.",
            f"이 PC의 보상 캡처(칸 {cell}픽셀)에서 사용자가 답한 칸으로 만들었다(tracker/marks_learn.py).",
            "'#'는 흰 획, '.'는 검은 테두리, ' '는 보지 않는 픽셀이다.",
            "area는 칸 왼쪽 위에서 잰 글자가 놓일 수 있는 영역 [x0, y0, x1, y1](칸 크기 cell 기준)이다.",
        ],
        "cell": cell,
        "made": {"at": made_at, "answers": list(answers), "samples": {}},
    }
    for name in ("count", "mark"):
        lay = layout_map[name]
        by_char = {}
        boxes, anchors = [], []      # 견본 상자(칸 기준 x0, y0, x1, y1), 기준 쪽 글자 상자의 끝
        for cut in cuts.get(name, []):
            for i, (ch, grid, x, y) in enumerate(cut.samples):
                by_char.setdefault(ch, []).append((grid, cut.split))
                boxes.append((x, y, x + len(grid[0]), y + len(grid)))
                if lay.anchor == "left" and i == 0:
                    anchors.append(x)
                if lay.anchor == "right" and i == len(cut.samples) - 1:
                    anchors.append(x + len(grid[0]))
        glyphs, counts = {}, {}
        for ch in lay.letters:
            if ch in by_char:
                glyphs[ch], counts[ch], conflict = merge(by_char[ch])
                if conflict:
                    problems.append({"line": name, "letters": ch, "why": "conflict"})
        shapes = {ch: _template_shape(rows) for ch, rows in glyphs.items()}
        for a in shapes:
            for b in shapes:
                if a < b and shapes[a] and shapes[b] and _shape_iou(shapes[a], shapes[b]) >= TWIN:
                    problems.append({"line": name, "letters": a + b, "why": "twin"})
        x0, y0, x1, y1 = lay.area
        a, b = lay.anchor_at
        if boxes:
            # 영역은 배치 기준값을 칸 크기에 옮긴 것에, 실제로 본 글자 상자가 모두 1픽셀 여유를 두고 들어가게 넓힌다.
            # 기준 쪽 끝의 범위도 본 자리의 2픽셀 둘레까지 넓힌다(읽기는 기준 모양이 영역 안에 다 들어갈 때만 맞춘다)
            x0 = max(0, min(x0, min(bx[0] for bx in boxes) - 1))
            y0 = max(0, min(y0, min(bx[1] for bx in boxes) - 1))
            x1 = min(cell, max(x1, max(bx[2] for bx in boxes) + 1))
            y1 = min(cell, max(y1, max(bx[3] for bx in boxes) + 1))
            a, b = min(a, min(anchors) - 2), max(b, max(anchors) + 2)
        profile[name] = {"area": [x0, y0, x1, y1], "anchor": lay.anchor, "anchor_at": [a, b],
                         "max_glyphs": lay.max_glyphs, "glyphs": glyphs}
        profile["made"]["samples"][name] = counts
    return profile, problems


def missing(profile_or_counts, letters):
    """아직 견본이 없는 글자들."""
    return [c for c in letters if c not in profile_or_counts]


def save(profile, path):
    """기준 모양 파일을 쓴다(쓰다 만 파일이 남지 않게 옆에 쓰고 바꾼다)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(profile, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ---- 같은 모양 묶기(답할 칸 고르기를 돕는다. 기준 모양을 만드는 데는 쓰지 않는다)

SAME_SHAPE = 0.8        # 획이 이 비율(합집합 대비) 이상 겹치면 같은 모양으로 묶는다(53px 원본에서 3과 8이 0.74)


def shape_of(piece):
    """조각의 획 모양: (너비, 높이, 상자 왼쪽 위 기준 픽셀들)."""
    return piece.width, piece.height, frozenset((x - piece.x0, y - piece.y0) for x, y in piece.pixels)


def _shape_iou(a, b):
    if abs(a[0] - b[0]) > 1 or abs(a[1] - b[1]) > 1:
        return 0.0
    pa, pb = a[2], b[2]
    best = 0
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            best = max(best, sum(1 for x, y in pb if (x + dx, y + dy) in pa))
    return best / (len(pa) + len(pb) - best)


class Shapes:
    """조각 모양을 차례로 받아 비슷한 것끼리 같은 번호를 준다(첫 모양을 대표로, 대표와만 견준다)."""

    def __init__(self):
        self.leaders = []

    def add(self, shape):
        for i, lead in enumerate(self.leaders):
            if _shape_iou(lead, shape) >= SAME_SHAPE:
                return i
        self.leaders.append(shape)
        return len(self.leaders) - 1


# ---- 캡처에서 답할 칸 찾기, 만들고 확인하기 (편집 서버가 부른다)

def _grid_of(text):
    from .analysis import grid_from
    return grid_from(json.loads(text))


def _read_capture(image_dir, image):
    from .png import read_png
    name = os.path.basename(image or "")
    if not name:
        raise OSError("이미지 이름이 없습니다")
    return read_png(os.path.join(image_dir, name))[2]


def recent_captures(db, cell=None, limit=40):
    """이미지가 있는 캡처(최근 것부터). cell을 주면 그 칸 크기의 것만. [(id, image, grid 글, taken_at)]."""
    out = []
    for cid, image, grid, taken in db.execute(
            "SELECT id, image, grid, taken_at FROM captures WHERE source IS NULL ORDER BY id DESC"):
        try:
            c = round(json.loads(grid)["pitch"])
        except (ValueError, KeyError, TypeError):
            continue
        if cell is None:
            cell = c
        if c == cell:
            out.append((cid, image, grid, taken))
            if len(out) >= limit:
                break
    return cell, out


def scan(db, image_dir, cfg, cell=None, capture_view=None, log=None):
    """답할 칸 찾기: 최근 캡처의 칸 중 개수나 등급 표시 자리에 글자가 있어 보이는 칸.
    capture_view(캡처 dict) -> 화면에 줄 캡처(이미지 주소, 크기, 격자). 응답은 docs/web-api.md "글자 모양"."""
    opts = cfg["marks_learn"]
    cell, caps = recent_captures(db, cell, opts["scan_captures"])
    out = {"cell": cell, "cells": [], "captures": {}, "scanned": 0, "unreadable": 0}
    if cell is None:
        return out
    lay = layouts(cfg, cell)
    shapes = {"count": Shapes(), "mark": Shapes()}
    for cid, image, grid_text, taken in caps:
        try:
            rows = _read_capture(image_dir, image)
            grid = _grid_of(grid_text)
        except Exception as err:        # 없거나 깨진 파일(read_png는 assert·zlib·struct 오류를 낸다)
            out["unreadable"] += 1
            if log:
                log(f"[글자 모양] 캡처 #{cid}의 이미지를 읽지 못했습니다: {err}")
            continue
        out["scanned"] += 1
        found_any = False
        for row in range(grid.rows):
            for col in range(grid.cols):
                x0, y0 = grid.origin(col, row)
                entry = {"capture_id": cid, "row": row, "col": col}
                for name in ("count", "mark"):
                    f = find_line(rows, x0, y0, lay[name])
                    entry[name] = None if f is None or not f.clear else {
                        "units": len(f.units), "shapes": [shapes[name].add(shape_of(u)) for u in f.units]}
                if entry["count"] or entry["mark"]:
                    out["cells"].append(entry)
                    found_any = True
        if found_any and capture_view:
            out["captures"][str(cid)] = capture_view({"id": cid, "taken_at": taken, "analyzed_at": None,
                                                      "unknown": None, "image": image, "grid": grid_text})
        rows = None
        if len(out["cells"]) >= opts["scan_cells"]:
            break
    return out


COUNT_ANSWER = re.compile(r"[1-9][0-9]{0,3}")
MARK_ANSWER = re.compile(r"[IVX]{1,5}")


def clean_answers(answers):
    """화면이 보낸 답을 고른다. [{capture_id, row, col, count(글 또는 None), mark(글 또는 None)}].
    잘못된 답이 있으면 ValueError."""
    out = []
    if not isinstance(answers, list) or len(answers) > 1000:
        raise ValueError("답 목록을 읽지 못했습니다.")
    for a in answers:
        if not isinstance(a, dict):
            raise ValueError("답을 읽지 못했습니다.")
        try:
            cid, row, col = int(a["capture_id"]), int(a["row"]), int(a["col"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("답의 칸 위치를 읽지 못했습니다.") from None
        count = str(a.get("count") or "").strip()
        mark = str(a.get("mark") or "").strip().upper()
        if count and not COUNT_ANSWER.fullmatch(count):
            raise ValueError(f"개수 '{count}'은(는) 1~9999의 숫자로 적어 주세요.")
        if mark and not MARK_ANSWER.fullmatch(mark):
            raise ValueError(f"등급 표시 '{mark}'은(는) I, V, X로만 적어 주세요(예: II, XVII).")
        if count or mark:
            out.append({"capture_id": cid, "row": row, "col": col, "count": count or None, "mark": mark or None})
    return out


def _open(db, image_dir, cell, ids):
    """캡처 id들의 (그림 행, 격자). {id: (rows, grid) 또는 까닭 글}. 칸 크기가 다르거나 없는 캡처는 까닭."""
    known = {cid: (image, grid) for cid, image, grid, _ in recent_captures(db, cell, 10 ** 9)[1] if cid in ids}
    out = {}
    for cid in ids:
        if cid not in known:
            out[cid] = "그 캡처가 없거나 칸 크기가 다릅니다"
            continue
        try:
            out[cid] = (_read_capture(image_dir, known[cid][0]), _grid_of(known[cid][1]))
        except Exception as err:        # 없거나 깨진 파일(read_png는 assert·zlib·struct 오류를 낸다)
            out[cid] = f"캡처 이미지를 읽지 못했습니다: {err}"
    return out


def make(db, image_dir, cfg, cell, answers, made_at, check_others=True):
    """답으로 기준 모양을 만들고 확인한다. 저장은 하지 않는다(부르는 쪽이 ok일 때 save).
    돌려주는 것(docs/web-api.md "글자 모양"): {ok, cell, profile, samples, missing, problems, unusable, answered,
    others, seconds}. ok는 숫자 0~9가 다 있고, 견본 문제가 없고, 답한 칸을 틀리게 읽지 않았을 때만 True."""
    started = time.perf_counter()
    lay = layouts(cfg, cell)
    opened = _open(db, image_dir, cell, {a["capture_id"] for a in answers})
    unusable, items = [], []
    for i, a in enumerate(answers):
        got = opened[a["capture_id"]]
        for name in ("count", "mark"):
            if not a[name]:
                continue
            if isinstance(got, str):
                unusable.append({**a, "line": name, "why": got})
                continue
            rows, grid = got
            x0, y0 = grid.origin(a["col"], a["row"])
            items.append((i, rows, x0, y0, name, a[name]))
    cuts, bad = cut_all(items, lay)
    unusable += [{**answers[i], "line": name, "why": why} for i, name, why in bad]
    profile, problems = build(cell, cuts, lay, made_at, answers)
    reader = marks.MarkReader(profile, cell)
    answered = check(reader, answers, opened)
    result = {"cell": cell, "profile": profile, "samples": profile["made"]["samples"], "problems": problems,
              "missing": {"count": missing(profile["count"]["glyphs"], DIGITS),
                          "mark": missing(profile["mark"]["glyphs"], ROMAN)},
              "unusable": unusable, "answered": answered}
    result["ok"] = not result["missing"]["count"] and not answered["wrong"] and not problems
    if result["ok"]:
        strict = is_strict(cfg, cell)
        result["crossed"] = cross_check(cell, items, answers, opened, lay, made_at, strict)
        result["ok"] = not result["crossed"]["wrong"] and not result["crossed"]["short"]
    opened = None
    if check_others and result["ok"]:
        result["others"] = read_others(db, image_dir, cfg, reader, cell, answers)
    result["seconds"] = round(time.perf_counter() - started, 2)
    return result


def is_strict(cfg, cell):
    """실제 게임 화면으로 확인한 칸 크기(marks_learn.checked_cells, 지금은 1080p의 53)에서 1픽셀 넘게 다르면 True."""
    return not any(abs(cell - c) <= 1 for c in cfg["marks_learn"].get("checked_cells", []))


def cross_check(cell, items, answers, opened, lay, made_at, strict=False):
    """답한 칸을 둘로 나눠, 한쪽만으로 만든 모양으로 다른 쪽을 읽는다(양쪽 다). 답한 칸을 그 칸으로 만든 모양으로
    읽는 것만으로는 그 칸에만 맞춘 모양을 거르지 못한다. 한쪽에 빠진 숫자가 있으면 그쪽 모양은 개수를 모름으로만
    읽으므로 틀린 것을 만들지 않는다(그때는 거르는 힘이 약할 뿐).
    strict: 양쪽 다 0~9가 있어야 한다(없으면 short). 실제 화면으로 확인한 크기(is_strict)에서 1픽셀 넘게 다른 칸은 실제 화면으로
    확인한 적이 없고, 가짜 그림을 키우고 줄인 시험에서 한쪽이 숫자가 빠져 거르지 못한 모양이 다른 칸을 틀리게
    읽었으므로 더 엄하게 본다(docs/recognition.md "기준 모양 만들기").
    {"wrong": n, "cells": [틀리게 읽은 칸], "strict", "short": 한쪽에 빠진 숫자가 있어 엄하게 볼 때 막음}"""
    wrong, short = [], False
    for part in (0, 1):
        keep = {i for i in range(len(answers)) if i % 2 == part}
        cuts, _ = cut_all([it for it in items if it[0] in keep], lay)
        profile, _ = build(cell, cuts, lay, made_at)
        reader = marks.MarkReader(profile, cell)
        short = short or (strict and not reader.counts_complete)
        others = [a for i, a in enumerate(answers) if i not in keep]
        wrong += [c for c in check(reader, others, opened)["cells"] if c["result"] == "wrong"]
    return {"wrong": len(wrong), "cells": wrong, "strict": strict, "short": short}


def check(reader, answers, opened):
    """답한 칸을 새 기준 모양으로 읽어 답과 견준다. {"cells": [...], "same", "unknown", "wrong"}."""
    cells = []
    for a in answers:
        got = opened.get(a["capture_id"])
        if not got or isinstance(got, str):
            continue
        rows, grid = got
        x0, y0 = grid.origin(a["col"], a["row"])
        read = reader.read(rows, x0, y0)
        for name, want, value in (("count", a["count"], read.count), ("mark", a["mark"], read.mark)):
            if not want:
                continue
            value = None if value is None else str(value)
            result = "unknown" if value is None else "same" if value == want else "wrong"
            cells.append({"capture_id": a["capture_id"], "row": a["row"], "col": a["col"], "line": name,
                          "answer": want, "read": value, "result": result})
    summary = Counter(c["result"] for c in cells)
    return {"cells": cells, "same": summary["same"], "unknown": summary["unknown"], "wrong": summary["wrong"]}


def read_others(db, image_dir, cfg, reader, cell, answers, limit=60):
    """답하지 않은 칸 중 개수 자리에 글자가 있어 보이는 칸을 새 기준 모양으로 읽은 것(사용자가 눈으로 확인하게).
    떨어진 글자 조각이 k개 보이는데 그보다 짧게 읽었으면(글자 하나를 못 알아봤을 수 있다) 의심으로 표시한다.
    {"cells": [{capture_id, row, col, count, doubtful}], "read", "unknown", "doubtful"}"""
    done = {(a["capture_id"], a["row"], a["col"]) for a in answers}
    lay = layouts(cfg, cell)
    out = {"cells": [], "read": 0, "unknown": 0, "doubtful": 0}
    for cid, image, grid_text, _ in recent_captures(db, cell, cfg["marks_learn"]["scan_captures"])[1]:
        try:
            rows = _read_capture(image_dir, image)
            grid = _grid_of(grid_text)
        except Exception:
            continue
        for row in range(grid.rows):
            for col in range(grid.cols):
                if (cid, row, col) in done:
                    continue
                x0, y0 = grid.origin(col, row)
                f = find_line(rows, x0, y0, lay["count"])
                if f is None or not f.clear:
                    continue
                text = reader.count_line.read(rows, x0, y0)
                count = reader.count(rows, x0, y0)
                doubtful = text is not None and len(text) < len(f.units)
                out["read" if count is not None else "unknown"] += 1
                out["doubtful"] += 1 if doubtful else 0
                if len(out["cells"]) < limit or doubtful:
                    out["cells"].append({"capture_id": cid, "row": row, "col": col, "count": count,
                                         "doubtful": doubtful})
    out["cells"].sort(key=lambda c: not c["doubtful"])
    return out


class Desk:
    """편집 서버의 [글자 모양] 화면이 부르는 일(docs/web-api.md "글자 모양"). 캡처 파일만 읽고, 쓰는 것은 데이터 폴더의
    기준 모양 파일 하나와 이 PC의 설정(settings.json)의 '모양 없이 분석' 목록(marks_files.WITHOUT)뿐이다.
    프로그램 폴더의 파일은 쓰거나 지우지 않는다. 캡처 분석은 하지 않는다(다음 stats가 한다)."""

    def __init__(self, db, cfg, root, image_dir, now, capture_view=None, log=None):
        self.db, self.cfg, self.root, self.image_dir = db, cfg, root, image_dir
        self.now, self.capture_view, self.log = now, capture_view, log
        self._scan = {}         # (칸 크기, 가장 최근 캡처 id) -> 찾은 칸. 새 캡처가 생기면 다시 찾는다

    def status(self):
        from . import marks_files
        return marks_files.status(self.db, self.cfg, self.root)

    def cells(self, cell=None):
        """답할 칸들과, 이 PC에서 만든 기준 모양이 있으면 그때의 답(다시 만들 때 채워 두려고)."""
        from . import marks_files
        cell, caps = recent_captures(self.db, cell, 1)
        key = (cell, caps[0][0] if caps else None)
        if key not in self._scan:
            started = time.perf_counter()
            got = scan(self.db, self.image_dir, self.cfg, cell, self.capture_view, self.log)
            got["seconds"] = round(time.perf_counter() - started, 2)
            self._scan = {key: got}
        out = dict(self._scan[key])
        out["answers"], out["made_at"], out["source"], out["areas"] = [], None, None, {}
        if cell is not None:
            out["areas"] = {k: list(v.area) for k, v in layouts(self.cfg, cell).items()}   # 화면이 칸을 잘라 보일 자리
            path, source = marks_files.for_cell(self.cfg, self.root, cell)
            out["source"] = source
            if source == "data":
                try:
                    with open(path, encoding="utf-8") as f:
                        made = json.load(f).get("made") or {}
                    out["answers"], out["made_at"] = made.get("answers") or [], made.get("at")
                except (OSError, ValueError, AttributeError):
                    pass
        out["letters"] = {k: v["letters"] for k, v in self.cfg["marks_learn"]["layout"].items() if k != "cell"}
        # 실제 화면으로 확인한 크기에서 1픽셀 넘게 다르면 만들 때 더 엄하게 본다(cross_check strict). 화면은 숫자마다 두 칸을 받는다
        out["strict"] = cell is not None and is_strict(self.cfg, cell)
        return out

    def make(self, cell, answers, save_ok=True):
        """만들고 확인하고, 문제가 없으면 저장한다. 화면에 줄 결과(기준 모양 글자 그림 포함, 파일 경로는 싣지 않는다)."""
        from . import marks_files
        try:
            cell = int(cell)
        except (TypeError, ValueError):
            raise ValueError("칸 크기를 읽지 못했습니다.") from None
        if not 10 <= cell <= 400:
            raise ValueError("칸 크기가 이상합니다.")
        answers = clean_answers(answers)
        if not any(a["count"] for a in answers):
            raise ValueError("개수를 적은 칸이 없습니다.")
        result = make(self.db, self.image_dir, self.cfg, cell, answers, self.now())
        profile = result.pop("profile")
        result["glyphs"] = {k: profile[k]["glyphs"] for k in ("count", "mark")}
        result["saved"] = False
        if result["ok"] and save_ok:
            save(profile, marks_files.data_file(cell))
            result["saved"] = True
            # 그 칸 크기를 '모양 없이 분석'으로 골라 두었으면 끈다: 그 뒤의 캡처는 만든 모양으로 읽는다
            result["without_off"] = self._set_without(cell, False)
            result["waiting"] = marks_files.capture_cells(self.db).get(cell, (0, 0))[1]
            if self.log:
                n = result["answered"]
                self.log(f"[글자 모양] 칸 {cell}px 기준 모양을 저장했습니다(답한 칸 {len(answers)}개, "
                         f"다시 읽어 같음 {n['same']}·모름 {n['unknown']}, {result['seconds']}초).")
        return result

    def set_without(self, cell, on):
        """그 칸 크기를 '모양 없이 분석'으로 고르거나(on) 끈다. 기준 모양이 이미 있는 칸 크기는 고를 수 없다(400).
        분석은 여기서 하지 않고 다음 stats(오버레이의 [통계])가 한다. 돌려주는 것: 상태(status)."""
        from . import marks_files
        try:
            cell = int(cell)
        except (TypeError, ValueError):
            raise ValueError("칸 크기를 읽지 못했습니다.") from None
        if not 10 <= cell <= 400:
            raise ValueError("칸 크기가 이상합니다.")
        if not isinstance(on, bool):
            raise ValueError("켤지 끌지를 읽지 못했습니다.")
        if on and marks_files.for_cell(self.cfg, self.root, cell)[0] is not None:
            raise ValueError(f"칸 {cell}px에는 글자 모양이 있어 모양 없이 분석할 까닭이 없습니다.")
        if self._set_without(cell, on) and self.log:
            self.log(f"[글자 모양] 칸 {cell}px을 모양 없이 분석{'합니다' if on else '하지 않습니다'}.")
        return marks_files.status(self.db, self.cfg, self.root)

    def _set_without(self, cell, on):
        """설정 목록에 cell을 넣거나 뺀다. 바뀌었으면 True. 이 PC의 settings.json과 이 서버의 설정(메모리) 둘 다."""
        from . import marks_files, settings
        now = sorted(marks_files.without_cells(self.cfg))
        new = sorted(set(now) | {cell}) if on else [c for c in now if c != cell]
        if new == now:
            return False
        settings.save(None, {marks_files.WITHOUT: new})
        self.cfg[marks_files.WITHOUT] = new
        return True

    def delete(self, cell):
        """이 PC에서 만든 기준 모양을 지운다. 지웠으면 True."""
        from . import marks_files
        try:
            cell = int(cell)
        except (TypeError, ValueError):
            raise ValueError("칸 크기를 읽지 못했습니다.") from None
        path = marks_files.data_file(cell)
        if not os.path.isfile(path):
            return False
        os.remove(path)
        if self.log:
            self.log(f"[글자 모양] 칸 {cell}px 기준 모양을 지웠습니다.")
        return True
