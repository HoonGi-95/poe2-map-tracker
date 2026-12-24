"""'모름' 칸 몰아서 보기(docs/web-api.md "모름 칸 몰아 보기", 사용자 결정 2026-12-11).

모름 칸은 분석에서 아이템이나 개수를 알아보지 못한 보상 줄이다(rewards에서 item_id나 count가 NULL). 판마다 흩어진
이 칸들을 리그 하나에서 모아, 같아 보이는 칸끼리 묶어 한 번에 정리하게 한다. 정리 자체는 편집(edits.Editor의
rewards.item, rewards.count, rewards.delete)으로 하고, 여기서는 읽기와 묶기만 한다.

모으는 칸
- 캡처를 분석한 완료 판의 칸만(통계에 드는 판과 같다). 분석 전 캡처에는 보상 줄이 아직 없다.
- 기록 중인 묶음(그 리그에서 닫히지 않은 가장 나중 묶음)의 칸은 고칠 수 없으므로 묶음에 넣지 않고 수만 알린다.

묶기
- 아이템을 모르는 칸(kind "item")은 캡처 이미지에서 그 칸의 서명(vision.cell_signature: 13x13 블록의 평균 색)을
  내어 서로 견준다. 묶음마다 첫 칸(대표)을 두고, 대표와의 거리가 MAX_DISTANCE 이하인 칸만 그 묶음에 넣는다
  (대표와만 견주므로 비슷한 칸이 줄줄이 이어져 멀리 있는 칸까지 묶이지 않는다).
- 거리: 블록의 채널마다 차이의 절댓값 평균(0~255). 왼쪽 위의 개수 숫자 자리는 칸마다 개수가 달라 빼고 본다.
  오른쪽 아래의 등급 표시(II, III, 레벨) 자리는 빼지 않는다(등급이 다른 아이템이 한데 묶이지 않게).
- 아이템은 알고 개수를 모르는 칸(kind "count")은 같은 아이템끼리 묶는다(개수는 칸마다 따로 넣는다).
- 그림을 읽지 못한 칸(이미지 없음, 칸이 이미지 밖, 손으로 넣은 줄)은 혼자 한 묶음이다.
- 자동으로 아이템을 채우지 않는다. 묶음은 고르기 쉽게 보여 줄 뿐이고, 사용자가 고른 칸에만 사용자가 고른 것을 넣는다.

서명은 캡처 이미지에서 다시 만들 수 있는 값이라 DB의 cell_sigs 표에 캐시로 둔다(stats가 화면을 만들 때 쓴다).
편집 서버는 이 표를 읽기만 하고, 없는 것은 메모리에서만 계산한다(GET 요청은 아무것도 바꾸지 않는다).
"""
import json
import os
from collections import Counter
from operator import sub

from .runs import COMPLETED

COARSE = 13                 # vision.COARSE와 같다(서명의 블록 수, 한 변)
MAX_DISTANCE = 8.0          # 대표와 이 거리 이하면 같은 묶음. 실제 스크린샷으로 맞춘 값이 아니다(사용자 확인 필요)
SHOWN = ("completed", "skipped", "active")      # webdata.SHOWN과 같다(판 번호를 같게 매기려고)

CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS cell_sigs (
    capture_id INTEGER NOT NULL,
    taken_at TEXT NOT NULL,         -- 캡처를 다시 찍으면(같은 귀환에서 덮어쓰기) 바뀐다. 다르면 다시 만든다
    row INTEGER NOT NULL,
    col INTEGER NOT NULL,
    dx INTEGER NOT NULL,
    dy INTEGER NOT NULL,
    sig BLOB,                       -- 13x13x3 바이트. 그림을 읽지 못했으면 NULL
    PRIMARY KEY (capture_id, row, col)
);
"""


def _kept():
    """서명에서 견줄 바이트 위치. 왼쪽 위 개수 숫자 자리(vision._skip의 왼쪽 위와 같은 범위)는 뺀다."""
    g = COARSE
    out = []
    for by in range(g):
        for bx in range(g):
            if by < g * 5 / 13 and bx < g * 8 / 13:
                continue
            i = 3 * (by * g + bx)
            out.extend((i, i + 1, i + 2))
    return tuple(out)


KEPT = _kept()


def _vector(sig):
    """서명에서 견줄 바이트만 뽑은 것과 채널별 평균(거리를 다 재기 전에 거를 때 쓴다)."""
    v = bytes(sig[i] for i in KEPT)
    n = len(v) // 3
    means = tuple(sum(v[c::3]) / n for c in range(3))
    return v, means


def distance(a, b):
    """두 서명(_vector의 바이트) 사이 거리: 채널마다 차이의 절댓값 평균."""
    return sum(map(abs, map(sub, a, b))) / len(a)


# ---- 읽기

def league_where(league):
    """리그 이름(화면의 이름, 리그가 기록되지 않은 묶음은 "")에 맞는 묶음 조건. report.collect처럼 NULL과 ""를 하나로."""
    if league:
        return "b.league = ?", (league,)
    return "(b.league IS NULL OR b.league = '')", ()


def read_cells(db, league):
    """그 리그의 모름 칸(분석한 캡처, 완료 판). [dict]. 보상 표를 한 번 훑는다(모름 칸만 메모리에 남는다)."""
    where, args = league_where(league)
    cols = ("id", "capture_id", "row", "col", "dx", "dy", "item_id", "category", "name", "count", "guess",
            "run_id", "batch_id", "started_at", "image", "grid", "taken_at", "cap_source", "rows", "cols")
    sql = ("SELECT w.id, w.capture_id, w.row, w.col, w.dx, w.dy, w.item_id, w.category, w.name, w.count, w.guess,"
           " r.id, r.batch_id, r.started_at, c.image, c.grid, c.taken_at, c.source, w.rows, w.cols"
           " FROM rewards w JOIN captures c ON c.id = w.capture_id JOIN runs r ON r.id = c.run_id"
           " JOIN batches b ON b.id = r.batch_id"
           f" WHERE (w.item_id IS NULL OR w.count IS NULL) AND r.status = ? AND c.analyzed_at IS NOT NULL AND {where}"
           " ORDER BY r.batch_id, r.started_at, r.id, c.id, w.row, w.col, w.id")
    return [dict(zip(cols, row)) for row in db.execute(sql, (COMPLETED, *args))]


def recording_batches(db):
    """리그마다 기록 중인 묶음(닫히지 않은 가장 나중 묶음, store.open_batch와 같은 판정) id들."""
    return {bid for (bid,) in db.execute(
        "SELECT MAX(id) FROM batches WHERE closed_at IS NULL GROUP BY league") if bid is not None}


def batch_names(db, batch_ids):
    """{묶음 id(글): 사용자가 붙인 이름}. 이름이 있는 것만."""
    return {str(bid): name for bid, name in db.execute("SELECT id, name FROM batches WHERE name IS NOT NULL ORDER BY id")
            if bid in batch_ids}


def run_numbers(db, batch_ids):
    """{판 id: 묶음 안의 순번(1부터)}. webdata와 같은 순서(시작 시각, id, 통계에 보이는 판만)."""
    out = {}
    ids = sorted(batch_ids)
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        last, n = None, 0
        for bid, rid in db.execute(
                f"SELECT batch_id, id FROM runs WHERE batch_id IN ({', '.join('?' * len(chunk))})"
                f" AND status IN ({', '.join('?' * len(SHOWN))}) ORDER BY batch_id, started_at, id", (*chunk, *SHOWN)):
            n = n + 1 if bid == last else 1
            last = bid
            out[rid] = n
    return out


# ---- 서명

def _key(c):
    return (c["capture_id"], c["taken_at"], c["row"], c["col"], c["dx"] or 0, c["dy"] or 0)


def ensure_cache(db):
    db.executescript(CACHE_SCHEMA)


def cached_signatures(db, cells):
    """DB의 캐시에서 cells의 서명. {_key: 서명 또는 None}. 표가 없으면 빈 것(편집 서버는 표를 만들지 않는다)."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cell_sigs'").fetchone():
        return {}
    wanted = {}
    for c in cells:
        wanted.setdefault(c["capture_id"], []).append(c)
    out = {}
    ids = sorted(wanted)
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for cid, taken, row, col, dx, dy, sig in db.execute(
                "SELECT capture_id, taken_at, row, col, dx, dy, sig FROM cell_sigs"
                f" WHERE capture_id IN ({', '.join('?' * len(chunk))})", chunk):
            out[(cid, taken, row, col, dx, dy)] = sig
    return out


def compute_signatures(cells, image_dir, log=None):
    """캡처 이미지에서 칸의 서명을 낸다. 캡처마다 이미지를 한 번만 읽는다. {_key: 서명 또는 None}."""
    from .analysis import grid_from
    from .png import read_png
    from .vision import cell_signature

    by_capture = {}
    for c in cells:
        by_capture.setdefault(c["capture_id"], []).append(c)
    out = {}
    for cid, cells_of in by_capture.items():
        first = cells_of[0]
        name = os.path.basename(first["image"] or "")
        rows = None
        if name and image_dir and not first["cap_source"]:
            try:
                _, _, rows = read_png(os.path.join(image_dir, name))
            except Exception as err:        # 없거나 깨진 파일(read_png는 assert·zlib·struct 오류를 낸다)은 그림 없음으로
                if log:
                    log(f"[모름 칸] 캡처 #{cid}의 이미지를 읽지 못했습니다: {err}")
                rows = None
        try:
            grid = grid_from(json.loads(first["grid"])) if rows else None
        except (ValueError, KeyError, TypeError):
            grid = None
        for c in cells_of:
            sig = None
            if rows and grid and c["row"] >= 0 and c["col"] >= 0:
                x0, y0 = grid.origin(c["col"], c["row"])
                x, y, cell = x0 + (c["dx"] or 0), y0 + (c["dy"] or 0), grid.cell
                if x >= 0 and y >= 0 and x + cell <= len(rows[0]) // 4 and y + cell <= len(rows) and cell > COARSE:
                    sig = cell_signature(rows, x, y, cell)
            out[_key(c)] = sig
        rows = None
    return out


def store_signatures(db, sigs):
    """서명을 캐시 표에 넣는다(stats가 화면을 만들 때만. 편집 서버는 부르지 않는다)."""
    if not sigs:
        return
    ensure_cache(db)
    with db:
        db.executemany("INSERT OR REPLACE INTO cell_sigs (capture_id, taken_at, row, col, dx, dy, sig)"
                       " VALUES (?,?,?,?,?,?,?)", [(*k, v) for k, v in sigs.items()])


def signatures(db, cells, image_dir, memo=None, persist=False, log=None):
    """cells의 서명. 캐시(DB 표, 그리고 memo dict)에 없는 것만 이미지에서 낸다. persist면 새로 낸 것을 DB에 남긴다."""
    memo = {} if memo is None else memo
    need = [c for c in cells if c["item_id"] is None and _key(c) not in memo]
    if need:
        memo.update(cached_signatures(db, need))
        missing = [c for c in need if _key(c) not in memo]
        if missing:
            fresh = compute_signatures(missing, image_dir, log)
            memo.update(fresh)
            if persist:
                store_signatures(db, fresh)
    return memo


# ---- 묶기

def group(cells, sigs, max_distance=MAX_DISTANCE):
    """칸들을 묶는다. [{key, kind, cells:[(칸, 대표와의 거리 또는 None)], ...}]. 칸 수 많은 묶음부터."""
    groups = []
    leaders = []        # (채널 평균, 견줄 바이트, 묶음)
    by_item = {}
    for c in cells:
        if c["item_id"] is not None:        # 아이템은 알고 개수를 모름: 같은 아이템끼리
            k = (c["category"], c["item_id"])
            if k not in by_item:
                by_item[k] = {"key": f"c:{c['category']}|{c['item_id']}", "kind": "count", "image": True, "cells": []}
                groups.append(by_item[k])
            by_item[k]["cells"].append((c, None))
            continue
        sig = sigs.get(_key(c))
        if sig is None:                     # 그림을 읽지 못한 칸은 혼자
            groups.append({"key": f"r:{c['id']}", "kind": "item", "image": False, "cells": [(c, None)]})
            continue
        vec, means = _vector(sig)
        best = None
        for lm, lv, g in leaders:
            # 채널 평균의 차이는 거리보다 클 수 없다(평균의 차 <= 차의 평균). 그래서 이것으로 먼저 거른다
            if (abs(lm[0] - means[0]) + abs(lm[1] - means[1]) + abs(lm[2] - means[2])) / 3 > max_distance:
                continue
            d = distance(lv, vec)
            if d <= max_distance and (best is None or d < best[0]):
                best = (d, g)
        if best is None:
            g = {"key": f"i:{c['id']}", "kind": "item", "image": True, "cells": [(c, 0.0)]}
            leaders.append((means, vec, g))
            groups.append(g)
        else:
            best[1]["cells"].append((c, best[0]))
    order = {id(g): i for i, g in enumerate(groups)}
    groups.sort(key=lambda g: (-len(g["cells"]), order[id(g)]))
    return groups


# ---- 응답

def build(db, league, capture_view, image_dir, memo=None, persist=False, log=None):
    """GET /api/unknown?league= 의 응답(docs/web-api.md "모름 칸 몰아 보기").
    capture_view(캡처 행 dict) -> 화면에 줄 캡처(이미지 주소, 크기, 이미지 좌표의 격자): webdata.Builder.capture_view."""
    cells = read_cells(db, league)
    open_ids = recording_batches(db)
    locked = [c for c in cells if c["batch_id"] in open_ids]
    cells = [c for c in cells if c["batch_id"] not in open_ids]
    sigs = signatures(db, cells, image_dir, memo, persist, log)
    numbers = run_numbers(db, {c["batch_id"] for c in cells})
    captures = {}
    for c in cells:
        if c["capture_id"] not in captures and not c["cap_source"] and c["row"] >= 0:
            captures[c["capture_id"]] = capture_view({
                "id": c["capture_id"], "taken_at": c["taken_at"], "analyzed_at": None, "unknown": None,
                "image": c["image"], "grid": c["grid"]})
    out_groups = []
    for g in group(cells, sigs):
        members = g["cells"]
        guesses = Counter(c["guess"] for c, _ in members if c["guess"])
        first = members[0][0]
        out_groups.append({
            "key": g["key"], "kind": g["kind"], "image": g["image"], "size": len(members),
            "guess": guesses.most_common(1)[0][0] if guesses else None,
            "name": first["name"] if g["kind"] == "count" else None,
            "category": first["category"] if g["kind"] == "count" else None,
            "item_id": first["item_id"] if g["kind"] == "count" else None,
            "batches": len({c["batch_id"] for c, _ in members}),
            "cells": [{"id": c["id"], "capture_id": c["capture_id"], "row": c["row"], "col": c["col"],
                       "rows": c["rows"] or 1, "cols": c["cols"] or 1, "batch_id": c["batch_id"], "run_id": c["run_id"], "run": numbers.get(c["run_id"]),
                       "count": c["count"], "guess": c["guess"],
                       "image": c["capture_id"] in captures,
                       "distance": None if d is None else round(d, 1)} for c, d in members],
        })
    return {
        "league": league or "",
        "cells": len(cells),
        "groups": out_groups,
        "locked": len(locked),
        "locked_batches": sorted({c["batch_id"] for c in locked}),
        "batch_names": batch_names(db, {c["batch_id"] for c in cells + locked}),
        "no_image": sum(1 for g in out_groups if not g["image"]),
        "captures": {str(k): v for k, v in captures.items()},
        "settings": {"max_distance": MAX_DISTANCE},
    }


def leagues(db):
    """모름 칸이 있을 수 있는 리그 이름들(화면 이름, NULL은 "")."""
    return sorted({(lg or "") for (lg,) in db.execute("SELECT DISTINCT league FROM batches")})
