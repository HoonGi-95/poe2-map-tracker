"""화면 그림에서 인벤토리 격자(같은 간격의 가로선과 세로선)를 스스로 찾는다. 칸 정하기 창(gridpicker)만 쓴다.

칸 크기, 칸 수, 위치를 정해 두지 않는다. 화면 높이에 견준 칸 크기의 범위만 준다(PITCH_RANGE).

방법(표준 라이브러리, 창을 열 때 한 번)
1) 그림을 낮은 가로 띠로 나눠 띠마다 행을 모두 더한다(행을 큰 정수로 바꿔 한 번에 더해 빠르다). 세로선은 더해도 남고
   무늬는 뭉개진다.
2) 이웃한 띠 몇 개를 합친 데서 이웃보다 뚜렷한 자리(봉우리)를 고르고, 같은 간격으로 이어지는 줄을 찾는다.
3) 그 줄이 걸친 너비에서 가로선도 같은 간격으로 이어지는지 본다. 이어지면 그 높이에서 세로선을 다시 찾는다.
4) 두 방향이 모두 뚜렷하고 칸이 MIN_COLS x MIN_ROWS 이상이면 후보다. 아이템이 덮어 빠진 선은 몇 개까지 봐준다.
5) 후보가 여럿이면(보관함도 격자다) 가장 오른쪽 것을 고른다. 이 게임의 인벤토리는 오른쪽에 열린다.

확실하지 않으면 None. 찾은 것도 틀릴 수 있으므로 창이 그려 보이고 사용자가 [저장]을 눌러야 쓴다.
"""
from array import array
from statistics import median

from . import vision
from .grid import Grid

PITCH_RANGE = (1 / 34, 1 / 13)  # 칸 크기 / 화면 높이. 1920x1080에서 잰 것은 52.6/1080 = 1/20.5
MIN_COLS, MIN_ROWS = 6, 3
BANDS = 54                      # 화면을 나누는 가로 띠 수
WINDOW = 7                      # 한 번에 합쳐 보는 띠 수(1080p에서 140픽셀쯤, 칸 두세 개 높이)
PEAKS = 90                      # 한 번에 보는 봉우리 수
PEAK_RATIO = 2.5                # 봉우리로 볼 세기(가운데값의 배수)
MISSING = 2                     # 잇달아 빠져도 되는 선 수
REACH = 4                       # 처음 찾은 줄 밖으로 더 살필 칸 수
LIKENESS = 0.6                  # 선의 생김새가 보통 선과 이만큼까지 달라도 같은 격자의 선으로 본다
MIN_SCORE = 10                  # 보인 변의 수 - EDGE_COST x 변의 수. 무늬가 우연히 맞은 것은 5를 넘지 않았다
MIN_SHOWN = 0.5                 # 고른 직사각형에서 보여야 하는 칸 변의 비율
EDGE_COST = 0.25                # 칸의 변이 보이는 비율이 이보다 높은 직사각형만 격자로 본다(배경 무늬도 가끔 선처럼 보인다)
SURE = 0.45                     # 점수가 변의 수의 이만큼이면 그 자리는 더 보지 않는다
TRIES = 14                      # 두 방향으로 확인해 볼 후보 수
MIN_PRESENT = 0.7               # 있어야 할 선 중 실제로 보이는 비율


def _columns(greens, y0, y1, x0, x1):
    """행 y0..y1-1의 열 x0..x1-1마다의 합. 16비트 칸에 넣어 256행까지 넘치지 않는다."""
    width = x1 - x0
    total = [0] * width
    for start in range(y0, y1, 256):
        acc = 0
        for y in range(start, min(start + 256, y1)):
            wide = bytearray(2 * width)
            wide[0::2] = greens[y][x0:x1]
            acc += int.from_bytes(wide, "little")
        part = array("H", acc.to_bytes(2 * width, "little"))
        total = part if y1 - y0 <= 256 else [a + b for a, b in zip(total, part)]
    return total


def _edges(profile, n):
    """자리마다 양옆과의 차이의 합(한 픽셀 평균). vision._line_strength와 같은 뜻을 모아 더한 값에서 잰다."""
    steps = [abs(b - a) for a, b in zip(profile, profile[1:])]
    return [0.0] + [(a + b) / n for a, b in zip(steps, steps[1:])] + [0.0]


def _peaks(strength):
    """이웃보다 뚜렷한 자리 {위치: 세기}."""
    floor = max(median(strength) * PEAK_RATIO, 0.6)
    found = [(v, i) for i, v in enumerate(strength[1:-1], 1)
             if v >= floor and v >= strength[i - 1] and v > strength[i + 1]]
    found.sort(reverse=True)
    return {i: v for v, i in found[:PEAKS]}


def _follow(peaks, start, pitch, limit):
    """start에서 pitch 간격으로 봉우리를 따라간다. [(번째, 위치)]. 만난 선으로 간격을 고쳐 가며 간다."""
    line = [(0, start)]
    k = 0
    while True:
        k += 1
        want = start + k * pitch
        if want > limit + 2 or k - line[-1][0] > MISSING + 1:
            return line
        near = [p for p in range(round(want) - 2, round(want) + 3) if p in peaks and abs(p - want) <= 2.0]
        if near:
            at = max(near, key=peaks.get)
            line.append((k, at))
            if k >= 3:
                pitch = (at - start) / k


def _runs(strength, lo, hi, least):
    """간격이 lo~hi인 줄들. [(점수, [(번째, 위치)])]를 점수순으로."""
    peaks = _peaks(strength)
    order = sorted(peaks)
    limit = len(strength) - 1
    seen, out = set(), []
    for i, a in enumerate(order):
        for b in order[i + 1:]:
            gap = b - a
            if gap < lo:
                continue
            if gap > hi:
                break
            line = _follow(peaks, a, gap, limit)
            span = line[-1][0]
            if span < least or len(line) < MIN_PRESENT * (span + 1):
                continue
            key = (line[0][1], line[-1][1], span)
            if key in seen:
                continue
            seen.add(key)
            # 약한 선이 끼면 점수가 떨어지게 가운데값을 쓴다. 선이 많을수록 믿는다
            out.append((median(peaks[p] for _, p in line) * len(line) ** 1.5 * len(line) / (span + 1), line))
    out.sort(key=lambda r: -r[0])
    return out


def _fit(line):
    """[(번째, 위치)]에 맞는 (시작, 간격). 최소제곱."""
    n = len(line)
    mk, mp = sum(k for k, _ in line) / n, sum(p for _, p in line) / n
    var = sum((k - mk) ** 2 for k, _ in line)
    pitch = sum((k - mk) * (p - mp) for k, p in line) / var
    return mp - mk * pitch, pitch


def _seen(profile, n, at, far, wide):
    """자리 at(±1픽셀)에 선이 보이면 그 선의 생김새 후보들 [(왼쪽과의 차이, 오른쪽과의 차이)]. 첫째가 가장 뚜렷한 것.
    칸 안쪽(far픽셀까지)의 다른 자리보다 뚜렷하지 않으면 []."""
    if at - far < 2 or at + far + wide + 2 > len(profile):
        return []

    def look(i):
        return (profile[i] - profile[i - 1]) / n, (profile[i] - profile[i + wide]) / n

    def strong(pair):
        return abs(pair[0]) + abs(pair[1])
    inside = sorted(strong(look(i)) for i in range(at - far, at + far + 1) if not -2 - wide <= i - at <= 2)
    here = sorted((look(i) for i in range(at - 1, at + 2)), key=strong, reverse=True)
    return here if strong(here[0]) > max(inside[len(inside) * 8 // 10] * 1.3, 0.8) else []


def _alike(pairs, usual):
    """생김새 후보 중 하나가 이 격자의 보통 선과 비슷한지. 배경의 가장자리는 밝기나 방향이 달라 걸러진다."""
    size = abs(usual[0]) + abs(usual[1])
    return any(abs(a - usual[0]) + abs(b - usual[1]) <= LIKENESS * size for a, b in pairs)


def _usual(table, across, down):
    """처음 찾은 줄 안쪽의 선들의 보통 생김새. table[i][j], i는 across 안, j는 down 안.
    칸의 선은 가늘어서 양옆 모두와 같은 쪽으로 다르다. 한쪽으로만 다르면(배경의 밝기가 바뀌는 자리) None."""
    tops = [table[i][j][0] for i in across for j in down if table[i][j]]
    if not tops:
        return None
    a, b = median(a for a, _ in tops), median(b for _, b in tops)
    return (a, b) if a * b > 0 and min(abs(a), abs(b)) > 0.25 * max(abs(a), abs(b)) else None


def _prefix(table):
    """[행][열] 표의 앞에서부터 더한 합(한 행, 한 열씩 크다)."""
    out = [[0.0] * (len(table[0]) + 1)]
    for row in table:
        total, line = 0.0, [0.0]
        for value, above in zip(row, out[-1][1:]):
            total += value
            line.append(total + above)
        out.append(line)
    return out


def _extent(greens, width, height, grid):
    """격자의 간격과 자리는 맞다고 보고, 칸마다 네 변이 보이는지로 실제 범위를 정한다. (점수, Grid) 또는 None.
    선은 배경 무늬 때문에 격자 밖에서도 한두 개 더 이어지는 듯 보이므로, 변이 보이는 칸이 모인 직사각형을 고른다."""
    p = grid.pitch
    c0 = max(-REACH, -int(grid.x / p))
    r0 = max(-REACH, -int(grid.y / p))
    c1 = min(grid.cols + REACH, int((width - 1 - grid.x) / p))
    r1 = min(grid.rows + REACH, int((height - 1 - grid.y) / p))
    if c1 - c0 < MIN_COLS or r1 - r0 < MIN_ROWS:
        return None
    xs = [round(grid.x + c * p) for c in range(c0, c1 + 1)]
    ys = [round(grid.y + r * p) for r in range(r0, r1 + 1)]
    far = int(p * 0.4)
    wide = max(1, round(p / 53))        # 선의 두께(4K에서는 2픽셀쯤)
    left, right = max(xs[0] - far - wide - 3, 0), min(xs[-1] + far + wide + 3, width)
    top, end = max(ys[0] - far - wide - 3, 0), min(ys[-1] + far + wide + 3, height)
    upright = []        # [행][세로선]: 그 칸 높이에서 보이는 세로선의 생김새
    for a, b in zip(ys, ys[1:]):
        line = _columns(greens, a + 3, b - 2, left, right)
        upright.append([_seen(line, b - a - 5, x - left, far, wide) for x in xs])
    level = []          # [열][가로선]
    for a, b in zip(xs, xs[1:]):
        line = [sum(g[a + 3:b - 2:2]) for g in greens[top:end]]
        level.append([_seen(line, (b - a - 4) // 2, y - top, far, wide) for y in ys])
    found_cols, found_rows = range(-c0, grid.cols - c0), range(-r0, grid.rows - r0)
    usual_v = _usual(upright, [r for r in found_rows if 0 <= r < len(upright)], [c for c in found_cols if 0 <= c < len(xs)])
    usual_h = _usual(level, [c for c in found_cols if 0 <= c < len(level)], [r for r in found_rows if 0 <= r < len(ys)])
    if not usual_v or not usual_h:
        return None
    upright = [[_alike(cell, usual_v) for cell in row] for row in upright]
    level = [[_alike(cell, usual_h) for cell in row] for row in level]
    nc, nr = c1 - c0, r1 - r0
    # 앞에서부터 더한 합: 세로변 v[행][세로선], 가로변 h[가로선][열]. 변마다 보이면 +(1-EDGE_COST), 안 보이면 -EDGE_COST
    v = _prefix([[got - EDGE_COST for got in row] for row in upright])
    h = _prefix([[level[c][r] - EDGE_COST for c in range(nc)] for r in range(nr + 1)])
    best = (0.0, None)
    for b in range(nr):
        for d in range(b + MIN_ROWS, nr + 1):
            va, vb, ha, hb = v[b], v[d], h[b], h[d + 1]
            for a in range(nc - MIN_COLS + 1):
                base = va[a] - vb[a] + ha[a] - hb[a]
                for c in range(a + MIN_COLS, nc + 1):
                    score = base + vb[c + 1] - va[c + 1] + hb[c] - ha[c]
                    if score > best[0]:
                        best = (score, (a, b, c, d))
    if best[1] is None:
        return None
    a, b, c, d = best[1]
    edges = (d - b) * (c - a + 1) + (c - a) * (d - b + 1)
    if best[0] < max(MIN_SCORE, (MIN_SHOWN - EDGE_COST) * edges):
        return None
    # 보이는 선들로 간격과 자리를 다시 맞춘다
    vlines = [(k, xs[k]) for k in range(a, c + 1) if any(upright[r][k] for r in range(b, d))]
    hlines = [(k, ys[k]) for k in range(b, d + 1) if any(level[k2][k] for k2 in range(a, c))]
    across = _edges(_columns(greens, ys[b] + 2, ys[d] - 1, left, right), ys[d] - ys[b] - 3)
    down = _edges([sum(g[xs[a] + 2:xs[c] - 1:2]) for g in greens[top:end]], (xs[c] - xs[a] - 3) / 2)

    def settle(line, strength, base):
        return [(k, base + max(range(max(at - base - 2, 0), min(at - base + 3, len(strength))), key=strength.__getitem__))
                for k, at in line]
    if len(vlines) < 3 or len(hlines) < 2:
        return None
    (ax, px), (ay, py) = _fit(settle(vlines, across, left)), _fit(settle(hlines, down, top))
    if abs(px - py) > max(0.02 * px, 0.6):      # 정사각형 칸이 아니다
        return None
    cols, nrows = c - a, d - b
    pitch = (px * cols + py * nrows) / (cols + nrows)
    out = Grid(round(ax + a * px), round(ay + b * py), round(pitch, 2), cols, nrows)
    return (best[0], out) if out.fits(width, height) else None


def _check(greens, width, height, line):
    """세로선 줄 하나를 두 방향으로 확인한다. (점수, Grid) 또는 None."""
    pitch = _fit(line)[1]
    x0, x1 = line[0][1], line[-1][1]
    down = _edges([sum(g[x0 + 2:x1 - 1:2]) for g in greens], (x1 - x0 - 3) / 2)
    best = None
    for _, ys in _runs(down, pitch - 1.5, pitch + 1.5, MIN_ROWS)[:3]:
        ax, px = _fit(line)
        ay, py = _fit(ys)
        got = _extent(greens, width, height, Grid(ax, ay, px, line[-1][0], ys[-1][0]))
        for _ in range(3):          # 맞춘 간격으로 다시 본다(끝 칸의 어긋남이 준다). 바뀌지 않으면 그만
            again = got and _extent(greens, width, height, got[1])
            if not again or again[1] == got[1]:
                break
            got = again
        if got and (best is None or got[0] > best[0]):
            best = got
    return best


def find_grid(rows, width, height):
    """RGBA 행 목록에서 인벤토리 격자로 보이는 Grid(그림 좌표). 찾지 못하면 None."""
    lo = max(height * PITCH_RANGE[0], vision.FIT_MIN_PITCH)
    hi = min(height * PITCH_RANGE[1], vision.FIT_MAX_PITCH)
    if height < BANDS * 4 or width < MIN_COLS * lo:
        return None
    greens = [row[1::4] for row in rows]
    edge = [height * i // BANDS for i in range(BANDS + 1)]
    bands = [_columns(greens, a, b, 0, width) for a, b in zip(edge, edge[1:])]
    lines = []
    for i in range(0, BANDS - WINDOW + 1, 2):
        profile = [sum(v) for v in zip(*bands[i:i + WINDOW])]
        lines += _runs(_edges(profile, edge[i + WINDOW] - edge[i]), lo, hi, MIN_COLS)[:12]
    lines.sort(key=lambda r: -r[0])
    found, tried = [], []       # tried: (왼쪽, 오른쪽, 간격, 확실한지)
    for _, line in lines:
        at, pitch = _fit(line)
        middle = at + pitch * line[-1][0] / 2
        same = [t[3] for t in tried if t[0] <= middle <= t[1] and abs(pitch - t[2]) < 0.03 * t[2]]
        if any(same) or len(same) >= 3:
            continue            # 이미 본 격자의 다른 조각
        if len(tried) == TRIES:
            break
        got = _check(greens, width, height, line)
        if got:
            found.append(got)
            g = got[1]
            sure = got[0] >= SURE * (g.rows * (g.cols + 1) + g.cols * (g.rows + 1))
            tried.append((g.x, g.x + g.cols * g.pitch, g.pitch, sure))
        else:
            tried.append((line[0][1], line[-1][1], pitch, False))
    if not found:
        return None
    top = max(score for score, _ in found)
    good = [(score, g) for score, g in found if score >= top * 0.15]
    right = max(g.x + g.cols * g.pitch for _, g in good)
    _, grid = max((v for v in good if v[1].x + v[1].cols * v[1].pitch > right - 1.5 * v[1].pitch), key=lambda v: v[0])
    return grid


def snap(lattice, box):
    """끌어 잡은 box를 이미 찾은 격자 lattice의 칸에 맞춘 Grid. 격자에서 멀거나(REACH칸 넘게) 한 칸도 못 덮으면
    None. 아이템이 놓여 경계선이 가려진 칸도 잡을 수 있고, 덜 찾은 가장자리는 밖으로 끌어 넓힌다."""
    p = lattice.pitch
    c0, r0 = (box[0] - lattice.x) / p, (box[1] - lattice.y) / p
    c1, r1 = (box[2] - lattice.x) / p, (box[3] - lattice.y) / p
    if min(c0, r0) < -REACH or c1 > lattice.cols + REACH or r1 > lattice.rows + REACH:
        return None
    c0, r0, c1, r1 = round(c0), round(r0), round(c1), round(r1)
    if c1 <= c0 or r1 <= r0:
        return None
    x, y = lattice.origin(c0, r0)
    return Grid(x, y, p, c1 - c0, r1 - r0)
