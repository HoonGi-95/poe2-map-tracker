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

화면은 숫자만 묻는다(사용자 결정 2026-12-24). 등급 표시는 배우지 않고 규칙으로 읽는다(marks_parts.roman).

만든 뒤에는 답한 칸을 새 기준 모양으로 다시 읽어 답과 견준다(check). 잘못 친 것 같은 칸은 사용자에게 한 번 되묻고(doubts),
그래도 맞지 않는 숫자는 빼고 저장한다. 빠진 숫자나 아직 못 본 숫자가 든 칸은 marks.MarkReader가 모름으로 둔다(틀리게
기록하느니 모름).
"""
import json
import math
import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field

from . import marks, marks_parts

OUTLINE_MIN = 0.35      # 글자 조각으로 볼 최소 테두리 비율(기준 모양 53px에서 0.47~0.91)
MIN_HEIGHT = 0.55       # 글자 높이(배치 기준값) 대비 이보다 낮은 조각은 글자가 아니다
MAX_HEIGHT = 1.45       # 이보다 높은 것도 글자가 아니다(아이콘의 흰 테두리 등)
GAP = 3                 # 53px에서 이웃 글자의 획 사이 빈 칸(px)이 이 이하면 한 줄
LOOK = 7                # 53px에서 줄 끝에서 이만큼 안에 글자 같은 조각이 더 있으면 그 칸은 쓰지 않는다
ANCHOR_SLACK = 2        # 53px에서 기준 쪽 시작 자리의 여유(px)
GLYPH_HEIGHT = (0.75, 1.2)  # 견본 하나의 획 높이: 글자 높이(배치 기준값)의 이 범위 밖이면 쓰지 않는다
GLYPH_WIDTH_MAX = 1.0       # 견본 하나의 획 너비: 글자 높이의 이 배보다 넓으면 쓰지 않는다(둘이 붙었거나 아이콘)
GLYPH_WIDTH_MIN = 0.45      # 숫자 둘이 닿은 조각의 너비는 적어도 글자 높이의 이 배 곱하기 둘(높이 11에서 가장 좁은 11이 닿아도 10px, 그 밖은 15px쯤)
MIN_INK = 0.12              # 견본 하나의 획 픽셀 수: 글자 높이 제곱의 이 배보다 적으면 조각이다(53px 원본은 0.15~0.31)
TWIN = 0.88                 # 서로 다른 두 글자의 기준 모양이 이만큼 겹치면 답이 틀렸을 수 있다(53px 원본의 최대는 3·8의 0.74)
OUTLIER = 0.6               # 견본이 셋 이상일 때, 다른 견본들과 획이 이 비율보다 덜 겹치는 견본은 뺀다
AGREE = 0.6           # 견본 중 이 비율 이상이 획이라고 한 픽셀만 기준 모양의 획('#')으로 둔다
AGREE_DARK = 0.8        # 테두리('.')는 더 엄하게: 어두운 바탕 위의 견본에서는 바탕도 어둡게 보이기 때문이다
DIGITS = "0123456789"
ROMAN = "IVX"
# 물어볼 칸을 고를 때만 쓰는 기준(숫자가 아닌 조각 거르기, docs/recognition.md "숫자가 아닌 칸은 묻지 않는다")
SLANT = 0.2             # 줄마다 이만큼(px) 넘게 옆으로 가며
SLANT_THICK = 0.17      # 곧은 선에서 글자 높이의 이 배 안에만 픽셀이 있으면 비스듬한 막대다. 숫자에는 없다(7은 윗변이 벗어난다)
BLACK = 20              # 가장 밝은 채널이 이 이하면 글자 둘레의 검은색. 아이템 칸의 바탕색(파란 29, 붉은 43)은 아니다
METHOD = 2                 # 기준 모양을 만드는 방법. 올리면 전에 만든 것을 저장된 답으로 한 번 다시 만든다(refresh)
FROM_CELLS = 2             # 모름 칸에 적은 개수에서 새 숫자를 익히려면 서로 다른 칸 이만큼에서 같은 모양이어야 한다
LINE_SLACK = 2          # 53px에서 숫자 줄의 위·아래 끝이 다른 숫자들과 이만큼 넘게 다르면 숫자 자리가 아니다
SURE_UNITS = 6          # 다른 칸에도 있는 모양이 이만큼은 있어야 그것을 본보기로 자리와 테두리를 견준다


def slanted(piece, ink_height):
    """조각이 비스듬한 곧은 막대 하나인지(무기 자루의 빛나는 부분 등)."""
    n = len(piece.pixels)
    my, mx = sum(y for _, y in piece.pixels) / n, sum(x for x, _ in piece.pixels) / n
    spread = sum((y - my) ** 2 for _, y in piece.pixels)
    slope = sum((y - my) * (x - mx) for x, y in piece.pixels) / spread if spread else 0
    if abs(slope) < SLANT:
        return False
    reach = max(1.0, SLANT_THICK * ink_height) * (1 + slope ** 2) ** 0.5
    return all(abs(x - mx - slope * (y - my)) <= reach for x, y in piece.pixels)


def digit_like(found, layout):
    """찾은 줄이 숫자일 수 있는지: 조각마다 숫자만 한 크기이고, 자리 밖으로 이어지지 않고, 비스듬한 막대가 아니다.
    숫자끼리 닿아 한 조각이 된 것은 넓어도 된다."""
    h = layout.ink_height
    return all(GLYPH_HEIGHT[0] * h <= u.height <= GLYPH_HEIGHT[1] * h and u.width <= GLYPH_WIDTH_MAX * h * layout.max_glyphs
               and len(u.pixels) >= MIN_INK * h ** 2 and u.x0 > 0 and u.y0 > 0 and u.x1 < found.bits.w - 1 and u.y1 < found.bits.h - 1
               and not slanted(u, h) for u in found.units)


def _black_rate(rows, x0, y0, piece, ink):
    """조각 둘레 가운데 검은 픽셀의 비율. x0, y0: 영역의 그림 자리."""
    ring = {(x + i, y + j) for x, y in piece.pixels for i, j in ((1, 0), (-1, 0), (0, 1), (0, -1))} - ink
    black = [max(rows[y0 + y][4 * (x0 + x):4 * (x0 + x) + 3]) <= BLACK for x, y in ring]
    return sum(black) / len(black) if black else 0.0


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
    crisp: object = None    # 또렷한 픽셀만 볼 때의 획 높이(px). 확인하지 않은 칸 크기면 None(marks.crisp_height)

    @classmethod
    def from_config(cls, name, spec, base_cell, cell, crisp=False):
        s = cell / base_cell
        x0, y0, x1, y1 = spec["area"]
        a, b = spec["anchor_at"]
        return cls(name, (round(x0 * s), round(y0 * s), min(cell, round(x1 * s)), min(cell, round(y1 * s))),
                   spec["anchor"], (round(a * s), round(b * s)), spec["max_glyphs"], spec["letters"],
                   _scaled(spec["ink_height"], s), s, _scaled(spec["ink_height"], s) if crisp else None)


def layouts(cfg, cell):
    """config의 marks_learn.layout(53px에서 잰 배치)을 칸 크기 cell로 옮긴 {"count": LineLayout, "mark": LineLayout}."""
    spec = cfg["marks_learn"]["layout"]
    return {k: LineLayout.from_config(k, spec[k], spec["cell"], cell, marks.crisp_height(cfg, cell) is not None) for k in ("count", "mark")}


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
    """영역 하나의 획·테두리 픽셀(marks._Area와 같은 판정). 글자가 또렷한 화면이면 또렷한 픽셀만 본다.
    shade: 견본에 남길 테두리. 읽을 때와 같은 너그러운 기준이다(또렷한 것만 남기면 닮은 숫자끼리의 차이가 준다).
    black: 그 가운데 아주 검은 것(또렷한 화면일 때만, 아니면 빈 집합). 그대로 겹쳐 보는 모양(exact)이 쓴다."""

    def __init__(self, rows, x0, y0, w, h, height):
        loose = marks._Area(rows, x0, y0, w, h)
        sharp = marks.crisp_area(rows, x0, y0, w, h, height)
        a = sharp or loose
        self.w, self.h = w, h
        self.ink = {(x, y) for y in range(h) for x in range(w) if a.ink[y] >> x & 1}
        self.dark = {(x, y) for y in range(h) for x in range(w) if a.dark[y] >> x & 1}
        self.shade = {(x, y) for y in range(h) for x in range(w) if loose.dark[y] >> x & 1}
        self.black = self.dark if sharp else set()


def pieces(bits, layout):
    """영역 안의 글자 조각들(왼쪽부터). 가로로 겹치는 조각은 합친다."""
    comps = [c for c in marks_parts.components(bits.ink)
             if marks_parts.outline(bits.ink, bits.dark, bits.w, bits.h, c) >= OUTLINE_MIN]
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
    bits = AreaBits(rows, cx + ax0, cy + ay0, ax1 - ax0, ay1 - ay0, layout.crisp)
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


def _cut_at(piece, width, min_width, slack=1):
    """맨 왼쪽 글자의 획 너비(width)를 알 때: 그 자리 ±slack 안에서 이음이 가장 적은 곳을 끊는다(더 넓게 보면
    0처럼 가운데가 빈 글자의 안쪽이 이음이 더 적어 그 안을 끊는다)."""
    best = None
    target = piece.x0 + width
    for c in range(max(piece.x0 + min_width, target - slack), min(piece.x1 - min_width + 2, target + slack + 1)):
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


def _width_in(unit, text, widths):
    """닿은 조각 unit이 글자들 text일 때 맨 왼쪽 글자의 획 너비. 모르면 None.
    같은 숫자끼리 닿았으면(00) 똑같이 나누고, 나머지 글자의 너비를 다 알면 뺀다."""
    if len(set(text)) == 1:
        return round(unit.width / len(text))
    if text[0] in widths:
        return widths[text[0]]
    if all(ch in widths for ch in text[1:]):
        return unit.width - sum(widths[ch] for ch in text[1:])
    return None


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
            width = _width_in(unit, text[i:i + k], widths or {}) if text else None
            if width and len(set(text[i:i + k])) == 1:       # 똑같이 나눈다. 0끼리는 닿은 자리보다 가운데의 이음이 적어 살피면 틀린다
                got = _cut_at(unit, width, min_width, 0)
            else:
                got = _cut_at(unit, width, min_width) if width and width >= min_width else _cut(unit, k, min_width)
            if got is None:
                return None
            out.append(got[0])
            unit, k, i = got[1], k - 1, i + 1
        out.append(unit)
        i += 1
    return out


def sample(found, piece):
    """잘라 낸 글자 하나의 견본: 획 상자 + 테두리 1픽셀 칸의 행들. 1 획, 2 테두리, 3 아주 검은 테두리(또렷한 화면에서만), 0 그 밖.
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
            elif (x, y) in bits.shade and (x, y) in near:
                row.append(3 if (x, y) in bits.black else 2)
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


def _together(samples):
    """같은 글자의 견본들을 한 자리에 맞춘다. ([(견본, dx, dy)], 상자 너비, 높이, 견본끼리 어긋나는지). merge의 설명을 따른다."""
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
    return used, w, h, conflict


def exact(samples):
    """그대로 겹쳐 볼 모양(marks._Line.exact): 모든 견본에서 획인 픽셀만 '#', 모든 견본에서 아주 검은 픽셀만 '.', 그 밖은 ' '.
    게임은 같은 숫자를 늘 같은 픽셀로 그리므로, 견본마다 다른 픽셀은 아이콘이다. 상자는 merge와 같다. 또렷하지 않은 견본뿐이면 None."""
    used, w, h, _ = _together(samples)
    votes = [[{s[y - dy][x - dx] if 0 <= y - dy < len(s) and 0 <= x - dx < len(s[0]) else 0 for s, dx, dy in used}
              for x in range(w)] for y in range(h)]
    out = ["".join("#" if v == {1} else "." if v == {3} else " " for v in row) for row in votes]
    return out if any("." in row for row in out) else None


def merge(samples):
    """같은 글자의 견본들을 기준 모양 하나로. samples: [(견본, 끊어 나눈 것인지)].
    (행 문자열 목록, 쓴 견본 수, 견본끼리 어긋나는지). 끊지 않은 견본이 있으면 그것만 쓴다.
    어긋남: 견본 둘이 서로 많이 다르거나(어느 쪽이 맞는지 모른다), 셋 이상 중 기준 견본과 맞는 것이 반이 안 된다."""
    used, w, h, conflict = _together(samples)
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
                    elif v:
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
    key: object = None      # 어느 답인지(cut_all의 key)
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
                or len(p.pixels) < MIN_INK * layout.ink_height ** 2
                or (layout.letters == DIGITS and slanted(p, layout.ink_height))):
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


def cut_all(items, layout_map, known=None):
    """items: [(key, rows, cx, cy, line, text)]. 두 번 자른다: 먼저 그냥 자르고, 떨어져 보인 글자들의 너비를 얻어
    닿은 글자가 든 칸을 그 너비로 다시 자른다(글자 셋이 닿은 1000 같은 칸을 가운데서 가르지 않게).
    known: 전에 익힌 숫자의 획 너비 {글자: px}. 이번에 떨어져 보인 것이 있으면 그쪽을 쓴다.
    ({"count": [Cut], "mark": [Cut]}, [(key, line, why)])"""
    done = [(item, cut_cell(item[1], item[2], item[3], layout_map[item[4]], item[5])) for item in items]
    widths = {line: {} for line in layout_map}
    for _ in range(2):      # 둘째 바퀴: 첫 바퀴에서 아는 너비로 끊어 새로 알게 된 글자(0 등)의 너비로 한 번 더
        widths = {line: {**((known or {}) if line == "count" else {}),
                         **glyph_widths([c for it, c in done if it[4] == line and not c.why], widths[line] or None)}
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
        cut.key = key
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


def build(cell, cuts, layout_map, made_at, answers=(), drop=()):
    """cuts: {"count": [Cut], "mark": [Cut]}. (기준 모양 파일의 내용(dict), 문제 목록).
    문제: {"line", "letters", "why"}. why "conflict"는 한 글자의 견본끼리 어긋남, "twin"은 두 글자의 모양이 거의 같음
    (어느 쪽이든 답이 틀렸거나 아이콘이 붙은 칸이 섞였을 수 있다). drop: 넣지 않을 글자들. 글자별 견본 수는 profile["made"]["samples"]."""
    problems = []
    profile = {
        "about": [
            "인벤토리 칸에 찍히는 글자의 기준 모양. tracker/marks.py가 읽는다.",
            f"이 PC의 보상 캡처(칸 {cell}픽셀)에서 사용자가 답한 칸으로 만들었다(tracker/marks_learn.py).",
            "'#'는 흰 획, '.'는 검은 테두리, ' '는 보지 않는 픽셀이다.",
            "area는 칸 왼쪽 위에서 잰 글자가 놓일 수 있는 영역 [x0, y0, x1, y1](칸 크기 cell 기준)이다.",
        ],
        "cell": cell,
        "made": {"at": made_at, "method": METHOD, "answers": list(answers), "samples": {}},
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
        glyphs, counts, sharp = {}, {}, {}
        for ch in lay.letters:
            if ch in by_char and ch not in drop:
                glyphs[ch], counts[ch], conflict = merge(by_char[ch])
                same = exact(by_char[ch]) if name == "count" else None
                if same:
                    sharp[ch] = same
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
        if name == "count":
            profile[name]["exact"] = sharp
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


def _middle(values):
    return sorted(values)[len(values) // 2]


def _off_line(found, scale):
    """숫자 자리에서 벗어났거나 검은 테두리가 없는 칸의 번호들. found: [(놓인 자리, 모양 번호들, [(위, 아래, 검은 테두리 비율)])].
    숫자는 늘 같은 줄에 같은 테두리로 찍히므로, 여러 자리에 나온 모양(숫자일 것)의 가운데값과 견준다. 글꼴과 해상도를 몰라도 된다."""
    places = {}
    for at, shapes, _ in found:
        for s in shapes:
            places.setdefault(s, set()).add(at)
    sure = [u for _, shapes, units in found for s, u in zip(shapes, units) if len(places[s]) > 1]
    if len(sure) < SURE_UNITS:
        return set()
    top, bottom, black = (_middle([u[i] for u in sure]) for i in range(3))
    slack = max(2.0, LINE_SLACK * scale)

    def off(u):
        return abs(u[0] - top) > slack or abs(u[1] - bottom) > slack or u[2] < black / 2

    if sum(map(off, sure)) * 4 > len(sure):     # 본보기끼리도 제각각이면 이 화면에서는 믿을 기준이 아니다
        return set()
    return {i for i, (_, _, units) in enumerate(found) if any(map(off, units))}


def _not_digits(db, cid, rows, grid, cfg):
    """이 캡처에서 묻지 않을 칸들: 여러 칸짜리(장비)와, 전에 분석해 뺀 칸(경로석·서판·주얼). 아이템으로 알아본 칸은 남긴다.
    아이콘은 대조하지 않는다(무겁다, docs/recognition.md)."""
    from . import inventory, large
    from .store import excluded_area, excluded_list, reward_area
    known = set(db.execute("SELECT row, col FROM rewards WHERE capture_id=? AND item_id IS NOT NULL AND row >= 0 AND rows IS NULL", (cid,)))
    out = {at for e in excluded_list(db.execute("SELECT excluded FROM captures WHERE id=?", (cid,)).fetchone()[0])
           for at in excluded_area(e)}
    for area in db.execute("SELECT row, col, rows, cols FROM rewards WHERE capture_id=? AND rows IS NOT NULL", (cid,)):
        out |= reward_area(*area)       # 여러 칸짜리 시세 아이템
    params = inventory.large_items(cfg)
    if params is not None:
        out |= {at for b in large.find(rows, grid, params, known) for at in large.cells_of(b)}
    return out - known


def scan(db, image_dir, cfg, cell=None, capture_view=None, log=None):
    """답할 칸 찾기: 최근 캡처의 칸 중 개수 자리(왼쪽 위)에 숫자가 있어 보이는 칸. box: 숫자가 있는 자리(칸 기준, 테두리를 그린다).
    capture_view(캡처 dict) -> 화면에 줄 캡처(이미지 주소, 크기, 격자). 응답은 docs/web-api.md "숫자 알려 주기"."""
    opts = cfg["marks_learn"]
    cell, caps = recent_captures(db, cell, opts["scan_captures"])
    out = {"cell": cell, "cells": [], "captures": {}, "wide": [], "scanned": 0, "unreadable": 0}
    if cell is None:
        return out
    lay = layouts(cfg, cell)["count"]
    shapes, measured = Shapes(), []
    for cid, image, grid_text, taken in caps:
        try:
            rows = _read_capture(image_dir, image)
            grid = _grid_of(grid_text)
        except Exception as err:        # 없거나 깨진 파일(read_png는 assert·zlib·struct 오류를 낸다)
            out["unreadable"] += 1
            if log:
                log(f"[숫자 알려 주기] 캡처 #{cid}의 이미지를 읽지 못했습니다: {err}")
            continue
        out["scanned"] += 1
        skip = _not_digits(db, cid, rows, grid, cfg)
        for row in range(grid.rows):
            for col in range(grid.cols):
                x0, y0 = grid.origin(col, row)
                f = find_line(rows, x0, y0, lay)
                if (row, col) in skip or f is None or not f.clear or not digit_like(f, lay):
                    continue
                dx, dy = f.origin
                measured.append([(u.y0, u.y1, _black_rate(rows, x0 + dx, y0 + dy, u, f.bits.ink)) for u in f.units])
                out["cells"].append({
                    "capture_id": cid, "row": row, "col": col, "shapes": [shapes.add(shape_of(u)) for u in f.units],
                    "box": [dx + f.x0 - 1, dy + min(u.y0 for u in f.units) - 1,
                            dx + f.x1 + 2, dy + max(u.y1 for u in f.units) + 2]})
        if capture_view:
            out["captures"][str(cid)] = capture_view({"id": cid, "taken_at": taken, "analyzed_at": None,
                                                      "unknown": None, "image": image, "grid": grid_text})
        rows = None
        if len(out["cells"]) >= opts["scan_cells"]:
            break
    off = _off_line([((c["row"], c["col"]), c["shapes"], units) for c, units in zip(out["cells"], measured)], lay.scale)
    out["cells"] = [c for i, c in enumerate(out["cells"]) if i not in off]
    out["wide"] = sorted({s for c in out["cells"] for s in c["shapes"] if shapes.leaders[s][0] > lay.ink_height * GLYPH_WIDTH_MAX})
    used = {str(c["capture_id"]) for c in out["cells"]}
    out["captures"] = {k: v for k, v in out["captures"].items() if k in used}
    return out


COUNT_ANSWER = re.compile(r"[1-9][0-9]{0,3}")


def clean_answers(answers):
    """화면이 보낸 답을 고른다. [{capture_id, row, col, count(글)}]. 잘못된 답이 있으면 ValueError."""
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
        if count and not COUNT_ANSWER.fullmatch(count):
            raise ValueError(f"'{count}'은(는) 1~9999의 숫자로 적어 주세요.")
        if count:
            out.append({"capture_id": cid, "row": row, "col": col, "count": count, "sure": a.get("sure") is True})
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


def seen_digits(rows, cx, cy, layout, text):
    """답 text와 자릿수가 분명히 다른 칸에서 보이는 숫자의 수. 답보다 많은데 닿아 있어 몇인지 모르면 0. 자릿수가 맞거나 분명하지
    않으면 None. 모양을 하나도 몰라도 알 수 있다. 숫자끼리 닿으면 조각이 답보다 적은 것이 정상이다(200이 한 조각). 그래서 적을 때는
    어느 조각도 숫자 둘이 들어갈 만큼 넓지 않을 때만 센다. 잰 것은 docs/recognition.md "자릿수가 다른 답"."""
    found = find_line(rows, cx, cy, layout)
    if found is None or not found.clear or not digit_like(found, layout):
        return None
    n, spare = len(found.units), len(text) - len(found.units) + 1      # spare: 조각 하나에 많아야 몇 글자가 들었는지
    alone = all(u.width < 2 * GLYPH_WIDTH_MIN * layout.ink_height for u in found.units)
    if spare > 0 and any(u.width > spare * GLYPH_WIDTH_MAX * layout.ink_height for u in found.units):
        return 0
    return n if n > len(text) or n < len(text) and alone else None


def suspects(cuts):
    """잘못 친 것 같은 칸: 그 칸의 글자가 다른 칸들의 같은 글자보다 다른 글자와 더 닮았다. {답 번호: 닮은 쪽으로 읽은 글}."""
    seen = []
    for cut in cuts:
        for at, (ch, grid, _, _) in enumerate(cut.samples):
            pts = {(x, y) for y, row in enumerate(grid) for x, v in enumerate(row) if v == 1}
            seen.append((cut, at, ch, shape_of(Piece(pts))))
    out = {}
    for cut, at, ch, shape in seen:
        best = {}
        for other, _, name, theirs in seen:
            if other is not cut:
                best[name] = max(best.get(name, 0.0), _shape_iou(shape, theirs))
        own = best.pop(ch, None)
        name = max(best, key=best.get, default=None)
        if name and best[name] >= SAME_SHAPE and (own is None or own < best[name] - 0.05):
            text = out.get(cut.key, cut.text)
            out[cut.key] = text[:at] + name + text[at + 1:]
    return out


def make(db, image_dir, cfg, cell, answers, made_at, old=None, check_others=True):
    """답으로 기준 모양을 만들고 확인한다. 저장은 하지 않는다(부르는 쪽이 ok일 때 save).
    돌려주는 것(docs/web-api.md "숫자 알려 주기"): {ok, cell, profile, samples, missing, doubts, dropped, unusable, answered,
    others, seconds}.
    doubts: 잘못 친 것 같아 되물을 칸 [{capture_id, row, col, answer, read, seen}]. 있으면 ok가 False다. 사용자가 맞다고 한 칸
    (답의 sure)은 다시 묻지 않는다. read가 None이면 무엇인지는 모르지만 답과 자릿수가 다르게 보인다(seen: seen_digits).
    0~9가 다 없어도 ok다. 모양이 서로 어긋나거나, 답한 칸을 틀리게 읽게 하는 숫자는 빼고(dropped) 만든다. 남은 숫자가 하나도
    없으면 ok가 False다. 숫자가 빠졌거나 확인이 덜 됐으면(careful) MarkReader가 더 의심하며 읽는다.
    old: 전에 만든 기준 모양. 이번 답에 없는 숫자는 거기서 이어받는다."""
    started = time.perf_counter()
    lay = layouts(cfg, cell)
    opened = _open(db, image_dir, cell, {a["capture_id"] for a in answers})
    unusable, items = [], []
    for i, a in enumerate(answers):
        got = opened[a["capture_id"]]
        if isinstance(got, str):
            unusable.append({**a, "why": got})
            continue
        rows, grid = got
        items.append((i, rows, *grid.origin(a["col"], a["row"]), "count", a["count"]))
    kept = {ch: rows for ch, rows in ((old or {}).get("count", {}).get("glyphs") or {}).items() if ch in DIGITS}
    cuts, bad = cut_all(items, lay, {ch: _template_shape(rows)[0] for ch, rows in kept.items()})
    unusable += [{**answers[i], "why": why} for i, _, why in bad]
    lengths = {i: n for i, rows, x, y, _, text in items if (n := seen_digits(rows, x, y, lay["count"], text)) is not None}
    # 자릿수가 다른 답은 어느 조각이 어느 숫자인지 알 수 없다. 맞다고 했어도 가르치는 데도, 다른 답을 따지는 데도 쓰지 않는다
    cuts["count"] = [c for c in cuts["count"] if c.key not in lengths]
    unusable += [{**answers[i], "why": "보이는 숫자의 수가 답과 다릅니다"} for i in lengths if i not in {b[0] for b in bad}]

    def attempt(drop, some=None, strict=False):
        """drop을 뺀 숫자로 만든 (기준 모양, 문제, 읽는 도구). some: 이 답들만으로."""
        only = cuts if some is None else {"count": [c for c in cuts["count"] if c.key in some], "mark": []}
        profile, problems = build(cell, only, lay, made_at, saved, drop)
        if some is None:
            glyphs = profile["count"]["glyphs"]
            sharp = (old or {}).get("count", {}).get("exact") or {}
            for ch, rows in kept.items():
                if ch not in glyphs and ch not in drop:
                    glyphs[ch] = rows
                    if ch in sharp:
                        profile["count"]["exact"][ch] = sharp[ch]
        if strict:
            profile["careful"] = True
        return profile, problems, marks.MarkReader(profile, cell, marks.crisp_height(cfg, cell))

    # sure도 남긴다: 되물어 확인한 칸은 다음에 다시 열어도 묻지 않는다
    saved = [{**{k: a[k] for k in ("capture_id", "row", "col", "count")}, **({"sure": True} if a.get("sure") else {})} for a in answers]
    wrong_way = suspects(cuts["count"])
    profile, problems, reader = attempt(())
    doubts = {i: text for i, text in wrong_way.items()}
    for c in check(reader, answers, opened)["cells"]:
        if c["result"] == "wrong":
            doubts.setdefault(c["at"], c["read"])
    for i in lengths:
        doubts.setdefault(i, None)
    asked = [{**{k: answers[i][k] for k in ("capture_id", "row", "col")}, "answer": answers[i]["count"], "read": text, "seen": lengths.get(i)}
             for i, text in sorted(doubts.items()) if not answers[i]["sure"]]
    # 맞다고 한 칸이 다른 숫자와 닮았으면 그 두 숫자는 이번에는 믿지 않는다
    drop = {ch for i, text in wrong_way.items() for pair in zip(answers[i]["count"], text) if pair[0] != pair[1] for ch in pair}
    drop |= {ch for p in problems if p["line"] == "count" for ch in p["letters"]}
    careful = False
    while True:
        profile, problems, reader = attempt(drop, strict=careful)
        answered = check(reader, answers, opened, lengths)
        wrong = [c for c in answered["cells"] if c["result"] == "wrong"]
        halves = not wrong
        if halves:
            crossed = cross_check(answers, opened, lambda some: attempt(drop, some, careful)[2], lengths)
            wrong = crossed["cells"]
            # 실제 화면으로 확인한 크기가 아니면, 답한 칸의 양쪽 절반이 저마다 0~9를 다 갖춰 서로를 맞게 읽었을 때만 그대로 믿는다
            if not wrong and not careful and not crossed["complete"] and is_strict(cfg, cell):
                careful = True
                continue
        if halves and wrong and not careful:    # 절반으로 만든 모양이 틀렸을 뿐이면 먼저 더 의심하며 읽게 해 본다
            careful = True
            continue
        bad_digits = {ch for c in wrong for ch in set(c["answer"]) ^ set(c["read"]) or set(c["answer"])} - drop
        if not bad_digits:
            break
        drop |= bad_digits
    glyphs = profile["count"]["glyphs"]
    result = {"cell": cell, "profile": profile, "samples": profile["made"]["samples"]["count"], "doubts": asked,
              "missing": missing(glyphs, DIGITS), "dropped": sorted(drop), "unusable": unusable, "answered": answered,
              "careful": reader.careful, "ok": bool(glyphs) and not asked and not wrong}
    opened = None
    if check_others and result["ok"]:
        result["others"] = read_others(db, image_dir, cfg, reader, cell, answers)
    result["seconds"] = round(time.perf_counter() - started, 2)
    return result


def is_strict(cfg, cell):
    """실제 게임 화면으로 확인한 칸 크기(marks_learn.checked_cells, 지금은 1080p의 53)에서 1픽셀 넘게 다르면 True."""
    return not marks.checked(cfg["marks_learn"].get("checked_cells"), cell)


def cross_check(answers, opened, reader_of, skip=()):
    """답한 칸을 둘로 나눠, 한쪽만으로 만든 모양으로 다른 쪽을 읽는다(양쪽 다). 답한 칸을 그 칸으로 만든 모양으로
    읽는 것만으로는 그 칸에만 맞춘 모양을 거르지 못한다. reader_of(답 번호들) -> 그 답만으로 만든 MarkReader. skip: 보지 않을 답 번호들.
    {"cells": [틀리게 읽은 칸], "complete": 양쪽 다 0~9가 있었는지}"""
    wrong, complete = [], True
    for part in (0, 1):
        keep = {i for i in range(len(answers)) if i % 2 == part}
        reader = reader_of(keep)
        complete = complete and reader.counts_complete
        wrong += [c for c in check(reader, answers, opened, keep | set(skip))["cells"] if c["result"] == "wrong"]
    return {"cells": wrong, "complete": complete}


def check(reader, answers, opened, skip=()):
    """답한 칸을 새 기준 모양으로 읽어 답과 견준다(skip의 번호는 빼고). {"cells": [...], "same", "unknown", "wrong"}. at: 답 번호."""
    cells = []
    for i, a in enumerate(answers):
        got = opened.get(a["capture_id"])
        if i in skip or not got or isinstance(got, str):
            continue
        rows, grid = got
        value = reader.count(rows, *grid.origin(a["col"], a["row"]))
        value = None if value is None else str(value)
        result = "unknown" if value is None else "same" if value == a["count"] else "wrong"
        cells.append({"at": i, "capture_id": a["capture_id"], "row": a["row"], "col": a["col"],
                      "answer": a["count"], "read": value, "result": result})
    summary = Counter(c["result"] for c in cells)
    return {"cells": cells, "same": summary["same"], "unknown": summary["unknown"], "wrong": summary["wrong"]}


def unlearned(rows, cx, cy, layout, reader):
    """개수 자리에 아직 익히지 않은 숫자가 있어 보이는지: 떨어져 보인 글자 하나가 아는 어느 숫자와도 닮지 않았다."""
    f = find_line(rows, cx, cy, layout)
    if f is None or not f.clear or not digit_like(f, layout):
        return False
    known = [_template_shape(["".join("#" if bits >> x & 1 else " " for x in range(g.w)) for bits in g.ink])
             for g in reader.count_line.glyphs]
    return any(u.width <= layout.ink_height * GLYPH_WIDTH_MAX
               and max((_shape_iou(shape_of(u), k) for k in known), default=0) < SAME_SHAPE for u in f.units)


def read_others(db, image_dir, cfg, reader, cell, answers, limit=60):
    """답하지 않은 칸 중 개수 자리에 글자가 있어 보이는 칸을 새 기준 모양으로 읽은 것([자세히]에서 눈으로 확인하게).
    {"cells": [{capture_id, row, col, count}], "read", "unknown"}"""
    done = {(a["capture_id"], a["row"], a["col"]) for a in answers}
    lay = layouts(cfg, cell)["count"]
    out = {"cells": [], "read": 0, "unknown": 0}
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
                f = find_line(rows, x0, y0, lay)
                if f is None or not f.clear:
                    continue
                count = reader.count(rows, x0, y0)
                out["read" if count is not None else "unknown"] += 1
                if len(out["cells"]) < limit:
                    out["cells"].append({"capture_id": cid, "row": row, "col": col, "count": count})
    return out


def _typed_counts(db, cell, known):
    """사용자가 모름 칸 등에 적은 개수 가운데, 익히지 않은 숫자가 하나(되풀이는 된다)이고 나머지는 아는 숫자인 칸들.
    {숫자: [{capture_id, row, col, count}]}. 편집을 되돌린 줄은 source가 없어 빠진다."""
    ids = {cid for cid, *_ in recent_captures(db, cell, 10 ** 9)[1]}
    out = {}
    for cid, row, col, count in db.execute(
            "SELECT capture_id, row, col, count FROM rewards WHERE source='edited' AND count > 0 AND row >= 0 AND rows IS NULL"
            " ORDER BY capture_id, row, col"):
        new = set(str(count)) - set(known)
        if cid in ids and len(new) == 1 and COUNT_ANSWER.fullmatch(str(count)):
            out.setdefault(new.pop(), []).append({"capture_id": cid, "row": row, "col": col, "count": str(count)})
    return {ch: cells for ch, cells in out.items() if len(cells) >= FROM_CELLS}


def _learn_typed(db, image_dir, cfg, cell, profile, made_at):
    """아직 없는 숫자를 사용자가 적은 개수(_typed_counts)에서 익혀 profile에 더한 것. 더할 것이 없으면 None.
    적은 값에는 오타가 있을 수 있다. 그래서 서로 다른 칸 둘 이상에서 자리가 분명히 나뉘고, 그 숫자의 모양이 모두 같고, 아는 어느 숫자와도
    닮지 않았고, 더한 모양으로 그 칸들을 모두 적은 대로 읽을 때만 쓴다. 하나라도 어긋나면 그 숫자는 익히지 않는다."""
    lay, out = layouts(cfg, cell), None
    known = {ch: _template_shape(rows) for ch, rows in profile["count"]["glyphs"].items()}
    for ch, answers in sorted(_typed_counts(db, cell, known).items()):
        opened = _open(db, image_dir, cell, {a["capture_id"] for a in answers})
        items = [(i, opened[a["capture_id"]][0], *opened[a["capture_id"]][1].origin(a["col"], a["row"]), "count", a["count"])
                 for i, a in enumerate(answers) if not isinstance(opened[a["capture_id"]], str)]
        cuts, bad = cut_all(items, lay, {c: shape[0] for c, shape in known.items() if shape})
        shapes = [[shape_of(Piece({(x, y) for y, row in enumerate(grid) for x, v in enumerate(row) if v == 1}))
                   for name, grid, _, _ in cut.samples if name == ch] for cut in cuts["count"]]
        flat = [s for group in shapes for s in group]
        if (bad or len(shapes) < FROM_CELLS or any(cut.split for cut in cuts["count"])
                or any(_shape_iou(flat[0], s) < TWIN for s in flat)
                or any(_shape_iou(s, k) >= SAME_SHAPE for s in flat for k in known.values() if k)):
            continue
        made, problems = build(cell, {"count": cuts["count"], "mark": []}, lay, made_at)
        if problems:
            continue
        trial = json.loads(json.dumps(out or profile))
        trial["count"]["glyphs"][ch] = made["count"]["glyphs"][ch]
        if ch in made["count"]["exact"]:
            trial["count"].setdefault("exact", {})[ch] = made["count"]["exact"][ch]
        if check(marks.MarkReader(trial, cell, marks.crisp_height(cfg, cell)), answers, opened)["same"] == len(answers):
            trial["careful"] = True
            out = trial
    return out


def refresh(db, image_dir, cfg, cell, made_at, log=None):
    """이 PC에서 만든 기준 모양을 사용자가 아무것도 하지 않아도 새로 고친다. 고쳤으면 True.
    1. 전 방법(METHOD)으로 만든 것이면 저장된 답으로 한 번 다시 만든다. 잘못 친 것 같은 답은 묻지 않고 빼고 만든다.
       쓸 수 있는 답이 없거나(캡처를 지움) 전에 있던 숫자가 하나라도 없어지면 쓰지 않는다.
    2. 아직 없는 숫자는 사용자가 적은 개수에서 익힌다(_learn_typed). 같은 칸들로는 한 번만 해 본다.
    고치면 만든 때가 바뀌어 그 전에 분석한 캡처의 모름 칸을 다시 읽는다(analysis.reread). 할 일이 없으면 파일만 읽어 본다."""
    from . import marks_files
    path = marks_files.data_file(cell)
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
        made, had = old["made"], set(old["count"]["glyphs"])
        # 확인한 답(sure)도 여기서는 확인 안 한 것처럼 본다: 다른 답과 어긋나면 그 답을 빼고 만든다
        answers = [{**a, "sure": False} for a in clean_answers(made.get("answers") or [])]
        if old["cell"] != cell:
            return False
    except (OSError, ValueError, KeyError, TypeError):
        return False
    profile = old
    if made.get("method") != METHOD:
        left = answers
        for _ in range(3):
            if not left:
                break
            result = make(db, image_dir, cfg, cell, left, made_at, old, check_others=False)
            if result["ok"]:
                if len(result["unusable"]) < len(left) and had <= set(result["profile"]["count"]["glyphs"]):
                    profile = result["profile"]
                    profile["made"]["answers"] = made["answers"]     # 뺀 답도 [숫자 알려 주기]에서 다시 볼 수 있게 남긴다
                break
            doubts = {(d["capture_id"], d["row"], d["col"]): d["read"] for d in result["doubts"]}
            if not doubts:
                break
            # 자릿수만 달라 보이는 답(read가 없음)은 여기서는 따지지 않는다: 자르지 못하면 make가 쓰지 않는다
            left = [{**a, "sure": a["sure"] or at in doubts} for a in left if doubts.get(at := (a["capture_id"], a["row"], a["col"])) is None]
    better = profile is not old
    typed = [[ch, a["capture_id"], a["row"], a["col"], a["count"]]
             for ch, cells in sorted(_typed_counts(db, cell, profile["count"]["glyphs"]).items()) for a in cells]
    if typed and (better or typed != made.get("typed")):
        learned = _learn_typed(db, image_dir, cfg, cell, profile, made_at)
        if learned:
            profile, better = learned, True
    if not better and made.get("method") == METHOD and (not typed or typed == made.get("typed")):
        return False
    profile["made"].update(method=METHOD, typed=typed, at=made_at if better else made.get("at"))
    try:
        with open(path, encoding="utf-8") as f:
            if (json.load(f).get("made") or {}).get("at") != made.get("at"):
                return False        # 그 사이 사용자가 새로 저장했다
        save(profile, path)
    except (OSError, ValueError, AttributeError):
        return False
    if better:
        marks_files.note_more(cell, None)
        if log:
            log(f"칸 {cell}px의 숫자 모양을 저장된 답으로 다시 만들었습니다(없는 숫자 {''.join(missing(profile['count']['glyphs'], DIGITS)) or '없음'}).")
    return better


def _cell_number(cell):
    try:
        cell = int(cell)
    except (TypeError, ValueError):
        raise ValueError("칸 크기를 읽지 못했습니다.") from None
    if not 10 <= cell <= 400:
        raise ValueError("칸 크기가 이상합니다.")
    return cell


class Desk:
    """편집 서버의 [숫자 알려 주기] 화면이 부르는 일(docs/web-api.md "숫자 알려 주기"). 캡처 파일만 읽고, 쓰는 것은 데이터 폴더의
    기준 모양 파일과 이 PC의 설정(settings.json)의 '모양 없이 분석' 목록(marks_files.WITHOUT)뿐이다.
    프로그램 폴더의 파일은 쓰거나 지우지 않는다. 캡처 분석은 여기서 하지 않고, 저장하면 따로 프로세스를 띄운다(work, learnwork.Work)."""

    def __init__(self, db, cfg, root, image_dir, now, capture_view=None, log=None, work=None):
        self.db, self.cfg, self.root, self.image_dir = db, cfg, root, image_dir
        self.now, self.capture_view, self.log, self.work = now, capture_view, log, work
        self._scan = {}         # (칸 크기, 가장 최근 캡처 id) -> 찾은 칸. 새 캡처가 생기면 다시 찾는다

    def status(self):
        from . import marks_files
        return marks_files.status(self.db, self.cfg, self.root)

    def _old(self, cell):
        """이 PC에서 만든 그 칸 크기의 기준 모양. 없거나 읽지 못하면 None."""
        from . import marks_files
        try:
            with open(marks_files.data_file(cell), encoding="utf-8") as f:
                old = json.load(f)
            return old if isinstance(old, dict) and isinstance(old.get("count"), dict) else None
        except (OSError, ValueError):
            return None

    def cells(self, cell=None):
        """물어볼 칸들과, 이 PC에서 만든 기준 모양이 있으면 그때의 답(이어서 알려 줄 때)."""
        from . import marks_files
        cell, caps = recent_captures(self.db, cell, 1)
        key = (cell, caps[0][0] if caps else None)
        if key not in self._scan:
            started = time.perf_counter()
            got = scan(self.db, self.image_dir, self.cfg, cell, self.capture_view, self.log)
            got["seconds"] = round(time.perf_counter() - started, 2)
            self._scan = {key: got}
        out = dict(self._scan[key])
        out["answers"], out["source"], out["learned"], out["waiting"] = [], None, [], 0
        if cell is not None:
            out["source"] = marks_files.for_cell(self.cfg, self.root, cell)[1]
            out["waiting"] = marks_files.capture_cells(self.db).get(cell, (0, 0))[1]
            old = self._old(cell) or {}
            out["answers"] = (old.get("made") or {}).get("answers") or []
            out["captures"] = {**out["captures"], **self._answer_captures(cell, out["answers"], out["captures"])}
            out["learned"] = sorted((old.get("count") or {}).get("glyphs") or {})
        return out

    def _answer_captures(self, cell, answers, have):
        """전에 저장한 답의 캡처 가운데 have에 없는 것(찾는 범위인 최근 scan_captures장보다 오래됐다). 그 답을 되물을 때 그림을
        보이려는 것이다. 그림은 열지 않는다. 지워진 캡처와 파일이 없는 캡처는 뺀다(make도 그런 답은 되묻지 않는다)."""
        ids = {a.get("capture_id") for a in answers if str(a.get("capture_id")) not in have}
        if not ids or not self.capture_view:
            return {}
        return {str(cid): self.capture_view({"id": cid, "taken_at": taken, "analyzed_at": None, "unknown": None,
                                             "image": image, "grid": grid})
                for cid, image, grid, taken in recent_captures(self.db, cell, 10 ** 9)[1]
                if cid in ids and image and os.path.isfile(os.path.join(self.image_dir, os.path.basename(image)))}

    def make(self, cell, answers, fresh=False):
        """만들고 확인하고, 되물을 칸이 없으면 저장하고 미룬 캡처의 분석을 띄운다. 화면에 줄 결과(기준 모양 글자 그림 포함,
        파일 경로는 싣지 않는다). fresh: 전에 익힌 숫자를 이어받지 않고 처음부터."""
        from . import marks_files
        cell = _cell_number(cell)
        answers = clean_answers(answers)
        if not answers:
            raise ValueError("숫자를 적은 칸이 없습니다.")
        result = make(self.db, self.image_dir, self.cfg, cell, answers, self.now(), None if fresh is True else self._old(cell))
        profile = result.pop("profile")
        result["glyphs"] = profile["count"]["glyphs"]
        result["saved"] = False
        if result["ok"]:
            save(profile, marks_files.data_file(cell))
            marks_files.note_more(cell, None)
            result["saved"] = True
            # 그 칸 크기를 '모양 없이 분석'으로 골라 두었으면 끈다: 그 뒤의 캡처는 만든 모양으로 읽는다
            result["without_off"] = self._set_without(cell, False)
            if self.log:
                n = result["answered"]
                self.log(f"[숫자 알려 주기] 칸 {cell}px 기준 모양을 저장했습니다(답한 칸 {len(answers)}개, 다시 읽어 같음 {n['same']}"
                         f"·모름 {n['unknown']}, 없는 숫자 {''.join(result['missing']) or '없음'}, {result['seconds']}초).")
            if self.work:
                self.work.start(cell)
        return result

    def set_without(self, cell, on):
        """그 칸 크기를 '모양 없이 분석'으로 고르거나(on) 끈다. 기준 모양이 이미 있는 칸 크기는 고를 수 없다(400).
        분석은 여기서 하지 않고 다음 stats(오버레이의 [통계])가 한다. 돌려주는 것: 상태(status)."""
        from . import marks_files
        cell = _cell_number(cell)
        if not isinstance(on, bool):
            raise ValueError("켤지 끌지를 읽지 못했습니다.")
        if on and marks_files.for_cell(self.cfg, self.root, cell)[0] is not None:
            raise ValueError(f"칸 {cell}px은 이미 숫자를 익혀 모양 없이 분석할 까닭이 없습니다.")
        if self._set_without(cell, on) and self.log:
            self.log(f"[숫자 알려 주기] 칸 {cell}px을 모양 없이 분석{'합니다' if on else '하지 않습니다'}.")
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
        cell = _cell_number(cell)
        path = marks_files.data_file(cell)
        if not os.path.isfile(path):
            return False
        os.remove(path)
        marks_files.note_more(cell, None)
        if self.log:
            self.log(f"[숫자 알려 주기] 칸 {cell}px 기준 모양을 지웠습니다.")
        return True
