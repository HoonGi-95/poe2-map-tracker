"""인벤토리 화면의 칸을 아이템 아이콘과 대조한다.

방법
- 칸과 아이콘을 각각 g x g 블록의 평균 색으로 줄여 비교한다(점수가 낮을수록 비슷).
- 게임은 아이콘을 칸보다 약간 크게, 조금 어긋나게 그린다. 그래서 아이콘마다
  크기·위치 후보(VARIANTS) 몇 가지로 놓아 보고 가장 잘 맞는 것을 쓴다.
- 아이콘이 불투명한 블록은 색을 비교하고, 투명한 블록은 칸의 바탕색과 비교한다.
  투명한 쪽을 보지 않으면 가느다란 아이콘이 아무 칸에나 잘 맞는 것으로 나온다.
- 개수 숫자(왼쪽 위)와 등급 표시(오른쪽 아래)가 덮는 블록은 비교에서 뺀다.
- 먼저 거칠게(COARSE) 전체 아이콘과 비교하고, 1·2위가 비슷하면 상위 몇 개만
  세밀하게(FINE) 다시 비교한다. 같은 계열 아이콘은 거친 비교로는 갈리지 않는다.
- 그래도 점수가 나쁘거나 2위와 차이가 작으면 '모름'으로 둔다. 틀리게 기록하는 것보다 낫다.
- 칸 위치는 1픽셀만 어긋나도 결과가 달라진다. 칸 경계선은 52픽셀과 53픽셀 간격이 섞여 있어
  소수 간격의 격자를 반올림하면 어긋나는 칸이 생기고, 끌어 잡아 맞춘 격자 자체도 아이콘이 그려진
  자리와 몇 픽셀 다를 수 있다(실제 스크린샷에서 2~4픽셀). 그래서 칸마다 자리를 찾아 비교한다.
  1) 첫 읽기: 제자리에서 앞선 몇 아이콘(ALIGN_CANDIDATES)이 각자 가장 잘 맞는 자리를 ALIGN픽셀
     안에서 찾아 그 점수로 견준다. 나머지 후보는 1위 자리에서 잰다.
  2) 알아본 칸들이 옮겨 간 양의 가운데값을 이 화면의 어긋남으로 본다. 칸마다 멀리 옮겨 볼수록
     목록에 없는 아이템이 비슷한 아이콘에 우연히 잘 맞는 자리가 생기므로(실제로 한 칸 틀렸다),
     모름인 칸과 어긋남에서 NEAR_SHIFT픽셀 넘게 벗어난 칸은 어긋남만큼 옮긴 자리의
     NEAR_SHIFT픽셀 안에서만 다시 읽어 그 결과를 쓴다.
  격자를 1~2픽셀 다르게 줘도 같은 화면 위치를 보게 되므로 결과가 같다.

보상에서 뺄 아이템(경로석·서판, Matcher의 excluded)의 아이콘도 같은 기준값으로 견준다. 다만 뺄 아이콘끼리는 서로 닮아도
된다(어느 등급의 경로석인지는 알 필요가 없다): 1위가 뺄 아이콘이면 2위와의 차이를 '빼지 않는 아이콘 중 1위'와 잰다.
자리 찾기와 세밀한 비교의 후보 수도 빼지 않는 아이콘은 뺄 아이콘이 없을 때와 같은 수를 지킨다(_lead). 닮은 경로석
아이콘이 앞자리를 채워 진짜 경쟁자를 재 보지 못한 채 빼는 일이 없게 하려는 것이다.

무거운 계산(전체 아이콘의 거친 서명)은 데이터를 갱신할 때 한 번만 하고 파일에 저장해 둔다.
"""
from dataclasses import dataclass
from functools import lru_cache
from operator import itemgetter, sub
from typing import Optional

from .grid import Grid  # noqa: F401  (vision.Grid로도 쓴다)

COARSE = 13                # 전체 아이콘과 비교할 때의 블록 수(한 변)
FINE = 26                  # 상위 후보끼리 다시 비교할 때의 블록 수
BASE_CELL = 53             # VARIANTS를 잰 기준 칸 크기(1920x1080)
VARIANTS = ((50, -1), (50, -2), (52, -2), (52, -3), (54, -3), (48, 0))  # (아이콘 크기, 칸 기준 위치)
OPAQUE = 215               # 이 이상 불투명한 블록은 아이콘 색과 비교한다
CLEAR = 40                 # 이 이하로 투명한 블록은 칸의 바탕색과 비교한다. 그 사이는 비교하지 않는다
MIN_OPAQUE = 0.05          # 불투명한 블록이 이 비율보다 적은 아이콘은 대조하지 않는다
BACKGROUND = 0.09          # 칸에서 가장 어두운 블록 이 비율의 평균을 바탕색으로 본다
REFINE_TOP = 4             # 세밀하게 다시 비교할 후보 수
ALIGN = 4                  # 첫 읽기에서 아이콘을 비교할 자리를 격자의 칸 위치에서 이만큼(px)까지 옮겨 본다
NEAR_SHIFT = 1             # 다시 읽기에서 화면 전체의 어긋남으로부터 칸마다 더 옮겨 볼 거리(px)
ALIGN_CANDIDATES = 5       # 자리를 찾을 때 비교할 아이콘 수(제자리의 거친 비교 순위)
FINAL_CANDIDATES = 40      # 찾은 자리에서 다시 비교할 아이콘 수(제자리의 거친 비교 순위)


@lru_cache(maxsize=None)
def _skip(g):
    """개수 숫자(왼쪽 위)와 등급 표시(오른쪽 아래)가 덮는 블록."""
    return frozenset(
        by * g + bx for by in range(g) for bx in range(g)
        if (by < g * 5 / 13 and bx < g * 8 / 13) or (by >= g * 9 / 13 and bx >= g * 6 / 13)
    )


def variants(cell):
    scale = cell / BASE_CELL
    return [(round(size * scale), round(pos * scale)) for size, pos in VARIANTS]


def _shrink(rows, w, h, size):
    """RGBA 이미지를 size x size로 줄인다. 칸마다 (r합, g합, b합, 알파합, 픽셀수)."""
    out = []
    for y in range(size):
        y0 = y * h // size
        y1 = max((y + 1) * h // size, y0 + 1)
        for x in range(size):
            x0 = x * w // size
            x1 = max((x + 1) * w // size, x0 + 1)
            r = g = b = a = 0
            for yy in range(y0, y1):
                row = rows[yy]
                for xx in range(x0, x1):
                    al = row[4 * xx + 3]
                    r += row[4 * xx] * al
                    g += row[4 * xx + 1] * al
                    b += row[4 * xx + 2] * al
                    a += al
            out.append((r, g, b, a, (y1 - y0) * (x1 - x0)))
    return out


def icon_signatures(rows, w, h, cell, g=COARSE):
    """아이콘 하나의 서명. 크기·위치 후보마다 g*g*4 바이트(r, g, b, 불투명도)."""
    block = (cell - 1) // g
    sigs = []
    for size, pos in variants(cell):
        px = _shrink(rows, w, h, size)
        sig = bytearray(g * g * 4)
        for by in range(g):
            for bx in range(g):
                r = gr = b = a = n = 0
                for cy in range(1 + by * block, 1 + (by + 1) * block):
                    y = cy - pos
                    for cx in range(1 + bx * block, 1 + (bx + 1) * block):
                        x = cx - pos
                        if 0 <= x < size and 0 <= y < size:
                            pr, pg, pb, pa, pn = px[y * size + x]
                            r += pr
                            gr += pg
                            b += pb
                            a += pa
                            n += pn
                        else:
                            n += 1
                if a:
                    i = 4 * (by * g + bx)
                    sig[i:i + 4] = bytes((r // a, gr // a, b // a, a // n))
        sigs.append(bytes(sig))
    return sigs


def cell_signature(rows, x0, y0, cell, g=COARSE):
    """화면의 한 칸(왼쪽 위가 x0, y0)의 서명. g*g*3 바이트(r, g, b)."""
    block = (cell - 1) // g
    area = block * block
    sig = bytearray(g * g * 3)
    i = 0
    for by in range(g):
        for bx in range(g):
            r = gr = b = 0
            for y in range(y0 + 1 + by * block, y0 + 1 + (by + 1) * block):
                row = rows[y]
                for x in range(x0 + 1 + bx * block, x0 + 1 + (bx + 1) * block):
                    r += row[4 * x]
                    gr += row[4 * x + 1]
                    b += row[4 * x + 2]
            sig[i:i + 3] = bytes((r // area, gr // area, b // area))
            i += 3
    return bytes(sig)


def brightness(cell_sig):
    """칸의 평균 밝기(r+g+b). 빈 칸을 가려내는 데 쓴다."""
    return sum(cell_sig) * 3 / len(cell_sig)


def _prepare(sigs, g, skip=None):
    """서명마다 비교할 블록을 미리 골라 둔다.

    점수 계산은 칸이 바뀔 때마다 수백 개 아이콘에 대해 되풀이되므로, 칸 서명에서 꺼낼 값의
    위치(itemgetter)와 견줄 아이콘 색을 미리 펼쳐 두고 C로 된 map/sum으로 계산한다.
    """
    skip = _skip(g) if skip is None else skip
    prepared = []
    for sig in sigs:
        opaque = [i for i in range(g * g) if i not in skip and sig[4 * i + 3] >= OPAQUE]
        clear = [i for i in range(g * g) if i not in skip and sig[4 * i + 3] <= CLEAR]
        if len(opaque) >= MIN_OPAQUE * g * g:
            take_opaque = itemgetter(*[3 * i + ch for i in opaque for ch in range(3)])
            colors = tuple(sig[4 * i + ch] for i in opaque for ch in range(3))
            take_clear = itemgetter(*[3 * i + ch for i in clear for ch in range(3)]) if clear else None
            prepared.append((take_opaque, colors, take_clear, len(clear), len(opaque) + len(clear)))
    return prepared


def _background(cs, g):
    blocks = sorted((cs[3 * i] + cs[3 * i + 1] + cs[3 * i + 2], i) for i in range(g * g))
    dark = [i for _, i in blocks[:max(1, int(BACKGROUND * g * g))]]
    return tuple(sum(cs[3 * i + ch] for i in dark) // len(dark) for ch in range(3))


def _score(cs, bg, prepared):
    """블록마다 채널별 차이의 절댓값 합을 블록 수로 나눈 것. 크기·위치 후보 중 가장 낮은 값."""
    best = 999.0
    for take_opaque, colors, take_clear, n_clear, blocks in prepared:
        total = sum(map(abs, map(sub, take_opaque(cs), colors)))
        if n_clear:
            total += sum(map(abs, map(sub, take_clear(cs), bg * n_clear)))
        best = min(best, total / blocks)
    return best


@dataclass
class Match:
    key: Optional[str]      # 알아본 아이콘. 모르면 None
    best: Optional[str]     # 가장 비슷했던 아이콘(모름일 때 참고용)
    score: float
    margin: float           # 2위와의 점수 차
    shift: tuple = (0, 0)   # 아이콘을 비교한 자리를 격자의 칸 위치에서 옮긴 양(px)


class Matcher:
    def __init__(self, signatures, load_icon=None, max_score=60.0, min_margin=5.0, excluded=()):
        """signatures: {아이콘 키: [후보별 거친 서명]}. excluded: 그중 보상에서 뺄 아이콘 키들.
        load_icon(key) -> (w, h, rows): 세밀한 재비교에 쓴다. 없으면 재비교하지 않는다."""
        self.load_icon = load_icon
        self.max_score = max_score
        self.min_margin = min_margin
        self.excluded = frozenset(excluded)
        self.icons = []
        for key, sigs in signatures.items():
            prepared = _prepare(sigs, COARSE)
            if prepared:
                self.icons.append((key, prepared))
        self._by_key = dict(self.icons)
        self._fine = {}

    def _fine_prepared(self, key, cell):
        if (key, cell) not in self._fine:
            w, h, rows = self.load_icon(key)
            self._fine[key, cell] = _prepare(icon_signatures(rows, w, h, cell, FINE), FINE)
        return self._fine[key, cell]

    def rank(self, coarse_sig, only=None):
        """거친 비교 점수 순 [(점수, 아이콘 키)]. only: 이 아이콘들과만 비교한다."""
        bg = _background(coarse_sig, COARSE)
        icons = self.icons if only is None else [(k, self._by_key[k]) for k in only if k in self._by_key]
        return sorted((_score(coarse_sig, bg, prepared), key) for key, prepared in icons)

    def _lead(self, ranked, n):
        """앞선 n개와, 그 안에 뺄 아이콘이 있으면 빼지 않는 아이콘이 n개가 될 때까지 더한 것(순서 그대로).
        뺄 아이콘이 없으면 ranked[:n]. ranked: [(점수, 아이콘 키, ...)]."""
        lead = ranked[:n]
        lack = sum(1 for r in lead if r[1] in self.excluded)
        for r in ranked[n:] if lack else ():
            if r[1] not in self.excluded:
                lead.append(r)
                lack -= 1
                if not lack:
                    break
        return lead

    def _margin(self, ranked):
        """1위와 견줄 상대의 점수 차. 1위가 뺄 아이콘이면 빼지 않는 아이콘 중 1위와, 아니면 2위와."""
        out = ranked[0][1] in self.excluded
        for r in ranked[1:]:
            if not (out and r[1] in self.excluded):
                return r[0] - ranked[0][0]
        return 999.0

    def knows(self, key):
        return key in self._by_key

    def emptiness(self, coarse_sig, key):
        """아이콘 key가 이 칸을 빈칸보다 얼마나 잘 설명하는지: 아이콘과의 점수 / 아이콘 자체와 바탕색의 점수. 1이면 아무것도 없는
        칸에 그 아이콘을 댄 것과 다를 바 없다. 작고 어두운 아이콘은 거의 빈 칸이면 아무 데나 낮은 점수로 맞으므로 이것으로 거른다."""
        bg = _background(coarse_sig, COARSE)
        plain = tuple(bg) * (COARSE * COARSE)
        prepared = self._by_key[key]
        return _score(coarse_sig, bg, prepared) / max(1.0, _score(plain, bg, prepared))

    def compare(self, fine_sig, keys, cell, skip):
        """세밀한 비교를 가릴 블록 skip만 빼고 다시 한 것 [(점수, 아이콘 키)]. 개수 숫자의 자리를 정확히 알 때 그 밖까지 본다(vet.settle)."""
        bg, out = _background(fine_sig, FINE), []
        for key in keys:
            w, h, rows = self.load_icon(key)
            prepared = _prepare(icon_signatures(rows, w, h, cell, FINE), FINE, skip)
            if prepared:
                out.append((_score(fine_sig, bg, prepared), key))
        return sorted(out)

    def match(self, coarse_sig, fine_sig=None, cell=BASE_CELL, only=None):
        """한 자리에서 비교한다. fine_sig는 필요할 때만 계산하도록 함수로 넘긴다."""
        ranked = [(s, key, (0, 0)) for s, key in self.rank(coarse_sig, only)]
        return self.decide(ranked, fine_sig and (lambda at: fine_sig()), cell)

    def decide(self, ranked, fine_at=None, cell=BASE_CELL):
        """ranked: 점수 순 [(거친 점수, 아이콘 키, 비교한 자리)]. fine_at(자리) -> 세밀한 서명.
        1·2위가 비슷하면 상위 몇 개를 각자의 자리에서 세밀하게 다시 비교하고, 확실할 때만 키를 정한다."""
        if not ranked:
            return Match(None, None, 999.0, 0.0)
        if self._margin(ranked) < self.min_margin * 2 and self.load_icon and fine_at:
            fine = {}
            refined = []
            for _, key, at in self._lead(ranked, REFINE_TOP):
                if at not in fine:
                    fs = fine_at(at)
                    fine[at] = (fs, _background(fs, FINE))
                fs, fbg = fine[at]
                refined.append((_score(fs, fbg, self._fine_prepared(key, cell)), key, at))
            ranked = sorted(refined)
        score, best, at = ranked[0]
        margin = self._margin(ranked)
        ok = score <= self.max_score and margin >= self.min_margin
        return Match(best if ok else None, best, score, margin, at)


# ---- 읽을 영역 맞추기
#
# 보상으로 셀 칸들은 사용자가 스크린샷 위에서 직접 끌어 잡는다. 인벤토리 위치는
# 해상도마다 다르고, 늘 들고 다니는 물건을 두는 칸도 사람마다 다르기 때문이다.
# 칸 수는 정해 두지 않는다. 끌어 잡은 영역 안에서 칸 크기를 찾고, 영역의 네 변을
# 가장 가까운 칸 경계선에 맞춘다.
#
# 경계선은 한 줄 전체에 걸쳐 있어서, 줄 방향으로 밝기 변화를 모으면 뚜렷하게 드러난다.
# 아이템이 놓인 칸은 경계선이 가려지므로, 잡는 영역이 대부분 비어 있는 화면이어야 한다
# (가득 찬 실제 스크린샷에서는 경계선이 주변과 구별되지 않았다).

FIT_MIN_PITCH = 24      # 찾아볼 칸 크기 범위(px). 1080p에서 약 53
FIT_MAX_PITCH = 160
FIT_MIN_CONTRAST = 4.0  # 경계선이 주변보다 이만큼은 뚜렷해야 맞췄다고 본다
                        # (실제 스크린샷 한 장 기준으로 정한 값)


def _lum(row, x):
    i = x * 4
    return row[i] * 3 + row[i + 1] * 6 + row[i + 2]


def _line_strength(rows, width, height, lo, hi, a, b, vertical):
    """lo..hi-1 위치마다, 그 위치에 a..b 구간을 가로지르는 선이 있는 정도."""
    limit = (width if vertical else height) - 1
    span = range(max(a, 0), min(b, height if vertical else width), 3)
    out = []
    for pos in range(lo, hi):
        if pos < 1 or pos >= limit or not span:
            out.append(0.0)
            continue
        total = 0
        if vertical:
            for y in span:
                row = rows[y]
                mid = _lum(row, pos)
                total += abs(mid - _lum(row, pos - 1)) + abs(_lum(row, pos + 1) - mid)
        else:
            before, row, after = rows[pos - 1], rows[pos], rows[pos + 1]
            for x in span:
                mid = _lum(row, x)
                total += abs(mid - _lum(before, x)) + abs(_lum(after, x) - mid)
        out.append(total / len(span))
    return out


def _repeat_distance(strength):
    """선들이 되풀이되는 간격별 점수. 칸 크기에서, 그리고 그 배수에서 높다."""
    n = len(strength)
    base = sum(v * v for v in strength) / n or 1.0
    out = {}
    for lag in range(FIT_MIN_PITCH, min(FIT_MAX_PITCH, n - 2) + 1):
        total = 0.0
        for i in range(n - lag):
            total += strength[i] * strength[i + lag]
        out[lag] = total / (n - lag) / base
    return out


def _comb(strength, lo, start, end, pitch):
    """start 근처에서 시작해 간격 pitch로 end 근처까지 놓인 선들이 가장 뚜렷한 자리.

    (선들의 세기 목록, 시작 위치, 칸 수)를 돌려준다. 시작과 끝은 각각 가장 가까운 선에 맞춰진다.
    """
    best = (-1.0, [], start, 0)
    half = int(pitch / 2)
    for at in range(start - half, start + half + 1):
        count = round((end - at) / pitch)
        if count < 1:
            continue
        found = []
        for k in range(count + 1):
            i = round(at + k * pitch) - lo
            found.append(strength[i] if 0 <= i < len(strength) else 0.0)
        score = sum(found) / len(found)
        if score > best[0]:
            best = (score, found, at, count)
    return best


def fit_grid(rows, width, height, box):
    """끌어 잡은 영역 box=(x0, y0, x1, y1)를 칸 경계선에 맞춘 Grid로 바꾼다.

    칸 크기와 칸 수는 화면에서 찾는다. 경계선이 뚜렷하지 않으면 None.
    """
    x0, y0, x1, y1 = (round(v) for v in box)
    x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, width - 1), min(y1, height - 1)
    if x1 - x0 < FIT_MIN_PITCH or y1 - y0 < FIT_MIN_PITCH:
        return None
    pad = FIT_MAX_PITCH // 2
    xlo, ylo = x0 - pad, y0 - pad
    across = _line_strength(rows, width, height, xlo, x1 + pad, y0 + 4, y1 - 4, True)
    down = _line_strength(rows, width, height, ylo, y1 + pad, x0 + 4, x1 - 4, False)

    # 1) 칸 크기를 대략 찾는다. 배수(두 칸, 세 칸)도 점수가 높으므로 높은 것 중 가장 작은 간격을 고른다.
    repeats = [_repeat_distance(across[pad:-pad]), _repeat_distance(down[pad:-pad])]
    scores = {}
    for lag in set(repeats[0]) | set(repeats[1]):
        have = [r[lag] for r in repeats if lag in r]
        scores[lag] = sum(have) / len(have)
    if not scores:
        return None
    top = max(scores.values())
    first = min(lag for lag, v in scores.items() if v >= top * 0.75)
    rough = max((lag for lag in scores if first <= lag <= first + 3), key=scores.get)

    # 2) 그 주변에서 칸 크기와 시작 위치를 세밀하게 맞춘다.
    def refine(around):
        best = None
        for step, span in ((0.1, 2.0), (0.01, 0.1)):
            center = best[1] if best else around
            for i in range(int(2 * span / step) + 1):
                pitch = center - span + i * step
                cx = _comb(across, xlo, x0, x1, pitch)
                cy = _comb(down, ylo, y0, y1, pitch)
                if cx[3] and cy[3] and (best is None or cx[0] + cy[0] > best[0]):
                    best = (cx[0] + cy[0], pitch, cx, cy)
        return best

    best = refine(rough)
    if best is None:
        return None
    # 영역이 작으면 1)에서 두세 칸 간격을 칸 크기로 잘못 고를 수 있다. 그 절반이나 1/3 간격에도
    # 선이 똑같이 뚜렷하면 그쪽이 진짜 칸 크기다.
    for part in (3, 2):
        if rough / part >= FIT_MIN_PITCH:
            smaller = refine(rough / part)
            if smaller and smaller[0] >= best[0] * 0.8:
                best = smaller
                break
    _, pitch, (_, xs, ax, cols), (_, ys, ay, nrows) = best
    grid = Grid(ax, ay, round(pitch, 2), cols, nrows)

    # 선 몇 개만 뚜렷한 것(아이템 가장자리 등)에 속지 않도록 가운데 순위의 선을 기준으로 보고,
    # 세로선과 가로선이 둘 다 뚜렷해야 받아들인다.
    def contrast(found, strength):
        return sorted(found)[(len(found) - 1) // 2] / ((sum(strength) / len(strength)) or 1.0)

    if min(contrast(xs, across), contrast(ys, down)) < FIT_MIN_CONTRAST or not grid.fits(width, height):
        return None
    return grid


def _climb(score, reach):
    """score(자리)가 가장 낮은 자리를 찾는다. (0, 0)에서 시작해 한 픽셀씩 가장 나은 이웃으로
    옮겨 가다가 더 나아지지 않으면 멈춘다. reach픽셀 밖으로는 가지 않는다. (점수, 자리)."""
    at = (0, 0)
    while True:
        around = [(at[0] + dx, at[1] + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                  if abs(at[0] + dx) <= reach and abs(at[1] + dy) <= reach]
        best = min(around, key=lambda p: (score(p), abs(p[0]) + abs(p[1])))     # 같으면 덜 옮긴 자리
        if best == at:
            return score(at), at
        at = best


def _read_cell(rows, x0, y0, cell, matcher, base_sig, reach):
    """(x0, y0) 근처에서 아이콘을 알아본다. reach: 옮겨 볼 최대 거리(px).

    제자리의 거친 비교에서 앞선 ALIGN_CANDIDATES개 아이콘은 각자 가장 잘 맞는 자리를 찾아 그
    점수로 견준다. 나머지(FINAL_CANDIDATES까지)는 1위 자리에서 잰다.
    """
    height, width = len(rows), len(rows[0]) // 4
    if base_sig is None:
        if x0 < 0 or y0 < 0 or x0 + cell > width or y0 + cell > height:
            return Match(None, None, 999.0, 0.0)
        base_sig = cell_signature(rows, x0, y0, cell)
    sigs = {(0, 0): base_sig}

    def sig_at(at):
        if at not in sigs:
            x, y = x0 + at[0], y0 + at[1]
            inside = x >= 0 and y >= 0 and x + cell <= width and y + cell <= height
            sigs[at] = cell_signature(rows, x, y, cell) if inside else None
        return sigs[at]

    ranked = matcher.rank(base_sig)
    if not ranked:
        return Match(None, None, 999.0, 0.0)
    placed = []
    lead = matcher._lead(ranked, ALIGN_CANDIDATES)
    for _, key in lead:
        score, at = _climb(
            lambda p, key=key: matcher.rank(sig_at(p), (key,))[0][0] if sig_at(p) else 999.0, reach)
        placed.append((score, key, at))
    placed.sort()
    first = placed[0][2]
    aligned = {key for _, key in lead}
    rest = [key for _, key in matcher._lead(ranked, FINAL_CANDIDATES) if key not in aligned]
    placed += [(s, key, first) for s, key in matcher.rank(sig_at(first), rest)]
    fine_at = lambda at: cell_signature(rows, x0 + at[0], y0 + at[1], cell, FINE)
    return matcher.decide(sorted(placed), fine_at, cell)


def scan(rows, grid, matcher, empty_below=60.0, only=None, shifts=()):
    """화면에서 격자의 각 칸을 읽는다. 빈 칸은 건너뛰고 (행, 열, Match) 목록을 돌려준다.
    행과 열은 읽을 영역의 첫 칸부터 센다.
    only: 이 칸들((행, 열))만 읽는다(지난 분석의 모름 칸을 다시 볼 때). shifts: 그때 알아본 다른 칸들이 옮겨 간 양.
    이 화면의 어긋남을 전체를 읽을 때와 같이 재는 데 쓴다."""
    found = []
    cell = grid.cell
    for row in range(grid.rows):
        for col in range(grid.cols):
            if only is not None and (row, col) not in only:
                continue
            x0, y0 = grid.origin(col, row)
            cs = cell_signature(rows, x0, y0, cell)
            if brightness(cs) < empty_below:
                continue
            found.append((row, col, _read_cell(rows, x0, y0, cell, matcher, cs, ALIGN)))
    # 위는 어긋남을 재기 위한 첫 읽기다. 칸마다 멀리까지 옮겨 볼 수 있으면, 목록에 없는 아이템이
    # 비슷한 아이콘과 우연히 잘 맞는 자리를 찾아 틀리게 알아볼 수 있다. 격자와 아이콘 자리의
    # 어긋남은 칸마다 거의 같으므로, 알아본 칸들이 옮겨 간 양의 가운데값을 이 화면의 어긋남으로 보고,
    # 거기서 NEAR_SHIFT픽셀 넘게 벗어난 칸과 모름인 칸은 그 어긋남만큼 옮긴 자리 근처에서만 다시 읽는다.
    moved = list(shifts) + [m.shift for _, _, m in found if m.key]
    if not moved:
        return found
    dx = sorted(s[0] for s in moved)[len(moved) // 2]
    dy = sorted(s[1] for s in moved)[len(moved) // 2]
    height, width = len(rows), len(rows[0]) // 4
    for i, (row, col, match) in enumerate(found):
        if match.key and max(abs(match.shift[0] - dx), abs(match.shift[1] - dy)) <= NEAR_SHIFT:
            continue
        x0, y0 = grid.origin(col, row)
        # 이미지 가장자리의 칸은 옮긴 자리가 이미지 밖으로 나가지 않게 한다
        x = min(max(x0 + dx, 0), width - cell)
        y = min(max(y0 + dy, 0), height - cell)
        again = _read_cell(rows, x, y, cell, matcher, None, NEAR_SHIFT)
        again.shift = (again.shift[0] + x - x0, again.shift[1] + y - y0)
        found[i] = (row, col, again)
    return found
