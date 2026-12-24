"""칸에 찍힌 글자를 기준 모양 없이 살핀다: 흰 획 덩어리와 그 둘레의 검은 테두리만 본다(marks.py와 marks_learn.py가 쓴다).

- components, outline: 이어진 획 덩어리와, 그 둘레가 검은 테두리인 비율. 게임은 글자마다 검은 테두리를 두르므로
  글자는 아이콘의 흰 부분과 이어지지 않고, 테두리가 있는 덩어리로 남는다.
- letters: 글자처럼 보이는 덩어리들.
- anything: 어떤 자리에 글자일 수 있는 것이 있는지. 기준 모양에 없는 숫자를 못 보고 지나치지 않게 한다(marks.MarkReader의 careful).
- roman: 등급 표시(I, V, X)를 배우지 않고 읽는다. 세 글자의 생김새 규칙일 뿐 게임 화면에서 뽑은 모양이 아니다.
  확실하지 않으면 None(모름).

획(ink)과 테두리(dark)는 영역 안의 (x, y) 집합으로 받는다.
"""
OUTLINE = 0.3       # 테두리가 이 비율 이상이면 글자일 수 있는 덩어리(실제 53px 글자는 0.47~0.91)
OUTLINE_SURE = 0.6  # 등급 글자로 읽으려면 이 이상
CRISP = 0.55        # 또렷한 픽셀만 볼 때(marks.CRISP_*) 글자로 볼 테두리 비율. 실제 1080p 캡처에서 글자는 0.73~1.0, 아이콘 조각은 0.38 아래
CRISP_TRACE = 0.4   # 또렷한 픽셀만 볼 때 글자가 '없다'고 하려면 테두리 비율이 이보다 낮은 덩어리뿐이어야 한다
LOW = 0.5           # 글자 높이의 이 배보다 낮은 덩어리는 글자로 보지 않는다
TRACE = 0.15        # 글자가 '없다'고 하려면 테두리 비율이 이보다 낮은 덩어리뿐이어야 한다(작은 글자는 테두리가 끊겨 보인다)
CRUMBS = 0.07       # 끊긴 글자: 테두리 있는 덩어리들의 획을 모아 글자 높이 제곱의 이 배 이상이면 글자가 있을 수 있다(실제 글자는 0.15~0.31)


def components(ink, corners=True):
    """8방향으로 이어진 획 덩어리들. corners가 False면 4방향(또렷한 픽셀만 볼 때: 테두리의 모서리 너머 아이콘과 이어지지 않는다)."""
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
                    if not corners and dx and dy:
                        continue
                    q = (x + dx, y + dy)
                    if q in ink and q not in seen:
                        seen.add(q)
                        comp.add(q)
                        stack.append(q)
        out.append(comp)
    return out


def outline(ink, dark, w, h, pixels):
    """덩어리 둘레(4방향 이웃 중 획이 아닌 픽셀) 중 검은 테두리의 비율. 영역(w x h) 밖은 세지 않는다."""
    ring = {(x + dx, y + dy) for x, y in pixels for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))}
    ring = {(x, y) for x, y in ring - ink if 0 <= x < w and 0 <= y < h}
    return sum(1 for p in ring if p in dark) / len(ring) if ring else 0.0


def box(pixels):
    xs, ys = [p[0] for p in pixels], [p[1] for p in pixels]
    return min(xs), min(ys), max(xs), max(ys)


def letters(comps, ink, dark, w, h, height):
    """글자처럼 보이는 덩어리들 [(상자, 픽셀들, 테두리 비율)], 왼쪽부터. height: 글자 획의 높이(px)."""
    out = []
    for c in comps:
        b = box(c)
        if b[3] - b[1] + 1 < height * LOW:
            continue
        rate = outline(ink, dark, w, h, c)
        if rate >= OUTLINE:
            out.append((b, c, rate))
    return sorted(out, key=lambda t: t[0])


def crisp(ink, dark, w, h, height):
    """또렷한 픽셀만의 획·테두리에 온전한 글자(닿은 글자들일 수도 있다)가 하나라도 있는지. 있으면 이 화면의 글자는 또렷한 픽셀만으로 가려진다."""
    for c in components(ink, False) + components(ink):      # 획이 모서리로만 이어진 글자(3 등)는 8방향으로 봐야 온전하다
        x0, y0, x1, y1 = box(c)
        if (0.75 * height <= y1 - y0 + 1 <= 1.25 * height and x1 - x0 + 1 <= height * 4 and len(c) >= 0.12 * height ** 2
                and x0 > 0 and y0 > 0 and x1 < w - 1 and y1 < h - 1 and outline(ink, dark, w, h, c) >= CRISP):
            return True
    return False


def anything(comps, ink, dark, w, h, height, lo, hi, trace=TRACE):
    """x가 lo~hi인 자리에 걸친 덩어리들 가운데 글자일 수 있는 것이 있는지. 획이 끊겨 조각난 글자도 있다고 본다."""
    crumbs = 0
    for c in comps:
        b = box(c)
        if b[2] < lo or b[0] > hi or outline(ink, dark, w, h, c) < trace:
            continue
        crumbs += len(c)
        if b[3] - b[1] + 1 >= height * LOW or crumbs >= CRUMBS * height ** 2:
            return True
    return False


def _runs(pixels, b):
    """행마다 이어진 획의 [(시작, 끝)]."""
    rows = []
    for y in range(b[1], b[3] + 1):
        xs = sorted(x for x, py in pixels if py == y)
        runs = []
        for x in xs:
            if runs and x == runs[-1][1] + 1:
                runs[-1][1] = x
            else:
                runs.append([x, x])
        rows.append(runs)
    return rows


def _roman_letter(pixels, b, rate):
    """덩어리 하나가 I, V, X 중 무엇인지. 아니거나 확실하지 않으면 None."""
    w, h = b[2] - b[0] + 1, b[3] - b[1] + 1
    if rate < OUTLINE_SURE:
        return None
    rows = _runs(pixels, b)
    if any(not 1 <= len(r) <= 2 for r in rows):
        return None
    if w <= 0.35 * h:       # I: 곧은 세로 막대
        return "I" if all(len(r) == 1 and r[0][1] - r[0][0] + 1 >= w - (w > 3) for r in rows) else None
    if not 0.55 * h <= w <= 1.2 * h:
        return None
    # V와 X: 위는 두 획으로 벌어져 있고, 내려가며 모인다. V는 끝까지 모이고 X는 다시 벌어진다
    third = max(2, round(h / 3))
    two = [len(r) == 2 for r in rows]
    if sum(two[:third]) < third - 1:
        return None
    width = [r[-1][1] - r[0][0] + 1 for r in rows]      # 행마다 바깥 끝 사이
    middle = (b[0] + b[2]) / 2
    waist = min(range(h), key=lambda y: (width[y], abs(y - h / 2)))
    if max(width[:third]) < 0.85 * w or width[waist] > 0.6 * w:
        return None
    if any(abs((r[0][0] + r[-1][1]) / 2 - middle) > 0.2 * w + 1 for r in rows[1:-1]):
        return None         # 좌우로 치우쳤다(4, 7 같은 숫자)
    down = all(width[y + 1] <= width[y] + 1 for y in range(1, waist))
    if not down:
        return None
    if not any(two[-2:]) and sum(two[: h // 2]) >= h // 2 - 1 and width[-2] <= 0.55 * w and width[-1] <= 0.55 * w:
        return "V"
    if (sum(two[-third:]) >= third - 1 and max(width[-third:]) >= 0.85 * w and 0.25 * h <= waist <= 0.75 * h
            and not all(two) and all(width[y + 1] >= width[y] - 1 for y in range(waist, h - 2))):
        return "X"
    return None


def roman(ink, dark, w, h, height, right, scale, trace=TRACE):
    """등급 표시를 읽는다. '' 표시 없음, "II"·"XVII" 같은 글, 확실하지 않으면 None.
    height: 글자 획의 높이, right: 끝 글자의 오른쪽 끝(테두리 포함)이 놓일 수 있는 범위(영역 기준 x), scale: 53px 대비 크기."""
    slack, gap, look = max(1, round(2 * scale)), max(1, round(3 * scale)), max(1, round(7 * scale))
    comps = components(ink, trace != CRISP_TRACE)     # 또렷한 픽셀만 볼 때는 모서리로만 닿은 밝은 그림을 글자에 붙이지 않는다
    seen = letters(comps, ink, dark, w, h, height)
    last = next((i for i in range(len(seen) - 1, -1, -1) if right[0] - slack <= seen[i][0][2] + 2 <= right[1] + slack), None)
    if last is None:
        return None if anything(comps, ink, dark, w, h, height, right[0] - height * 0.8, right[1] + slack, trace) else ""
    if last + 1 < len(seen):        # 끝 글자보다 오른쪽에 또 있다
        return None
    text, prev, used = "", None, []
    for b, pixels, rate in reversed(seen[:last + 1]):
        if prev is not None and prev[0] - b[2] - 1 > gap:
            if prev[0] - b[2] - 1 <= look:
                return None         # 조금 떨어진 곳에 글자 같은 것이 더 있다
            break
        tall = b[3] - b[1] + 1
        letter = _roman_letter(pixels, b, rate) if 0.75 * height <= tall <= 1.25 * height else None
        if letter is None or (prev is not None and (abs(prev[1] - b[1]) > 1 + scale or abs(prev[3] - b[3]) > 1 + scale)):
            return None
        text, prev = letter + text, b
        used.append(pixels)
    rest = [c for c in comps if c not in used]
    if anything(rest, ink, dark, w, h, height, prev[0] - look, w, trace):      # 읽은 글자 옆에 조각난 글자가 남았을 수 있다
        return None
    return text
