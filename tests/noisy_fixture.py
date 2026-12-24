"""숫자가 찍힌 한 칸짜리와, 밝은 조각이 많은 장비·판이 섞인 가짜 캡처. 모두 코드로 그린다(게임에서 나온 것이 아니다).

장비는 large_fixture의 모양에 밝은 줄(자루의 빛나는 부분), 박힌 점, 긁힌 자국을 더한 것이라 개수 자리에 흰 조각이 자주 생긴다.
[숫자 알려 주기]가 이런 칸을 묻지 않는지 보는 데 쓴다(test_marks_learn.py)."""
from tracker.grid import Grid

from large_fixture import BLUE, EDGE_TO_EDGE, LARGE, RED, SMALL, _seg, picture, size
from made_glyphs import MADE

SHINE = (205, 205, 200)
DARK = (26, 22, 20)
COLORS = [(170, 90, 40), (60, 120, 190), (70, 150, 80), (150, 60, 140), (120, 120, 60)]


def pole(rng):
    """비스듬한 긴 무기: 어두운 자루에 밝은 줄이 끊겼다 이어졌다 한다. (칸 수, 그림)."""
    cols, rows = rng.choice([(1, 4), (2, 4), (2, 3), (1, 3)])
    x0, x1 = (rng.uniform(.1, .5), cols - rng.uniform(.1, .5)) if rng.random() < .8 else (cols / 2, cols / 2 + .02)
    if rng.random() < .5:
        x0, x1 = x1, x0
    half, streak, off = rng.uniform(.07, .16), rng.uniform(.018, .04), rng.uniform(-.03, .03)
    marks = []
    y = rng.uniform(.05, .3)
    while y < rows - .1:
        end = y + rng.uniform(.1, .5)
        marks.append((y, end))
        y = end + rng.uniform(.06, .3)
    at = lambda y: x0 + (x1 - x0) * y / rows

    def shape(x, y):
        d = _seg(x, y, at(.1), .1, at(rows - .1), rows - .1)
        if _seg(x, y, at(.1) + off, .1, at(rows - .1) + off, rows - .1) < streak and any(a < y < b for a, b in marks):
            return SHINE
        return DARK if d < half else None
    return (cols, rows), shape


def studded(rng):
    """밝은 점과 긁힌 자국이 있는 장비(large_fixture의 모양)."""
    name = rng.choice([n for n in LARGE if "lance" not in n])
    (cols, rows), base = LARGE[name]
    marks = scratches(rng, cols, rows, 5)

    def shape(x, y):
        c = base(x, y)
        return c and (SHINE if marks(x, y) else tuple(v // 3 for v in c))
    return (cols, rows), shape


def scratches(rng, cols, rows, n):
    """칸마다 n개쯤의 짧은 밝은 획."""
    segs = []
    for _ in range(n * cols * rows):
        x, y = rng.uniform(0, cols), rng.uniform(0, rows)
        segs.append((x, y, x + rng.uniform(-.2, .2), y + rng.uniform(-.25, .25) + .01, rng.uniform(.015, .04)))
    return lambda x, y: any(_seg(x, y, *s[:4]) < s[4] for s in segs)


def plate(rng):
    """한 칸짜리 판(서판·경로석처럼 개수가 없는 것). 긁힌 자국이 개수 자리에 걸린다."""
    marks = scratches(rng, 1, 1, 6)
    return (1, 1), lambda x, y: None if abs(x - .5) > .42 or abs(y - .5) > .42 else SHINE if marks(x, y) else (45, 40, 34)


def stretched(rows, cell):
    """글자 모양을 칸 크기 cell에 맞춰 가장 가까운 이웃으로 늘이거나 줄인다."""
    if cell == 53:
        return rows
    w, h = max(2, round(len(rows[0]) * cell / 53)), max(2, round(len(rows) * cell / 53))
    return ["".join(rows[y * len(rows) // h][x * len(rows[0]) // w] for x in range(w)) for y in range(h)]


def scene(rng, cell=53, cols=12, rows=5, counts=None, equipment=4, plates=3, letters=MADE, red=.4, noise=0, edge=0, slip=(0, 0),
          known=()):
    """캡처 한 장: (그림 행, Grid, {(행, 열): 개수 글자}, {장비 칸}, {판 칸}).
    counts: 찍을 개수들(None이면 빈 자리의 절반쯤을 1~3자리로). edge: 아이콘이 칸 가장자리에 닿는 한 칸짜리의 비율.
    known: [(행, 열, 크기와 그림, 바탕)] 이 자리에 이 장비를 둔다(캡처마다 같은 자리에 있는 것)."""
    grid = Grid(8, 8, cell, cols, rows)
    used, items, shapes = set(), [], {}
    where = {"equipment": set(), "plates": set()}

    def put(kind, row, col, made, bg):
        (w, h), shape = made
        at = {(row + r, col + c) for r in range(h) for c in range(w)}
        if at & used or max(r for r, _ in at) >= rows or max(c for _, c in at) >= cols:
            return False
        used.update(at)
        where[kind] |= at
        name = f"{kind}{len(shapes)}"
        shapes[name] = made
        items.append((row, col, name, bg, None))
        return True

    for row, col, made, bg in known:
        put("equipment", row, col, made, bg)
    for kind, n in (("equipment", equipment), ("plates", plates)):
        for _ in range(n):
            made = plate(rng) if kind == "plates" else rng.choice([pole, pole, studded])(rng)
            bg = RED if rng.random() < red else BLUE
            any(put(kind, rng.randrange(rows), rng.randrange(cols), made, bg) for _ in range(40))
    free = [(r, c) for r in range(rows) for c in range(cols) if (r, c) not in used]
    rng.shuffle(free)
    if counts is None:
        counts = [str(rng.choice([rng.randint(1, 9), rng.randint(10, 99), rng.randint(100, 999)])) for _ in range(len(free) // 2)]
    truth = dict(zip(free, counts))
    for at in truth:
        icon = EDGE_TO_EDGE if rng.random() < edge else rng.choice(list(SMALL))
        items.append((*at, icon, RED if rng.random() < red * .3 else BLUE, rng.choice(COLORS)))
    LARGE.update(shapes)
    try:
        px = [bytearray(r) for r in picture(grid, items, noise and (lambda: rng.randint(-noise, noise)), slip)]
    finally:
        for name in shapes:
            del LARGE[name]
    for (row, col), text in truth.items():
        x, y = grid.origin(col, row)
        x, y = x + slip[0] + round(4 * cell / 53), y + slip[1] + round(4 * cell / 53)
        for ch in text:
            glyph = stretched(letters.glyphs[ch], cell)
            for dy, line in enumerate(glyph):
                for dx, c in enumerate(line):
                    if c in "#.":
                        px[y + dy][4 * (x + dx):4 * (x + dx) + 3] = bytes((240, 240, 236) if c == "#" else (0, 0, 0))
            x += len(glyph[0]) - letters.overlap
    return [bytes(r) for r in px], grid, truth, where["equipment"], where["plates"]
