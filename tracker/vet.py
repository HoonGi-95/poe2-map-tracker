"""아이콘 대조(vision)의 결과를 한 번 더 따진다. 틀리게 기록하는 것을 막고, 물을 필요가 없는 칸을 뺀다(docs/recognition.md "대조 결과 따지기").

- 붉은 바탕(unusable): 게임은 미확인이거나 지금 쓸 수 없는 아이템의 칸을 붉게 칠한다. 화폐류는 그런 상태가 없으므로, 붉은 칸은
  시세 아이콘과 뚜렷이 맞지 않는 한 보상도 모름도 아니고 뺀 것이다. 요구 사항이 있을 수 있는 젬과 닮았으면 빼지 않고 모름으로 둔다.
- 빈칸 같은 맞음(doubtful): 작고 어두운 아이콘은 장비의 거의 빈 조각에도 낮은 점수로 맞는다. 빈칸보다 나을 것이 없으면 모름으로 둔다.
- 닮은 아이콘(settle): 1·2위가 닮아 모름인데 개수 숫자의 자리를 정확히 알면, 평소에 가리는 자리에서 숫자 밖을 마저 보고 정한다.

watch에서는 불러오지 않는다.
"""
from . import marks, vision

KIND = "unusable"       # captures.excluded의 종류이자 captures.judged에 남길 것: 붉은 바탕을 가려 봤다
DOUBT = "doubt"         # captures.judged에 남긴다: 빈칸 같은 맞음을 가려 봤다
DEFAULTS = {
    "enabled": True,
    "red_min": 30,          # 바탕의 빨강이 이 이상이고
    "red_ratio": 2.2,       # 초록·파랑의 이 배 이상이면 붉은 바탕(실제 1080p: 붉은 42,2,2 / 푸른 2,2,29 / 빈칸 3,3,3)
    "keep_categories": ["LineageSupportGems", "UncutGems"],     # 이 분류와 닮은 붉은 칸은 빼지 않는다
    "empty_ratio": 0.85,    # 빈칸과의 비(vision.Matcher.emptiness)가 이보다 크면서
    "empty_score": 24,      # 점수도 이보다 나쁘면 빈칸 같은 맞음(실제: 점수 24 위에서 맞은 것의 비는 0.61 이하, 틀린 것은 1.13 이상)
    "red_empty_ratio": 0.5,     # 붉은 바탕에서는 더 엄하게: 시세 항목이 붉은 칸에 놓인 것을 본 적이 없다
    "settle_score": 36,     # 닮은 아이콘을 가를 때: 다시 잰 점수가 이 이하이고(실제: 맞은 것 32 이하, 목록에서 정답을 뺐을 때의 틀린 것 43 이상)
    "settle_margin": 8,     # 2위와 이만큼 차이가 나야 한다
}


def params(cfg):
    """설정 vet에 기본값을 채운 것. 껐으면 None. checked: 빈칸 같은 맞음과 닮은 아이콘을 볼 칸 크기들."""
    p = {**DEFAULTS, **(cfg.get("vet") or {})}
    return {**p, "checked": (cfg.get("marks_learn") or {}).get("checked_cells") or ()} if p["enabled"] else None


def background(rows, x0, y0, cell):
    """칸의 바탕색: 테두리에서 3~5픽셀(53px 기준) 안쪽 띠의 어두운 2/3의 가운데값. 아이콘은 띠까지 잘 오지 않고, 와도 대개 바탕보다 밝다."""
    lo, hi = round(3 * cell / 53), round(5 * cell / 53)
    band = []
    for y in range(lo, cell - lo):
        row = rows[y0 + y]
        for x in range(lo, cell - lo):
            if min(x, y, cell - 1 - x, cell - 1 - y) <= hi:
                i = 4 * (x0 + x)
                band.append((row[i], row[i + 1], row[i + 2]))
    band.sort(key=sum)
    band = band[:max(1, len(band) * 2 // 3)]
    return tuple(sorted(p[ch] for p in band)[len(band) // 2] for ch in range(3))


def is_red(rows, x0, y0, cell, p):
    if x0 < 0 or y0 < 0 or x0 + cell > len(rows[0]) // 4 or y0 + cell > len(rows):
        return False
    r, g, b = background(rows, x0, y0, cell)
    return r >= p["red_min"] and r >= p["red_ratio"] * max(g, b, 1)


def doubtful(rows, x0, y0, cell, matcher, key, score, shift, p, red=False):
    """아이콘 key로 알아본 것이 빈칸 같은 맞음인가. (x0, y0): 격자의 칸 자리."""
    if score <= p["empty_score"]:
        return False
    x, y = x0 + shift[0], y0 + shift[1]
    if x < 0 or y < 0 or x + cell > len(rows[0]) // 4 or y + cell > len(rows):
        return False
    return matcher.emptiness(vision.cell_signature(rows, x, y, cell), key) > p["red_empty_ratio" if red else "empty_ratio"]


def settle(rows, x0, y0, cell, matcher, match, reader, p):
    """닮은 아이콘 때문에 모름인 칸의 아이콘 키. 정하지 못하면 None."""
    if match.key or not match.best or match.best in matcher.excluded or match.score > p["settle_score"]:
        return None
    at = reader.count_box(rows, x0, y0) if hasattr(reader, "count_box") else None
    if at is None:
        return None
    x, y = x0 + match.shift[0], y0 + match.shift[1]
    if x < 0 or y < 0 or x + cell > len(rows[0]) // 4 or y + cell > len(rows):
        return None
    keys = [key for _, key in matcher._lead(matcher.rank(vision.cell_signature(rows, x, y, cell)), vision.REFINE_TOP + 2)]
    g, right, bottom = vision.FINE, at[0] - match.shift[0], at[1] - match.shift[1]
    block = (cell - 1) // g
    skip = frozenset(i for i in vision._skip(g)
                     if i // g >= g * 9 / 13 or (1 + i // g * block < bottom and 1 + i % g * block < right))
    ranked = matcher.compare(vision.cell_signature(rows, x, y, cell, g), keys, cell, skip)
    if (len(ranked) < 2 or ranked[0][1] != match.best or ranked[0][0] > p["settle_score"]
            or ranked[1][0] - ranked[0][0] < p["settle_margin"]):
        return None
    return match.best


def look(rows, grid, row, col, match, matcher, reader, p):
    """대조 결과 하나를 따져 고친 Match. 뺄 아이콘으로 알아본 것은 그대로 둔다. p: params(None이면 그대로)."""
    if p is None or match.key in matcher.excluded:
        return match
    x0, y0 = grid.origin(col, row)
    checked = marks.checked(p["checked"], grid.cell)
    if match.key:
        red = is_red(rows, x0, y0, grid.cell, p)
        if (checked or red) and doubtful(rows, x0, y0, grid.cell, matcher, match.key, match.score, match.shift, p, red):
            return vision.Match(None, match.best, match.score, match.margin, match.shift)
        return match
    key = settle(rows, x0, y0, grid.cell, matcher, match, reader, p) if checked else None
    return vision.Match(key, key, match.score, match.margin, match.shift) if key else match


def unusable(rows, grid, row, col, match, count, names, p):
    """따진 뒤에도 아이콘을 모르는 칸이 붉은 바탕의 뺄 칸인가. count: 읽은 개수(둘 이상이면 겹치는 아이템이라 빼지 않는다)."""
    if p is None or match.key or (count or 0) > 1:
        return False
    if any(item["category"] in p["keep_categories"] for item in names.get(match.best, ())):
        return False
    return is_red(rows, *grid.origin(col, row), grid.cell, p)
