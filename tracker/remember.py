"""사용자가 한 번 답한 그림을 기억해 다시 묻지 않는다(사용자 결정 2026-12-25, docs/recognition.md "답한 그림 기억하기").

알아보지 못한 칸에 사용자가 아이템을 정하거나 '보상 아님'으로 치우면 그 칸의 그림을 answers 표에 두고, 다음 분석부터 아이콘을 알아보지
못한 칸이 그 그림과 거의 같으면 같은 답으로 처리한다. 답은 편집 기록에서 뽑으므로(sync) 이미 쌓인 답도 들어가고 되돌린 편집은 빠진다.

- 숫자와 등급 글자(회색 획과 검은 테두리)는 비교에서 뺀다. 같은 아이템의 다른 수가 같은 그림이 된다. 개수는 기억하지 않고 늘 읽는다.
- 같은 그림도 칸마다 1픽셀 안에서 어긋나 그려지므로 1/4픽셀씩 옮겨 가며 견준다.
- 헷갈리면 쓰지 않는다: 답이 서로 다른 기억이 함께 맞거나, 그만큼 닮은 다른 시세 아이콘이 있으면 모름으로 둔다.

watch에서는 불러오지 않는다.
"""
import json
import os
import zlib

from . import marks
from .capture import LocalGrid
from .png import encode_png, read_png

KIND = "remembered"     # captures.excluded의 종류: 전에 '보상 아님'으로 답한 그림
OUT = "out"             # answers.kind: 보상 아님
ITEM = "item"           # answers.kind: 아이템을 정함
DEFAULTS = {
    "enabled": True,
    "max_mean": 12,         # 견준 블록들의 색 차이(빨강+초록+파랑)의 평균이 이 이하이고
    "max_worst": 30,        # 나쁜 쪽 5%의 경계도 이 이하면 같은 그림(실제: 다른 그림은 가장 가까운 것이 평균 14.5, 경계 43)
    "min_blocks": 36,       # 견줄 그림이 이만큼은 있어야 한다(12x12 블록 중). 거의 빈 칸은 기억하지 않는다
    "max_score": 36,        # 보상 아님인 칸이 시세 아이콘과 이만큼 닮았으면 그 아이콘의 둘레도 본다
    "min_share": 0.5,       # 그림이 있는 블록 가운데 숫자에 가리지 않은 몫
    "twin": 2.0,            # 닮은 다른 시세 아이콘이 이 배보다, 그리고 적어도
    "twin_mean": 8,         # 이만큼 멀어야 한다. 또는
    "twin_worst": 60,       # 나쁜 쪽 5%의 경계가 이만큼 다르면 된다(다른 아이콘이면 max_worst를 넘는다)
}
GRID = 12               # 칸을 나누는 블록 수(가로, 세로)
MARGIN = 3              # 옮겨 가며 견줄 때 칸 밖으로 읽는 양(px)
REACH = 8               # 옮기는 한계(1/4 px)
CONTENT = 30            # 바탕과 이만큼 다른 블록은 그림이 있는 블록


def params(cfg):
    """설정 remember에 기본값을 채운 것. 껐으면 None. checked: 쓰는 칸 크기들(실제 화면으로 확인한 것)."""
    p = {**DEFAULTS, **(cfg.get("remember") or {})}
    return {**p, "checked": (cfg.get("marks_learn") or {}).get("checked_cells") or ()} if p["enabled"] else None


def _letter(r, g, b):
    """숫자나 등급 글자일 수 있는 픽셀: 검은 테두리나 밝은 회색 획."""
    hi, lo = max(r, g, b), min(r, g, b)
    return hi <= 8 or (hi - lo <= 4 and lo >= 90)


def crop(rows, x0, y0, cell):
    """칸의 픽셀(RGB). 이미지 밖이면 None."""
    if x0 < 0 or y0 < 0 or x0 + cell > len(rows[0]) // 4 or y0 + cell > len(rows):
        return None
    out = bytearray()
    for y in range(y0, y0 + cell):
        line = rows[y][4 * x0:4 * (x0 + cell)]
        for i in range(0, len(line), 4):
            out += bytes(line[i:i + 3])
    return bytes(out)


class Table:
    """블록 평균을 어느 자리에서나 빨리 구하는 합 표. get(x, y) -> (r, g, b)."""

    def __init__(self, get, cell, margin=0):
        self.cell, self.margin = cell, margin
        n = cell + 2 * margin
        self.sums = [[(0, 0, 0, 0)] * (n + 1)]
        for y in range(n):
            above, line, r, g, b, t = self.sums[-1], [(0, 0, 0, 0)], 0, 0, 0, 0
            for x in range(n):
                p = get(x - margin, y - margin)
                r, g, b, t = r + p[0], g + p[1], b + p[2], t + _letter(*p)
                u = above[x + 1]
                line.append((u[0] + r, u[1] + g, u[2] + b, u[3] + t))
            self.sums.append(line)
        self._done = {}

    def blocks(self, dx=0, dy=0):
        """(dx, dy)/4 px 옮긴 자리의 블록들 [(r, g, b)]. 글자일 수 있는 픽셀이 든 블록은 None."""
        if (dx, dy) not in self._done:
            self._done[dx, dy] = self._blocks(dx, dy)
        return self._done[dx, dy]

    def _blocks(self, dx, dy):
        size = max(2, round(4 * self.cell / 53))
        lead = self.margin + max(0, (self.cell - GRID * size) // 2)
        (ix, fx), (iy, fy) = divmod(dx, 4), divmod(dy, 4)
        parts = [(w, ox, oy) for w, ox, oy in (((4 - fx) * (4 - fy), 0, 0), (fx * (4 - fy), 1, 0),
                                               ((4 - fx) * fy, 0, 1), (fx * fy, 1, 1)) if w]
        area, s, out = 16.0 * size * size, self.sums, []
        for by in range(GRID):
            for bx in range(GRID):
                r = g = b = t = 0
                for w, ox, oy in parts:
                    x, y = lead + bx * size + ix + ox, lead + by * size + iy + oy
                    p, q, u, v = s[y + size][x + size], s[y][x + size], s[y + size][x], s[y][x]
                    r += w * (p[0] - q[0] - u[0] + v[0])
                    g += w * (p[1] - q[1] - u[1] + v[1])
                    b += w * (p[2] - q[2] - u[2] + v[2])
                    t += p[3] - q[3] - u[3] + v[3]
                out.append(None if t else (r / area, g / area, b / area))
        return out


def table(rows, x0, y0, cell):
    """화면의 칸 하나. 둘레까지 읽는다(이미지 밖은 가장자리를 되풀이)."""
    w, h = len(rows[0]) // 4 - 1, len(rows) - 1

    def get(x, y):
        i = 4 * min(max(x0 + x, 0), w)
        return rows[min(max(y0 + y, 0), h)][i:i + 3]
    return Table(get, cell, MARGIN)


def stored(pixels, cell, margin=0):
    """저장해 둔 칸(crop). margin: 옮겨 가며 견줄 쪽이면 MARGIN(칸 밖은 가장자리를 되풀이)."""
    def get(x, y):
        i = 3 * (min(max(y, 0), cell - 1) * cell + min(max(x, 0), cell - 1))
        return pixels[i:i + 3]
    return Table(get, cell, margin)


def picture(pixels, cell):
    """저장해 둔 칸(crop)의 블록들."""
    return stored(pixels, cell).blocks()


def _background(blocks):
    """칸의 바탕색: 가장자리 블록 가운데 어두운 절반의 가운데값."""
    edge = sorted((b for i, b in enumerate(blocks) if b and (i // GRID in (0, GRID - 1) or i % GRID in (0, GRID - 1))), key=sum)
    return edge[len(edge) // 4] if edge else (0.0, 0.0, 0.0)


def _far(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])


def content(blocks):
    """그림이 있는 블록 수(글자에 가린 것은 빼고)."""
    bg = _background(blocks)
    return sum(1 for b in blocks if b and _far(b, bg) > CONTENT)


def distance(a, b, p):
    """두 그림의 (평균 차이, 나쁜 쪽 5%의 경계). 견줄 그림이 모자라면 None. 어느 한쪽에라도 그림이 있는 블록만 본다."""
    ga, gb = _background(a), _background(b)
    seen, hidden = [], 0
    for u, v in zip(a, b):
        if (u and _far(u, ga) > CONTENT) or (v and _far(v, gb) > CONTENT):
            if u and v:
                seen.append(_far(u, v))
            else:
                hidden += 1
    if len(seen) < p["min_blocks"] or len(seen) < p["min_share"] * (len(seen) + hidden):
        return None
    seen.sort()
    return sum(seen) / len(seen), seen[int(len(seen) * 0.95)]


def nearest(known, cell_table, p):
    """known(기억한 그림의 블록들)과 화면의 칸을 1/4 px까지 옮겨 가며 견준 가장 가까운 것. 견줄 수 없으면 None."""
    def at(dx, dy):
        d = distance(known, cell_table.blocks(dx, dy), p) if abs(dx) <= REACH and abs(dy) <= REACH else None
        return (d, dx, dy) if d else None
    first = at(0, 0)
    if first and first[0][0] > 5 * p["max_mean"]:       # 옮겨도 가까워지지 않는다(실제: 같은 그림은 옮기기 전에도 48 이하)
        return first[0]
    rough = [r for dx in range(-REACH, REACH + 1, 4) for dy in range(-REACH, REACH + 1, 4) if (r := at(dx, dy))]
    if not rough:
        return None
    _, dx, dy = min(rough)
    return min(r for i in range(-3, 4) for j in range(-3, 4) if (r := at(dx + i, dy + j)))[0]


def same(d, p):
    return d is not None and d[0] <= p["max_mean"] and d[1] <= p["max_worst"]


def icon_blocks(matcher, key, cell, background):
    """시세 아이콘을 칸에 그렸을 때의 블록들(닮은 아이콘끼리의 거리를 재는 데 쓴다)."""
    w, h, rows = matcher.load_icon(key)

    def get(x, y):
        x, y = (x + 1) * w // cell, (y + 1) * h // cell
        px = rows[min(y, h - 1)][4 * min(x, w - 1):4 * min(x, w - 1) + 4]
        a = px[3] / 255
        return tuple(int(c * a + g * (1 - a)) for c, g in zip(px, background))
    return Table(get, cell).blocks()


# ---- 답 모으기

NAME_OPS, DELETE_OPS = ("reward.item", "rewards.item"), ("reward.delete", "rewards.delete")


def _answered(db):
    """편집 기록에서 뽑은, 알아보지 못한 칸에 사용자가 한 답. ({보상 줄 id: dict(edit, at, capture_id, row, col, kind, item_id, category, name)},
    답은 살아 있지만 그 줄이 지금 없는 id들(캡처를 다시 찍음)). 되돌린 편집은 빼고, 같은 칸에 여러 번 답했으면 마지막 것."""
    asked, last = {}, {}
    trash = {}
    for eid, wid, data in db.execute("SELECT edit_id, row_id, data FROM trash WHERE kind='rewards' ORDER BY id"):
        trash[wid] = (eid, json.loads(data))
    for eid, at, op, target, before in db.execute(
            f"SELECT id, at, op, target, before FROM edits WHERE undone_at IS NULL AND op IN ({', '.join('?' * 4)}) ORDER BY id",
            NAME_OPS + DELETE_OPS):
        before = json.loads(before) if before else {}
        if op == "reward.item":
            changed = {int(target.partition(":")[2]): before}
        elif op == "rewards.item":
            changed = {int(k): v for k, v in before.get("rows", {}).items()}
        else:
            changed = {wid: data for wid, (e, data) in trash.items() if e == eid}
        for wid, was in changed.items():
            # 모름 칸: 아이템을 모르거나, 아이템은 (잘못) 알았어도 개수를 몰라 묻던 칸을 치운 것
            if "item_id" in was and was["item_id"] is None or op in DELETE_OPS and was.get("count") is None:
                asked[wid] = True
            last[wid] = (eid, at, op in DELETE_OPS)
    out, gone = {}, set()
    for wid, (eid, at, removed) in last.items():
        row = db.execute("SELECT capture_id, row, col, item_id, category, name, rows, remembered FROM rewards WHERE id=?", (wid,)).fetchone()
        if row is None and wid in trash:
            row = tuple(trash[wid][1].get(k) for k in ("capture_id", "row", "col", "item_id", "category", "name", "rows", "remembered"))
        if row is None:
            gone.add(wid)
            continue
        cid, r, c, item, category, name, tall, known = row
        if not (asked.get(wid) or known) or tall or r < 0 or not (removed or item):
            continue
        out[wid] = {"edit": eid, "at": at, "capture_id": cid, "row": r, "col": c, "kind": OUT if removed else ITEM,
                    "item_id": None if removed else item, "category": None if removed else category, "name": None if removed else name}
    return out, gone


def _drop(db, ids):
    """기억을 지운다. 같은 그림으로 묶인 다른 답이 남아 있으면 그림을 그중 가장 오래된 것에 물려준다. 다시 만들지 않으므로 사용자가 지운
    표시(forgotten_at)가 남고, 캡처 그림이 없어도 된다."""
    for i in sorted(ids, key=lambda i: db.execute("SELECT same_as IS NULL FROM answers WHERE id=?", (i,)).fetchone()):   # 묶인 것부터
        heir = db.execute("SELECT MIN(id) FROM answers WHERE same_as=?", (i,)).fetchone()[0]
        if heir is not None:
            db.execute("UPDATE answers SET same_as=NULL, (picture, clash) = (SELECT picture, clash FROM answers WHERE id=?) WHERE id=?", (i, heir))
            db.execute("UPDATE answers SET same_as=? WHERE same_as=?", (heir, i))
            db.execute("UPDATE answers SET clash=? WHERE clash=?", (heir, i))
        db.execute("DELETE FROM answers WHERE id=?", (i,))
        db.execute("UPDATE answers SET clash=NULL WHERE clash=?", (i,))


def icons_of(names):
    """{(분류, 아이템 id): 아이콘 키}. names: {아이콘 키: [아이템]}."""
    return {(item["category"], item["id"]): key for key, items in names.items() for item in items}


def sync(db, image_dir, p, now, icons, stop=None):
    """answers 표를 지금의 편집 기록에 맞춘다: 새 답의 그림을 캡처 이미지에서 떼어 넣고, 되돌렸거나 바꾼 답은 지운다. 할 일이 없으면
    편집 기록만 읽는다. icons: icons_of. 새로 기억한 그림 수. stop(): 참이면 남은 캡처는 다음에(캡처 사이에서 본다)."""
    wanted, gone = _answered(db)
    have = {wid: (i, eid) for i, wid, eid in db.execute("SELECT id, reward_id, edit_id FROM answers")}
    stale = [i for wid, (i, eid) in have.items() if wid not in gone and (wid not in wanted or wanted[wid]["edit"] != eid)]
    if stale:
        with db:
            _drop(db, stale)
        have = {wid for wid, in db.execute("SELECT reward_id FROM answers")}
    todo = {}
    for wid, a in wanted.items():
        if wid not in have:
            todo.setdefault(a["capture_id"], []).append((wid, a))
    known, added = None, 0
    for cid, cells in sorted(todo.items(), key=lambda t: -max(a["edit"] for _, a in t[1])):      # 최근에 답한 것부터
        if stop and stop():
            break
        cap = db.execute("SELECT taken_at, image, grid FROM captures WHERE id=? AND source IS NULL", (cid,)).fetchone()
        path = cap and os.path.join(image_dir, cap[1] or "")
        if not cap or not os.path.isfile(path):
            continue
        g = json.loads(cap[2])
        grid = LocalGrid(g["x"], g["y"], g["pitch"], g["cols"], g["rows"], g.get("left", 0), g.get("top", 0))
        cells = [(wid, a) for wid, a in cells if cap[0] <= a["at"]]      # 답한 뒤에 다시 찍은 캡처의 그림은 그 답의 그림이 아니다
        if not marks.checked(p["checked"], grid.cell) or not cells:
            continue
        try:
            _, _, rows = read_png(path)
        except Exception:       # 깨진 파일(read_png는 여러 오류를 낸다)
            continue
        if known is None:
            known = [e for size in {c for c, in db.execute("SELECT DISTINCT cell FROM answers")} | {grid.cell} for e in entries(db, size)]
        with db:
            for wid, a in cells:
                pixels = crop(rows, *grid.origin(a["col"], a["row"]), grid.cell)
                if pixels is not None and content(picture(pixels, grid.cell)) < p["min_blocks"]:
                    pixels = None       # 거의 빈 칸은 어디에나 맞는다. 다시 보지 않게 줄만 남긴다
                twin = clash = None
                if pixels is not None:
                    here = stored(pixels, grid.cell, MARGIN)
                    for e in known:
                        if e["cell"] == grid.cell and same(nearest(e["blocks"], here, p), p):
                            if _key(e, icons) == _key(a, icons):
                                twin = twin or e["id"]
                            else:
                                clash = e["id"]
                new = db.execute(
                    "INSERT OR IGNORE INTO answers (reward_id, edit_id, capture_id, row, col, cell, kind, item_id, category, name, picture,"
                    " same_as, clash, learned_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (wid, a["edit"], cid, a["row"], a["col"], grid.cell, a["kind"], a["item_id"], a["category"], a["name"],
                     zlib.compress(pixels, 9) if pixels and not twin else None, twin, clash, now))
                if not new.rowcount or pixels is None:
                    continue
                if clash:
                    db.execute("UPDATE answers SET clash=? WHERE id=?", (twin or new.lastrowid, clash))
                    db.execute("UPDATE answers SET clash=? WHERE id=?", (clash, twin or new.lastrowid))
                if not twin:
                    known.append(dict(a, id=new.lastrowid, cell=grid.cell, blocks=picture(pixels, grid.cell)))
                    added += 1
    return added


def _key(e, icons):
    """답이 같은지 가릴 값. 그림이 같은 아이템들(등급만 다른 것)은 같은 답으로 본다: 어느 것인지는 등급 표시를 읽어 정한다."""
    item = (e["category"], e["item_id"])
    return e["kind"], icons.get(item, item)


def entries(db, cell):
    """이 칸 크기에서 쓰는 기억들(지운 것은 빼고)."""
    return [{"id": i, "cell": cell, "kind": kind, "item_id": item, "category": category, "name": name,
             "blocks": picture(zlib.decompress(pic), cell)}
            for i, kind, item, category, name, pic in db.execute(
                "SELECT id, kind, item_id, category, name, picture FROM answers WHERE cell=? AND picture IS NOT NULL AND forgotten_at IS NULL"
                " ORDER BY id", (cell,))]


# ---- 견주기

class Memory:
    """한 칸 크기의 기억. find가 알아보지 못한 칸의 답을 찾는다."""

    def __init__(self, known, p, names, listed=None):
        """names: {아이콘 키: [아이템]}. listed: 지금 이름표(시세 항목)에 있는 (분류, 아이템 id)들. 아이콘이 없는 아이템도 든다.
        None이면 names에서."""
        self.known, self.p, self.names = known, p, names
        self.icons = icons_of(names)
        self.listed = set(self.icons) if listed is None else listed
        self._twins = {}

    def find(self, rows, x0, y0, cell, match, matcher):
        """이 칸과 같은 그림의 답(entries의 하나). 없거나 헷갈리면 None. match: 아이콘 대조의 결과."""
        if not self.known:
            return None
        here = table(rows, x0, y0, cell)
        if content(here.blocks()) < self.p["min_blocks"]:
            return None
        hits = [(d, e) for e in self.known if same(d := nearest(e["blocks"], here, self.p), self.p)]
        if not hits or len({_key(e, self.icons) for _, e in hits}) > 1:
            return None
        d, e = min(hits, key=lambda hit: hit[0])
        if e["kind"] == ITEM and (e["category"], e["item_id"]) not in self.listed:
            return None         # 지금 시세 항목에 없는 아이템은 보상으로 적지 않는다. 이름표에 돌아오면 다시 쓴다
        return None if self._confusing(e, d, rows, x0, y0, cell, match, matcher) else e

    def _confusing(self, e, d, rows, x0, y0, cell, match, matcher):
        """이 그림만큼 닮은 다른 시세 아이콘이 있는가. 아이템을 정한 답은 그 아이콘의 둘레를, 보상 아님은 가장 닮은 아이콘의 둘레를 본다."""
        key = self.icons.get((e["category"], e["item_id"])) if e["kind"] == ITEM else match.best if match.score <= self.p["max_score"] else None
        if key is None or not matcher.knows(key) or matcher.load_icon is None:
            return False
        from . import vision
        x, y = x0 + match.shift[0], y0 + match.shift[1]
        if x < 0 or y < 0 or x + cell > len(rows[0]) // 4 or y + cell > len(rows):
            x, y = x0, y0
        for _, other in matcher.rank(vision.cell_signature(rows, x, y, cell))[:8]:
            if other == key or other in matcher.excluded:
                continue
            pair = tuple(sorted((key, other)))
            if pair not in self._twins:
                self._twins[pair] = distance(*(icon_blocks(matcher, k, cell, (2, 2, 29)) for k in pair), self.p)
            far = self._twins[pair]
            if far is None or (far[0] < max(self.p["twin_mean"], self.p["twin"] * d[0]) and far[1] < self.p["twin_worst"]):
                return True
        return False


def load(db, cell, p, names, listed=None):
    """이 칸 크기의 Memory. 껐거나 확인된 칸 크기가 아니거나 기억이 없으면 None."""
    known = entries(db, cell) if p is not None and marks.checked(p["checked"], cell) else ()
    return Memory(known, p, names, listed) if known else None


# ---- 통계 화면의 [답한 그림] (editserver.py)

class Book:
    """기억한 답을 보고 지운다."""

    def __init__(self, db, image_dir, p, now, names):
        """names() -> {아이콘 키: [아이템]}."""
        self.db, self.image_dir, self.p, self.now, self.names = db, image_dir, p, now, names
        self.last = None        # 마지막 forget을 되돌릴 것: (id, 지우기 전의 줄들, 그때의 표)

    def items(self):
        """기억한 그림들(최근에 답한 것부터). 아직 넣지 않은 답이 있으면 먼저 넣는다."""
        if self.p is not None:
            sync(self.db, self.image_dir, self.p, self.now(), icons_of(self.names()))
        return [{"id": i, "kind": kind, "name": name, "cells": 1 + more, "clash": bool(clash), "clash_with": clash, "image_url": f"/api/answers/{i}/image"}
                for i, kind, name, clash, more in self.db.execute(
                    "SELECT a.id, a.kind, a.name, a.clash, (SELECT COUNT(*) FROM answers b WHERE b.same_as = a.id) FROM answers a"
                    " WHERE a.picture IS NOT NULL AND a.forgotten_at IS NULL ORDER BY a.edit_id DESC, a.id DESC")]

    def image(self, i):
        """그 그림(PNG). 없으면 None."""
        row = self.db.execute("SELECT cell, picture FROM answers WHERE id=? AND picture IS NOT NULL", (i,)).fetchone()
        if row is None:
            return None
        cell, px = row[0], zlib.decompress(row[1])
        return encode_png(cell, cell, [b"".join(px[3 * (y * cell + x):3 * (y * cell + x) + 3] + b"\xff" for x in range(cell)) for y in range(cell)])

    def forget(self, i):
        """그 그림의 답을 지운다. 이미 처리한 칸은 그대로 두고, 다음 분석부터 다시 묻는다. 지운 것이 있으면 True."""
        was = self.db.execute("SELECT id, forgotten_at, clash FROM answers WHERE id=? OR same_as=? OR clash=?", (i, i, i)).fetchall()
        with self.db:
            done = self.db.execute("UPDATE answers SET forgotten_at=? WHERE (id=? OR same_as=?) AND forgotten_at IS NULL",
                                   (self.now(), i, i)).rowcount
            self.db.execute("UPDATE answers SET clash=NULL WHERE clash=? OR id=?", (i, i))
        if done:
            self.last = i, was, self._stamp()
        return bool(done)

    def _stamp(self):
        return self.db.execute("SELECT COUNT(*), MAX(id), MAX(edit_id) FROM answers").fetchone()

    def restore(self, i):
        """방금 지운 그림(마지막 forget)을 지우기 전으로. 다른 것이거나 그 사이 기억이 늘거나 줄었으면(엇갈림을 다시 봐야 한다) False."""
        if self.last is None or self.last[0] != i or self.last[2] != self._stamp():
            return False
        with self.db:
            self.db.executemany("UPDATE answers SET forgotten_at=?, clash=? WHERE id=?", [(at, clash, x) for x, at, clash in self.last[1]])
        self.last = None
        return True
