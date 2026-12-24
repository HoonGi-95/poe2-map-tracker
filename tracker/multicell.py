"""여러 칸짜리 시세 아이템 알아보기(사용자 결정 2026-12-25). 분석할 때만 쓴다(watch는 불러오지 않는다).

여러 칸 덩어리(large.find)는 장비로 보고 뺀다. 그 전에 여러 칸짜리 시세 아이콘과 그림을 견주고 충분히 맞을 때만 그 아이템으로 본다. 틀리게 넣느니 빼는 쪽이다.
- 아이템의 칸 수는 받아 둔 아이콘의 크기에서 얻는다(한 칸 = 설정 icon_px, 64px). 가로와 세로가 모두 그 배수이고 한 칸보다 큰
  것만이다. 배수가 아닌 아이콘은 칸 수를 알 수 없으므로 여기서 다루지 않는다.
- 점수는 vision과 같은 뜻이다: 작은 블록의 평균 색 차이(r+g+b)의 평균. 불투명한 블록은 아이콘의 색과, 투명한 블록은 덩어리의
  바탕색과 견준다. 거의 투명한 아이콘은 빈 바탕과도 점수가 낮으므로(왕의 머리 27), 빈 바탕일 때 점수의 item_max_flat배보다
  좋아야 한다. 크기 몇 가지와 자리를 옮겨 가며 가장 잘 맞는 것을 쓴다.
"""
from . import marks
from .vision import CLEAR, OPAQUE, Match

KIND = "multi"          # captures.judged에 남긴다: 덩어리를 여러 칸짜리 시세 아이콘과 견줘 봤다
DEFAULTS = {"icon_px": 64, "item_max_score": 30.0, "item_min_margin": 15.0, "item_max_flat": 0.5, "checked": None}
SCALES = (1.0, 0.98, 1.02, 0.96)    # 덩어리 크기 대비 아이콘 크기
BASE = 53
BLOCK, STEP, REACH = 4, 2, 4        # 칸 53px에서 블록의 한 변, 블록 안에서 건너뛰며 볼 간격, 옮겨 볼 거리(px)
GIVE_UP = 2.0                       # 첫 크기의 점수가 기준의 이 배보다 나쁘면 다른 크기는 보지 않는다
GLANCE, GLANCE_SKIP = 2.5, 5        # 자리를 옮기지 않고 블록 GLANCE_SKIP개에 하나만 본 점수가 기준의 이 배보다 나쁘면 더 보지 않는다


def cells_of_icon(size, unit=64):
    """아이콘 크기 (w, h)가 차지하는 (열, 행). 한 칸이거나 알 수 없으면 None."""
    w, h = size
    return (w // unit, h // unit) if w > 0 and h > 0 and not w % unit and not h % unit and w * h > unit * unit else None


def _shrink(rows, w, h, width, height):
    """아이콘을 width x height로. 픽셀마다 (r, g, b, 불투명도)이고 색은 불투명도를 곱한 평균이다."""
    out = []
    for y in range(height):
        y0, y1 = y * h // height, max((y + 1) * h // height, y * h // height + 1)
        line = []
        for x in range(width):
            x0, x1 = x * w // width, max((x + 1) * w // width, x * w // width + 1)
            r = g = b = a = 0
            for row in rows[y0:y1]:
                for i in range(4 * x0, 4 * x1, 4):
                    al = row[i + 3]
                    r, g, b, a = r + row[i] * al, g + row[i + 1] * al, b + row[i + 2] * al, a + al
            n = (y1 - y0) * (x1 - x0)
            line.append((r / n, g / n, b / n, a / n))
        out.append(line)
    return out


class _Blocks:
    """한 크기로 줄인 아이콘의 블록들: [(견줄 픽셀 자리들, 색)]. 색이 None이면 투명한 블록(바탕색과 견줌)."""

    def __init__(self, icon, block, step):
        self.width, self.height, self.blocks = len(icon[0]), len(icon), []
        for by in range(0, self.height - block + 1, block):
            for bx in range(0, self.width - block + 1, block):
                at = [(x, y) for y in range(by, by + block, step) for x in range(bx, bx + block, step)]
                r, g, b, a = (sum(icon[y][x][ch] for x, y in at) for ch in range(4))
                if a >= OPAQUE * len(at):
                    self.blocks.append((at, (r / a, g / a, b / a)))
                elif a <= CLEAR * len(at):
                    self.blocks.append((at, None))

    def flat(self, background):
        """그 자리에 아무것도 없고 바탕뿐일 때의 점수."""
        return sum(sum(abs(a - b) for a, b in zip(c, background)) for _, c in self.blocks if c) / max(1, len(self.blocks))

    def score(self, rows, x0, y0, background, skip=1):
        if y0 < 0 or x0 < 0 or y0 + self.height > len(rows) or x0 + self.width > len(rows[0]) // 4 or not self.blocks:
            return 999.0
        total, blocks = 0, self.blocks[::skip]
        for at, color in blocks:
            r = g = b = 0
            for x, y in at:
                row, i = rows[y0 + y], 4 * (x0 + x)
                r, g, b = r + row[i], g + row[i + 1], b + row[i + 2]
            n, c = len(at), color or background
            total += abs(r / n - c[0]) + abs(g / n - c[1]) + abs(b / n - c[2])
        return total / len(blocks)


class MultiMatcher:
    def __init__(self, icons, load_icon, params=None, shared=()):
        """icons: {아이콘 키: (열, 행)}. load_icon(key) -> (w, h, rows). shared: 여러 아이템이 함께 쓰는 아이콘들. 무엇인지 정할 수
        없으므로 맞아도 아이템으로 보지 않는다. params의 checked: 이 칸 크기들에서만 본다(marks.checked). None이면 가리지 않는다."""
        self.shared = set(shared)
        self.p = {**DEFAULTS, **{k: v for k, v in (params or {}).items() if k in DEFAULTS}}
        self.icons, self.load_icon = icons, load_icon
        self._ready = {}

    def usable(self, grid):
        return self.p["checked"] is None or marks.checked(self.p["checked"], grid.cell)

    def sizes(self):
        return set(self.icons.values())

    def _blocks(self, key, width, height, block):
        if (key, width, height) not in self._ready:
            w, h, rows = self.load_icon(key)
            self._ready[key, width, height] = _Blocks(_shrink(rows, w, h, width, height), block, STEP if block > STEP else 1)
        return self._ready[key, width, height]

    def match(self, rows, grid, box):
        """덩어리 box(large.Box)와 칸 수가 같은 아이콘 가운데 맞는 것. 없거나 확실하지 않으면 key가 None인 Match."""
        keys = sorted(k for k, size in self.icons.items() if size == (box.cols, box.rows))
        if not keys:
            return Match(None, None, 999.0, 0.0)
        (x0, y0), (x1, y1) = grid.origin(box.col, box.row), grid.origin(box.col + box.cols, box.row + box.rows)
        s = grid.cell / BASE
        block, reach, edge = max(2, round(BLOCK * s)), max(1, round(REACH * s)), max(1, round(3 * s))
        inside = sorted((tuple(row[i:i + 3]) for row in rows[max(0, y0 + edge):y1 - edge:3]
                         for i in range(4 * max(0, x0 + edge), min(4 * (x1 - edge), len(row)), 12)), key=sum)
        if not inside:
            return Match(None, None, 999.0, 0.0)
        background = inside[len(inside) // 20]
        found = []
        for key in keys:
            best, limit = 999.0, 0.0
            for scale in SCALES:
                if best < 999 and best > self.p["item_max_score"] * GIVE_UP:
                    break
                width, height = round((x1 - x0) * scale), round((y1 - y0) * scale)
                blocks = self._blocks(key, width, height, block)
                limit = limit or min(self.p["item_max_score"], blocks.flat(background) * self.p["item_max_flat"])
                left, top = x0 + (x1 - x0 - width) // 2, y0 + (y1 - y0 - height) // 2
                if best == 999 and blocks.score(rows, left, top, background, GLANCE_SKIP) > self.p["item_max_score"] * GLANCE:
                    break
                best = min(best, _climb(lambda dx, dy: blocks.score(rows, left + dx, top + dy, background), reach))
            found.append((best, key, limit))
        found.sort()
        score, best, limit = found[0]
        margin = found[1][0] - score if len(found) > 1 else 999.0
        ok = best not in self.shared and score <= limit and margin >= self.p["item_min_margin"]
        return Match(best if ok else None, best, score, margin)


def _climb(score, reach):
    """(0, 0)에서 시작해 나아지는 쪽으로 한 픽셀씩 옮겨 간 가장 낮은 점수."""
    seen = {}

    def at(p):
        if p not in seen:
            seen[p] = score(*p)
        return seen[p]
    here = (0, 0)
    while True:
        near = [(here[0] + dx, here[1] + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                if max(abs(here[0] + dx), abs(here[1] + dy)) <= reach]
        best = min(near, key=lambda p: (at(p), abs(p[0]) + abs(p[1])))
        if best == here:
            return at(here)
        here = best


def pick(rows, grid, boxes, matcher, unread=(), known=(), named=()):
    """시세 아이템을 찾아 장비와 가른다: ([장비 Box], [(Box, Match)]).
    boxes: large.find가 찾은 덩어리들. unread: 아이템으로 알아보지 못한 칸들. known, named: 알아본 칸들과 사용자가 정한 칸들.
    덩어리의 경계만 믿지 않는다(그림 안에서 색이 크게 바뀌면 둘로 갈리거나 못 찾는다). 덩어리나 unread의 칸이 든 자리마다
    아이콘의 칸 수만큼 견줘 보고, 맞는 것이 겹치면 가장 잘 맞는 것을 쓴다. 아이템과 겹치는 덩어리는 장비로 세지 않는다."""
    from . import large
    if matcher is None or not matcher.usable(grid):
        return list(boxes), []
    keep = set(known) | set(named)
    busy = (set(unread) | {at for b in boxes for at in large.cells_of(b)}) - keep
    found = []
    for cols, nrows in sorted(matcher.sizes()):
        for row in range(grid.rows - nrows + 1):
            for col in range(grid.cols - cols + 1):
                box = large.Box(row, col, nrows, cols)
                area = set(large.cells_of(box))
                if area & keep or not area & busy:
                    continue
                match = matcher.match(rows, grid, box)
                if match.key:
                    found.append((match.score, box, match))
    items, taken = [], set()
    for _, box, match in sorted(found, key=lambda f: f[:2]):
        area = set(large.cells_of(box))
        if not area & taken:
            taken |= area
            items.append((box, match))
    return [b for b in boxes if not taken & set(large.cells_of(b))], items


def count_of(rows, grid, box, spec):
    """시세 아이템의 개수. 여러 칸짜리는 겹쳐지지 않는다고 보고 1. 첫 칸의 개수 자리에 숫자가 또렷이 보이면 모름(None)이고,
    이 그림의 어느 칸에서도 숫자가 또렷이 보이지 않으면 숫자가 없다는 것도 믿을 수 없으므로(흐린 화면) 역시 모름이다."""
    from . import large
    seen = large.numbered(rows, grid, spec, [(r, c) for r in range(grid.rows) for c in range(grid.cols)])
    return 1 if seen and (box.row, box.col) not in seen else None
