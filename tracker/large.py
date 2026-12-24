"""캡처에서 여러 칸짜리 아이템(장비)이 차지한 직사각형을 찾는다. 분석할 때만 쓴다(watch는 불러오지 않는다).

게임은 아이템이 놓인 칸에 바탕색을 깔고, 여러 칸짜리 안에도 칸 경계선을 그대로 그린다. 그래서 경계선으로는 가를 수 없고
아래 두 가지로 가른다(색과 기준은 설정 large_items).
- 이어짐: 이웃한 두 칸에서 바탕색이 아닌 픽셀이 경계선을 끊기지 않고 건너가고, 양쪽 색이 비슷하다. 한 칸짜리 아이콘은 칸
  가장자리에 닿지 않아 경계선 옆에 바탕색이 남는다.
  경계선 네 개가 만나는 점을 비스듬히 지나는 것은 나머지 두 칸이 바탕색뿐일 때만 이어진 것으로 본다.
- 바탕색만 있는 칸: 한 칸짜리에는 늘 아이콘이 있으므로 여러 칸짜리의 빈 구석이다.
이어진 칸들을 감싸는 직사각형의 나머지 칸이 모두 바탕색뿐이거나 가늘게라도(활시위 등) 이어져 있고, 크기가
max_cols x max_rows 안이면 아이템 하나로 본다. 바탕색이 파란지 붉은지는 판정에 쓰지 않는다. 설정에 없는 바탕색도 어둡고
칸 가장자리를 두르고 있으면 그림에서 찾아 똑같이 다룬다(_new_backgrounds).

한 칸짜리를 덩어리에 넣으면 보상을 잃으므로, 확실하지 않으면 덩어리로 보지 않는다(칸마다 읽어 모름으로 남는다).
- 아이템으로 알아본 칸(known)은 덩어리에 넣지 않는다. 그런 칸이 직사각형 안에 있거나 이어져 있으면 그 직사각형을 버린다.
  다만 바탕색이 아주 많은 칸(sparse 이상)을 품은 직사각형 안에서 옆 칸과 넓게 이어진 칸은 장비의 일부를 잘못 알아본 것으로 본다.
  거의 비었는데(바탕색 비율 sparse 이상) 아이콘이 칸 경계를 넘는 칸은 한 칸짜리일 수 없으므로, 창·활의 가는 부분을 다른
  아이템으로 잘못 알아본 것으로 본다. 사용자가 아이템을 정한 칸(named)은 언제나 지킨다.
- 아이콘이 꽉 찬 두 칸(바탕색 비율이 dense 아래)은 넓게 이어져야 하고, 두 칸의 그림이 같으면(같은 아이템 두 개) 잇지 않는다.
  다만 두 칸이 모두 개수 숫자가 없는 칸(plain)이면 가늘게 이어져도 되고 두 칸짜리(허리띠)로도 본다. 쌓이는 아이템에는 1개여도
  숫자가 있고, 실제 캡처에서 이웃한 한 칸짜리 아이템 305쌍은 하나도 경계를 건너 이어지지 않았다.
- 바탕색이 아주 많은 칸(sparse 이상)끼리 모인 무리는 따로 본다(_sparse_boxes): 창처럼 가는 그림은 이음이 가늘거나 색이 달라
  위 기준에 못 미친다. 무리를 직사각형들로 나누는 방법을 모두 따져, 어느 방법으로도 그 자리에 한 칸짜리가 생기지 않는 직사각형만 받아들인다.
- 이어진 칸들이 너무 크면 약한 이음부터 끊어 본다. 모든 칸이 알맞은 직사각형으로 나뉠 때만 받아들인다.

캡처 한 장에서 덩어리만 보기: python -m tracker.large 그림.png x y 간격 열 행 [left top] [--detail]
--detail은 경계마다 잰 값과 어느 기준에서 떨어졌는지를 찍는다.
"""
from collections import namedtuple
from itertools import islice

from . import marks

KIND = "large"          # captures.excluded의 종류
PLAIN = "large-plain"   # captures.judged에 KIND와 함께 남긴다: 숫자가 없는 칸까지 가려서 찾았다
DEFAULTS = {
    "backgrounds": [[2, 2, 29], [43, 2, 2]],    # 아이템이 놓인 칸의 바탕색(r, g, b)
    "empty": [4, 4, 4],     # 빈 칸의 색
    "max_dark": 150,        # 설정에 없는 바탕색을 그림에서 찾을 때 이보다 밝은 색(r+g+b)은 바탕색으로 보지 않는다
    "tolerance": 14,        # 채널마다 이만큼까지 다르면 바탕색
    "min_background": 0.03,  # 칸의 바탕색 비율이 이보다 적으면 가르지 않는다
    "blank": 0.97,          # 이 이상이면 바탕색만 있는 칸
    "sparse": 0.7,          # 이 이상이고 옆 칸과 이어졌으면 알아본 아이템이어도 한 칸짜리로 보지 않는다
    "min_cross": 0.08,      # 경계선을 건너는 길이(칸 크기의 비율)가 이 이상이면 이어진 것
    "dense": 0.6,           # 두 칸의 바탕색 비율이 모두 이보다 적으면 min_cross_dense를 쓴다(두 칸짜리면 덩어리로 보지 않는다)
    "min_cross_dense": 0.3,
    "color_gap": 120,       # 건너간 양쪽의 평균 색 차이(r+g+b)가 이보다 크면 잇지 않는다
    "max_step": 1.2,       # 숫자 없는 꽉 찬 두 칸: 경계를 건널 때의 색 변화가 둘레의 이 배보다 크면 다른 그림이다
    "same_icon": 45,        # 꽉 찬 두 칸의 평균 색 차이(r+g+b)가 이보다 작으면 같은 그림
    "max_sparse": 16,       # 성긴 칸의 무리가 이보다 크면 따지지 않는다
    "max_tilings": 200,     # 나누는 방법이 이보다 많으면 확실하지 않은 것으로 본다
    "max_cols": 2,
    "max_rows": 4,
    "count": None,          # 개수 숫자의 자리 {"cell", "checked", "area", "ink_height"}. 없으면 숫자가 없는 칸을 가리지 않는다
}
BASE = 53                   # 아래 픽셀 수를 정한 칸 크기
THIN = 2                    # 성긴 칸끼리는 이만큼(px)만 건너도 이어진 것으로 본다. 1px은 잡음일 수 있다
EDGE, REACH = 3, 5          # 칸 가장자리에서 보지 않을 폭, 경계선 양쪽으로 이어짐을 볼 거리(px)

Box = namedtuple("Box", "row col rows cols")        # 첫 칸의 행·열과 크기(칸)


def cells_of(box):
    return [(r, c) for r in range(box.row, box.row + box.rows) for c in range(box.col, box.col + box.cols)]


def judged(params):
    """이 설정으로 찾으면 captures.judged에 남길 것."""
    return {KIND, PLAIN} if params.get("count") else {KIND}


def numbered(rows, grid, spec, cells):
    """cells 가운데 개수 숫자가 또렷이 보이는 칸들. spec: 설정의 count. 실제 화면으로 확인한 칸 크기(spec의 checked)가 아니면 빈 집합."""
    if not spec or not marks.checked(spec.get("checked"), grid.cell):
        return set()
    s = grid.cell / spec["cell"]
    x0, y0, x1, y1 = (round(v * s) for v in spec["area"])
    out = set()
    for r, c in cells:
        x, y = grid.origin(c, r)
        if marks.crisp_area(rows, x + x0, y + y0, x1 - x0, y1 - y0, spec["ink_height"] * s):
            out.add((r, c))
    return out


def _plain(rows, grid, spec, cells):
    """cells 가운데 개수 숫자가 확실히 없는 칸들. 이 그림의 다른 칸에서 숫자가 또렷이 보일 때만 안다(아니면 빈 집합)."""
    seen = numbered(rows, grid, spec, cells)
    return set(cells) - seen if seen else set()


class _Look:
    """그림 한 장에서 칸의 바탕색 비율과 이웃 칸의 이어짐을 잰다."""

    def __init__(self, rows, grid, p):
        self.rows, self.grid, self.p, self.cell = rows, grid, p, grid.cell
        self.plain = set()      # 숫자가 없는 칸들(find가 정한다)
        self.height, self.width = len(rows), len(rows[0]) // 4 if rows else 0
        self.edge = max(1, round(EDGE * self.cell / BASE))
        self.reach = max(2, round(REACH * self.cell / BASE))
        self.backgrounds = [tuple(b) for b in p["backgrounds"]]
        self.backgrounds += self._new_backgrounds()
        self.measured = {}      # {(a, b): measure의 결과}
        self.kind, self.share = {}, {}      # {(행, 열): 바탕색 번호}, {(행, 열): 그 색의 비율}
        for r in range(grid.rows):
            for c in range(grid.cols):
                self._background(r, c)

    def _is(self, i, row, bg, tol):
        return abs(row[i] - bg[0]) <= tol and abs(row[i + 1] - bg[1]) <= tol and abs(row[i + 2] - bg[2]) <= tol

    def _inside(self, r, c):
        x0, y0 = self.grid.origin(c, r)
        return x0 >= 0 and y0 >= 0 and x0 + self.cell <= self.width and y0 + self.cell <= self.height

    def _new_backgrounds(self):
        """설정에 없는 바탕색들. 칸 가장자리 띠의 절반 넘게를 차지한 어두운 색이고 빈 칸의 색과 다른 것."""
        tol, out, band = self.p["tolerance"], [], (self.edge + 1, self.cell - self.edge - 2)
        near = lambda one, two: all(abs(a - b) <= tol for a, b in zip(one, two))
        for r in range(self.grid.rows):
            for c in range(self.grid.cols):
                if not self._inside(r, c):
                    continue
                x0, y0 = self.grid.origin(c, r)
                px = []
                for t in range(band[0], band[1] + 1, 2):
                    for d in band:
                        for x, y in ((t, d), (d, t)):
                            px.append(tuple(self.rows[y0 + y][4 * (x0 + x):4 * (x0 + x) + 3]))
                mid = tuple(sorted(v[ch] for v in px)[len(px) // 2] for ch in range(3))
                if (sum(mid) <= self.p["max_dark"] and not near(mid, self.p["empty"])
                        and not any(near(mid, b) for b in (*self.backgrounds, *out))
                        and sum(near(v, mid) for v in px) * 2 > len(px)):
                    out.append(mid)
        return out

    def _background(self, r, c):
        if not self._inside(r, c):
            return
        x0, y0 = self.grid.origin(c, r)
        e, n = self.edge, self.cell
        tol, found, total = self.p["tolerance"], [0] * len(self.backgrounds), 0
        for y in range(y0 + e, y0 + n - e, 2):
            row = self.rows[y]
            for i in range(4 * (x0 + e), 4 * (x0 + n - e), 8):
                total += 1
                for k, bg in enumerate(self.backgrounds):
                    if self._is(i, row, bg, tol):
                        found[k] += 1
                        break
        k = max(range(len(found)), key=found.__getitem__) if found else None
        if k is not None and total and found[k] / total >= self.p["min_background"]:
            self.kind[r, c], self.share[r, c] = k, found[k] / total

    def _same(self, a, b):
        """두 칸의 그림이 거의 같은지(같은 한 칸짜리 아이템 두 개)."""
        (ax, ay), (bx, by) = self.grid.origin(a[1], a[0]), self.grid.origin(b[1], b[0])
        diff = n = 0
        for y in range(self.edge, self.cell - self.edge, 3):
            p, q = self.rows[ay + y], self.rows[by + y]
            for x in range(self.edge, self.cell - self.edge, 3):
                i, j = 4 * (ax + x), 4 * (bx + x)
                diff += abs(p[i] - q[j]) + abs(p[i + 1] - q[j + 1]) + abs(p[i + 2] - q[j + 2])
                n += 1
        return diff < self.p["same_icon"] * n

    def corner(self, a, b, any_color=False):
        """a에서 비스듬히 아래 칸 b로 네 칸이 만나는 점을 지나 이어진 픽셀 수. 이어지지 않았으면 0."""
        bg, tol, near, far = self.backgrounds[self.kind[a]], self.p["tolerance"], self.edge, self.reach + self.edge
        x0, y0 = self.grid.origin(max(a[1], b[1]), b[0])
        side = 1 if b[1] > a[1] else -1
        solid = {(x, y) for y in range(-far, far + 1) for x in range(-far, far + 1)
                 if not self._is(4 * (x0 + side * x), self.rows[y0 + y], bg, tol)}
        todo = [(x, y) for x, y in solid if x <= -near and y <= -near]
        seen = set(todo)
        while todo:
            x, y = todo.pop()
            for at in ((x + i, y + j) for i in (-1, 0, 1) for j in (-1, 0, 1)):
                if at in solid and at not in seen:
                    seen.add(at)
                    todo.append(at)
        ends = [(x, y) for x, y in seen if x >= near and y >= near]
        starts = [(x, y) for x, y in seen if x <= -near and y <= -near]
        if min(len(ends), len(starts)) < 3:
            return 0
        px = lambda some: [(self.rows[y0 + y], 4 * (x0 + side * x)) for x, y in some]
        return min(len(ends), len(starts)) if any_color or self._gap(px(starts), px(ends)) <= self.p["color_gap"] else 0

    def measure(self, a, b):
        """a와 그 오른쪽 또는 아래 칸 b의 경계를 끊기지 않고 건너간 (가장 좁은 폭 px, 양쪽 색 차이). 건너지 않았으면 (0, None)."""
        if self.kind.get(a) is None or self.kind.get(a) != self.kind.get(b):
            return 0, None
        if (a, b) not in self.measured:
            self.measured[a, b] = self._measure(a, b)
        return self.measured[a, b]

    def _measure(self, a, b):
        bg, tol, e, reach = self.backgrounds[self.kind[a]], self.p["tolerance"], self.edge, self.reach
        x0, y0 = self.grid.origin(b[1], b[0])
        beside = a[0] == b[0]       # 좌우 이웃. 아니면 위아래

        def at(s, t):               # s: 경계선에서의 거리(-면 a 쪽), t: 경계선을 따라간 자리
            return (self.rows[y0 + t], 4 * (x0 + s)) if beside else (self.rows[y0 + s], 4 * (x0 + t))

        def solid(s):
            return {t for t in range(e, self.cell - e) if not self._is(at(s, t)[1], at(s, t)[0], bg, tol)}

        start = now = solid(-reach)
        width = len(now)
        for s in range(1 - reach, reach + 1):
            if not now:
                return 0, None
            now = {t for t in solid(s) if t in now or t - 1 in now or t + 1 in now}
            width = min(width, len(now))
        if width < 1:
            return 0, None
        near = {t for t in start if min(now) - 2 * reach <= t <= max(now) + 2 * reach}
        return (width, self._gap([at(-reach, t) for t in near], [at(reach, t) for t in now])) if near else (0, None)

    def crossing(self, a, b, thin=False):
        """a와 b가 이어진 길이(px). 이어지지 않았으면 0. thin: 가늘어도(1px) 이어진 것으로 본다."""
        width, _ = self.measure(a, b)
        return 0 if self.why_not(a, b, thin) else width

    def why_not(self, a, b, thin=False):
        """이어진 것으로 보지 않는 까닭. 이어졌으면 빈 글."""
        width, gap = self.measure(a, b)
        if not width:
            return "끊김"
        dense = self.share[a] < self.p["dense"] and self.share[b] < self.p["dense"] and not {a, b} <= self.plain
        need = max(3, self.p["min_cross_dense" if dense else "min_cross"] * self.cell)
        if not thin and width < need:
            return f"좁음(기준 {need:.1f})"
        if gap > self.p["color_gap"]:
            return "색 다름"
        return "같은 그림" if not thin and dense and self._same(a, b) else ""

    def continues(self, a, b):
        """a와 그 오른쪽 또는 아래 칸 b의 그림이 경계에서 끊기지 않고 이어지는지: 경계를 건널 때의 색 변화가 그 둘레의 변화보다
        뚜렷이 크지 않다(max_step). 가장자리까지 닿은 두 그림은 경계에서 색이 바뀐다. 그림이 같은 두 칸도 이어진 것이 아니다."""
        if self._same(a, b):
            return False
        bg, tol, far = self.backgrounds[self.kind[a]], self.p["tolerance"], self.reach + self.edge
        x0, y0 = self.grid.origin(b[1], b[0])
        beside = a[0] == b[0]

        def at(s, t):
            return (4 * (x0 + s), self.rows[y0 + t]) if beside else (4 * (x0 + t), self.rows[y0 + s])
        across = [t for t in range(self.edge, self.cell - self.edge) if not any(self._is(*at(s, t), bg, tol) for s in (-1, 0))]

        def step(s):
            pairs = [(at(s - 1, t), at(s, t)) for t in across]
            return sum(abs(p[i + ch] - q[j + ch]) for (i, p), (j, q) in pairs for ch in range(3)) / len(pairs)
        if not across:
            return False
        around = [step(s) for s in range(-far, far + 1) if s not in (0, 1)]
        return (step(0) + step(1)) / 2 <= self.p["max_step"] * sum(around) / len(around)

    @staticmethod
    def _gap(one, two):
        mean = lambda px, ch: sum(row[i + ch] for row, i in px) / len(px)
        return sum(abs(mean(one, ch) - mean(two, ch)) for ch in range(3))


def _groups(cells, links):
    """links로 이어진 칸들의 무리."""
    left, out = set(cells), []
    near = {}
    for a, b in links:
        near.setdefault(a, []).append(b)
        near.setdefault(b, []).append(a)
    while left:
        todo, group = [left.pop()], set()
        while todo:
            at = todo.pop()
            group.add(at)
            new = [n for n in near.get(at, ()) if n in left]
            left.difference_update(new)
            todo += new
        out.append(group)
    return out


def _tilings(cells, blank, joined, fits):
    """cells를 빈틈없이 나누는 방법들을 하나씩: [Box]. 1x1은 이음이 없고 아이콘이 있는 칸만, 그보다 큰 것은 아이콘이 있는
    칸이 하나는 있어야 한다(바탕색뿐인 칸만으로 된 아이템은 없다). 이어진 두 칸(joined)은 나누지 않는다."""
    if not cells:
        yield []
        return
    r, c = min(cells)
    for rows in range(1, len(cells) + 1):
        for cols in range(1, len(cells) + 1):
            box = Box(r, c, rows, cols)
            inside = set(cells_of(box))
            if not fits(box) or not inside <= cells:
                break
            if inside <= blank or any((a in inside) != (b in inside) for a, b in joined):
                continue
            for rest in _tilings(cells - inside, blank, [j for j in joined if j[0] not in inside], fits):
                yield [box] + rest


def _covered(box, way):
    """나눈 방법 way에서도 box의 자리가 두 칸 이상짜리들로 꼭 맞게 채워지는지."""
    inside = set(cells_of(box))
    return all(set(cells_of(b)) <= inside and b.rows * b.cols > 1 for b in way if inside & set(cells_of(b)))


def _sparse_boxes(look, blank, named, fits, log=None):
    """바탕색이 아주 많은 칸끼리 모인 무리에서 찾은 [Box]."""
    p, log = look.p, log or (lambda _: None)
    some = {at for at, share in look.share.items() if share >= p["sparse"] and at not in named}
    beside = [(a, b) for a in look.kind for b in ((a[0], a[1] + 1), (a[0] + 1, a[1])) if b in look.kind]
    out = []
    for group in _groups(some, [(a, b) for a, b in beside if {a, b} <= some and look.kind[a] == look.kind[b]]):
        if len(group) < 2:
            continue
        name = " ".join(f"{r + 1}-{c + 1}" for r, c in sorted(group))
        if len(group) > p["max_sparse"]:
            log(f"성긴 무리 {name}: 너무 큼")
            continue
        links = [(a, b) for a, b in beside if {a, b} & group and look.measure(a, b)[0] >= THIN]
        out_of = [(a, b) for a, b in links if not {a, b} <= group]
        if out_of:      # 꽉 찬 칸까지 이어진 아이템이다. 이 무리만으로는 알 수 없다
            log(f"성긴 무리 {name}: 무리 밖의 칸과 이어짐 {[[f'{r + 1}-{c + 1}' for r, c in l] for l in out_of]}")
            continue
        links += [((r, c), (r + 1, c + d)) for r, c in group for d in (1, -1)
                  if {(r + 1, c + d), (r, c + d), (r + 1, c)} <= group and look.corner((r, c), (r + 1, c + d), True)]
        ways = list(islice(_tilings(group, blank, links, fits), p["max_tilings"] + 1))
        if not ways or len(ways) > p["max_tilings"]:
            log(f"성긴 무리 {name}: " + ("나누는 방법이 너무 많음" if ways else "직사각형으로 나눌 수 없음"))
            continue
        # 가장 적은 수로 나눈 것 중, 바탕색뿐인 칸과 이어진 두 칸을 품었고, 다른 방법으로 나눠도 그 자리에 한 칸짜리가 없는 것만
        found = [b for b in min(ways, key=len) if set(cells_of(b)) & blank
                 and any(set(pair) <= set(cells_of(b)) for pair in links) and all(_covered(b, way) for way in ways)]
        log(f"성긴 무리 {name}: 나누는 방법 {len(ways)}가지, 확실한 덩어리 {len(found)}개")
        out += found
    return out


def find(rows, grid, params=None, known=(), named=(), log=None):
    """[Box]. params: 설정 large_items(없는 값은 DEFAULTS). known: 한 칸짜리로 알아본 칸들 {(행, 열)}.
    named: 사용자가 아이템을 정한 칸들. log: 판정 과정을 받을 함수."""
    p = {**DEFAULTS, **(params or {})}
    look, known, named = _Look(rows, grid, p), set(known) | set(named), set(named)
    look.plain = _plain(rows, grid, p["count"], look.kind) - known
    links = {}
    for a in look.kind:
        for b in ((a[0], a[1] + 1), (a[0] + 1, a[1])):
            width = look.crossing(a, b)
            if width:
                links[a, b] = width
    alone = {}
    touching = {at for a in look.kind for b in ((a[0], a[1] + 1), (a[0] + 1, a[1])) if look.measure(a, b)[0] >= THIN for at in (a, b)}
    known = {at for at in known if look.share.get(at, 0) < p["sparse"] or at not in touching} | named
    blank = {at for at, share in look.share.items() if share >= p["blank"] and at not in known}

    for r, c in look.kind:      # 비스듬히: 나머지 두 칸이 같은 바탕색뿐일 때만
        for d in (1, -1):
            a, b, sides = (r, c), (r + 1, c + d), {(r, c + d), (r + 1, c)}
            if (b in look.kind and not {a, b} & blank and sides <= blank
                    and len({look.kind[at] for at in (a, b, *sides)}) == 1):
                width = look.corner(a, b)
                if width:
                    links[a, b] = width

    def joined(box, group, kind):
        """직사각형 안의 칸이 모두 group이거나, 바탕색뿐이거나, 그 안에서 가늘게라도 group에 이어졌는지."""
        rest = [at for at in cells_of(box) if at not in group]
        if any(at in known or look.kind.get(at) != kind for at in rest):
            return False
        inside, rest = set(group), [at for at in rest if at not in blank]
        while rest:
            new = [at for at in rest if any(thin(*sorted((at, n))) for n in (
                (at[0], at[1] - 1), (at[0], at[1] + 1), (at[0] - 1, at[1]), (at[0] + 1, at[1])) if n in inside)]
            if not new:
                return False
            inside.update(new)
            rest = [at for at in rest if at not in inside]
        return True

    def thin(a, b):
        if (a, b) not in alone:
            alone[a, b] = look.crossing(a, b, True)
        return alone[a, b]

    def fits(box):
        return box.rows <= p["max_rows"] and box.cols <= p["max_cols"]

    def boxes(group, inside):
        """group을 알맞은 직사각형들로. 남는 칸이 있으면 None."""
        if len(group) < 2:
            return None
        r0, c0 = min(r for r, _ in group), min(c for _, c in group)
        box = Box(r0, c0, max(r for r, _ in group) - r0 + 1, max(c for _, c in group) - c0 + 1)
        kind = look.kind[next(iter(group))]
        if fits(box):
            if len(cells_of(box)) == 2 and all(look.share[at] < p["dense"] for at in group) and not (
                    group <= look.plain and look.continues(*sorted(group))):
                return None     # 꽉 찬 두 칸은 가장자리에 닿는 한 칸짜리 둘일 수 있다
            return [box] if joined(box, group, kind) else None
        weakest = min(inside.values())
        rest = {k: v for k, v in inside.items() if v > weakest}
        out = []
        for part in _groups(group, rest):
            found = boxes(part, {k: v for k, v in rest.items() if k[0] in part})
            if found is None:
                return None
            out += found
        return out

    found = _sparse_boxes(look, blank, named | known, fits, log)
    sure = {at for b in found for at in cells_of(b)}
    links = {k: v for k, v in links.items() if not sure & set(k)}
    for group in _groups({at for pair in links for at in pair}, links):
        if group & named:
            continue
        inside = {k: v for k, v in links.items() if k[0] in group}
        for box in boxes(group, inside) or ():
            # 아이템으로 알아본 칸과 이어졌으면 확실하지 않다. 한 칸짜리일 수 없는 성긴 칸까지 품었으면 장비의 칸을 잘못 알아본 것이다
            if not group & known or any(look.share[at] >= p["sparse"] for at in cells_of(box)):
                found.append(box)
    used = {}
    for box in found:
        for at in cells_of(box):
            used[at] = used.get(at, 0) + 1
    found = [b for b in found if all(used[at] == 1 for at in cells_of(b))]      # 겹치면 확실하지 않다
    found = _halves(found, look, blank, fits)
    taken = {at for b in found for at in cells_of(b)}
    return sorted(_grown(b, look, blank, taken, fits) for b in found)


def _halves(found, look, blank, fits):
    """비스듬한 아이템이 네 칸이 만나는 점을 지나며 둘로 끊긴 것을 합친다. 둘을 감싸는 직사각형의 나머지 칸이 모두 같은
    바탕색뿐일 때만(그 칸들은 한 칸짜리일 수 없으므로 둘 중 하나의 것이고, 직사각형이 되려면 둘이 하나여야 한다)."""
    for a in found:
        for b in found:
            if a < b and a.row + a.rows == b.row and (a.col + a.cols == b.col or b.col + b.cols == a.col):
                col = min(a.col, b.col)
                box = Box(a.row, col, a.rows + b.rows, a.cols + b.cols)
                rest = set(cells_of(box)) - set(cells_of(a)) - set(cells_of(b))
                kinds = {look.kind.get(at) for at in cells_of(box)}
                if fits(box) and rest <= blank and len(kinds) == 1:
                    return _halves([o for o in found if o not in (a, b)] + [box], look, blank, fits)
    return found


def _grown(box, look, blank, taken, fits):
    """바탕색만 있는 줄이 옆에 남았으면 넣는다. 넣을 쪽이 하나일 때만."""
    r, c, h, w = box
    kind = look.kind[r, c]
    wider = [b for b in (Box(r - 1, c, h + 1, w), Box(r, c, h + 1, w), Box(r, c - 1, h, w + 1), Box(r, c, h, w + 1))
             if fits(b) and all(at in blank and at not in taken and look.kind[at] == kind
                                for at in set(cells_of(b)) - set(cells_of(box)))]
    if len(wider) != 1:
        return box
    taken.update(cells_of(wider[0]))
    return wider[0]


def _print_detail(look):
    name = lambda at: f"{at[0] + 1}-{at[1] + 1}"
    print(f"경계마다 잰 값(행-열. 폭은 끊기지 않고 건넌 가장 좁은 px, 경계에서 {look.reach}px까지. 바탕색이 다르거나 끊긴 경계는 뺌)")
    for a in sorted(look.kind):
        for b in ((a[0], a[1] + 1), (a[0] + 1, a[1])):
            width, gap = look.measure(a, b)
            if width:
                print(f"  {name(a)} | {name(b)}: 폭 {width}, 색 차이 {gap:.0f} -> {look.why_not(a, b) or '이어짐'}")
        for b in ((a[0] + 1, a[1] + 1), (a[0] + 1, a[1] - 1)):
            if look.kind.get(b) == look.kind[a] and look.corner(a, b, True):
                print(f"  {name(a)} / {name(b)}: 비스듬히 {look.corner(a, b, True)}px"
                      + ("" if look.corner(a, b) else " (색 다름)"))


def main(argv):
    import time

    from .capture import LocalGrid
    from .png import read_png

    detail, argv = "--detail" in argv, [a for a in argv if a != "--detail"]
    if len(argv) not in (6, 8):
        print("python -m tracker.large 그림.png x y 간격 열 행 [left top] [--detail]")
        return 1
    x, y, pitch = (float(v) for v in argv[1:4])
    cols, nrows, *cut = (int(v) for v in argv[4:])
    grid = LocalGrid(x, y, pitch, cols, nrows, *cut)
    rows = read_png(argv[0])[2]
    started = time.perf_counter()
    found = find(rows, grid)
    took = time.perf_counter() - started
    look = _Look(rows, grid, DEFAULTS)
    print("칸의 바탕색 비율(b, r: 바탕색, 빈 칸은 ----)")
    for r in range(nrows):
        print("  " + " ".join(f"{'br'[look.kind[r, c] % 2]}{look.share[r, c]:.2f}" if (r, c) in look.kind else "-----"
                              for c in range(cols)))
    if detail:
        _print_detail(look)
        find(rows, grid, log=print)
    for b in found:
        print(f"{b.row + 1}행 {b.col + 1}열부터 {b.cols}x{b.rows}칸")
    print(f"덩어리 {len(found)}개 · {took * 1000:.0f}ms (알아본 아이템 칸을 빼는 확인은 하지 않았다)")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
