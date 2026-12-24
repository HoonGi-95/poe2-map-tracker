"""여러 칸짜리 아이템 시험용 가짜 화면. 그림은 모두 코드로 그린다(게임에서 나온 것이 아니다).
칸 바탕색과 경계선은 실제 캡처에서 잰 값(docs/recognition.md "여러 칸짜리 아이템 빼기")을 따른다."""
import math

BLUE, RED, EMPTY, LINE = (2, 2, 29), (43, 2, 2), (4, 4, 4), (62, 56, 46)


def _seg(x, y, x1, y1, x2, y2):
    """점과 선분의 거리."""
    dx, dy = x2 - x1, y2 - y1
    t = max(0, min(1, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
    return math.hypot(x - x1 - t * dx, y - y1 - t * dy)


# 이름: ((열, 행), 그림(x, y) -> 색 | None). x, y는 칸 단위(0~열, 0~행)
WOOD, STEEL, GOLD = (120, 84, 50), (150, 155, 165), (190, 150, 70)
LARGE = {
    "bow": ((2, 4), lambda x, y: WOOD if abs(math.hypot(x - 2.6, (y - 2) * .95) - 1.95) < .13 and x < 1.75
            else (170, 170, 160) if abs(x - 1.62) < .04 and .4 < y < 3.6 else None),
    "staff": ((2, 3), lambda x, y: GOLD if math.hypot(x - 1.5, y - .5) < .36 else
              WOOD if _seg(x, y, .3, 2.8, 1.5, .5) < .09 else None),
    "helmet": ((2, 2), lambda x, y: STEEL if ((x - 1) / .78) ** 2 + ((y - 1.05) / .82) ** 2 < 1 else None),
    "spear": ((2, 4), lambda x, y: STEEL if _seg(x, y, 1.45, .7, 1.7, .2) < .16 else
              WOOD if _seg(x, y, .3, 3.8, 1.5, .6) < .07 else None),
    "sword": ((1, 3), lambda x, y: STEEL if abs(x - .5) < .11 and .15 < y < 2.2 else
              GOLD if abs(y - 2.25) < .08 and abs(x - .5) < .33 else WOOD if abs(x - .5) < .08 and 2.2 < y < 2.8 else None),
    "belt": ((2, 1), lambda x, y: WOOD if abs(y - .5) < .17 and .1 < x < 1.9 else None),
    "armour": ((2, 3), lambda x, y: STEEL if abs(x - 1) < .78 - .12 * math.sin(y * 2) and .12 < y < 2.88 else None),
    "shield": ((2, 3), lambda x, y: GOLD if ((x - 1) / .88) ** 2 + ((y - 1.5) / 1.38) ** 2 < 1 else None),
}


def lance(top=1.05, wood=.055, blade=.13, flip=False, color=WOOD):
    """가늘고 비스듬한 창 2x4. 자루는 거의 한 줄(왼쪽 열)로 올라가고 날만 옆 칸에 걸친다. 칸마다 바탕색 0.8~1.0.
    top: 자루 끝의 x, wood·blade: 자루와 날의 반폭(칸), flip: 좌우를 뒤집음."""
    def shape(x, y):
        x = 2 - x if flip else x
        near_tip = (1.35 - y) / .9 if y > .5 else (y - .05) / .45
        if _seg(x, y, top - .08, 1.05, top + .3, .2) < blade * min(1, max(.15, near_tip)):
            return STEEL
        return color if _seg(x, y, .35, 3.85, top, 1.0) < wood else None
    return (2, 4), shape


LANCES = {"lance": lance(), "thin lance": lance(wood=.03, blade=.1), "thinnest lance": lance(wood=.02, blade=.08),
          "dark lance": lance(color=(34, 24, 20)), "flipped lance": lance(flip=True), "right lance": lance(1.2),
          "left lance": lance(.85)}
LARGE.update(LANCES)
SMALL = {       # 한 칸짜리. 칸 가장자리에 닿지 않는다
    "orb": lambda x, y: math.hypot(x - .5, y - .5) < .36,
    "big": lambda x, y: math.hypot(x - .5, y - .5) < .44,
    "square": lambda x, y: abs(x - .5) < .41 and abs(y - .5) < .41,
    "ring": lambda x, y: .2 < math.hypot(x - .5, y - .5) < .33,
    "shard": lambda x, y: abs(x + y - 1) < .13 and .15 < x < .85,
    "flat": lambda x, y: abs(x - .5) < .43 and abs(y - .5) < .15,
}
EDGE_TO_EDGE = lambda x, y: abs(x - .5) < .5 and abs(y - .5) < .42      # 가장자리에 닿는 한 칸짜리(실제로는 못 봄)


def size(name):
    return LARGE[name][0]


def picture(grid, items, noise=None, slip=(0, 0), extra=8):
    """items: [(행, 열, 이름, 바탕색, 색)]. 색은 한 칸짜리만 쓴다. slip: 그림이 격자에서 어긋난 양(px).
    noise(): 채널에 더할 값. 한 칸짜리 이름 대신 함수를 줘도 된다."""
    n = grid.cell
    x1, y1 = grid.origin(grid.cols, grid.rows)
    w, h = x1 + extra, y1 + extra
    px = [[EMPTY] * w for _ in range(h)]
    ox, oy = slip

    def put(x, y, color):
        if 0 <= x < w and 0 <= y < h:
            px[y][x] = color

    for row, col, name, bg, color in items:
        (cols, rows), shape = LARGE[name] if name in LARGE else ((1, 1), SMALL.get(name, name))
        x0, y0 = grid.origin(col, row)
        xe, ye = grid.origin(col + cols, row + rows)
        for y in range(y0, ye):
            for x in range(x0, xe):
                c = shape((x - x0 + .5) / n, (y - y0 + .5) / n)
                if c:
                    base = c if name in LARGE or color is None else color      # color가 None이면 함수가 색을 준다
                    shade = 1 - .3 * ((x * 7 + y * 3) % 11) / 11       # 무늬
                    if name in LARGE:       # 넓게 바뀌는 명암(칸마다 그림이 다르게)
                        shade *= .8 + .2 * math.sin((x - x0) / n * 2.3 + (y - y0) / n * 1.7)
                    c = tuple(int(v * shade) for v in base)
                put(x + ox, y + oy, c or bg)
    for c in range(grid.cols + 1):
        x = grid.origin(c, 0)[0] + ox
        for y in range(grid.origin(0, 0)[1], y1 + 1):
            put(x, y + oy, tuple((a + b) // 2 for a, b in zip(LINE, px[min(y, h - 1)][min(max(x, 0), w - 1)])))
    for r in range(grid.rows + 1):
        y = grid.origin(0, r)[1] + oy
        for x in range(grid.origin(0, 0)[0], x1 + 1):
            put(x + ox, y, tuple((a + b) // 2 for a, b in zip(LINE, px[min(max(y, 0), h - 1)][min(x, w - 1)])))
    if noise:
        px = [[tuple(min(255, max(0, v + noise())) for v in c) for c in line] for line in px]
    return [bytes(v for c in line for v in (*c, 255)) for line in px]
