"""저장해 둔 캡처 이미지에서 보상을 읽는다(분석).

캡처할 때는 이미지만 저장하고, 분석은 따로 띄운 프로세스가 한다: 캡처 직후 은신처에서 analyze-capture(capturevalue.py),
못 한 것은 stats. 맵핑 중에 무거운 인식을 돌리지 않기 위해서다. 분석은 저장된 파일만 읽고 화면을 다시 캡처하지 않는다.
경로석·서판·주얼로 알아본 칸은 보상에도 모름 칸에도 넣지 않고 뺀 칸으로만 남긴다(captures.excluded, 사용자 결정 2026-12-22, 23).
여러 칸짜리 아이템(장비)도 직사각형 하나로 찾아 같은 곳에 남긴다(large.py). 붉은 바탕의 모르는 칸(미확인이거나 쓸 수 없는
장비)도 그렇다(vet.py, 사용자 결정 2026-12-25).
같은 캡처를 다시 분석하면 그 캡처의 보상을 새 결과로 바꾼다(가격은 묶음의 시세표에 있으므로 그대로다).
"""
import json
import os

from . import large, marks_files, multicell, vet
from .capture import LocalGrid
from .inventory import READ, excluded_cells, to_records
from .png import read_png
from .report import excluded_text, kind_names
from .store import ICON_KINDS, count_unknown, excluded_kinds, judged_kinds

RETAKEN = "[분석] 캡처 #{cid}은(는) 그 사이 다시 찍거나 버려서 건너뜁니다. 다시 찍은 것은 다음에 통계를 열 때 분석합니다."


def grid_from(g):
    return LocalGrid(g["x"], g["y"], g["pitch"], g["cols"], g["rows"], g.get("left", 0), g.get("top", 0))


def analyze(store, captures, image_dir, load_recognizer, now, log=print, stop=None):
    """captures: store.captures()의 결과. load_recognizer(grid) -> inventory.Recognizer.
    stop(): 참이면 다음 캡처부터 하지 않는다(맵에 들어감).
    (분석한 캡처 수, 모름 칸 수 합)."""
    recognizers = {}
    done = unknown = 0
    more = {}           # {기준 모양의 칸 크기: 아직 익히지 않은 숫자가 있어 보인 칸들}
    for n, (cid, image, g) in enumerate(captures, 1):
        if stop and stop():
            break
        # 분석하는 동안에도 watch가 같은 캡처를 다시 찍을 수 있다. watch는 파일을 먼저 바꾸고 DB를 고치므로, taken_at을
        # 파일보다 먼저 읽어 두면 옛 그림의 결과도 새 그림의 결과도 틀린 채 남지 않는다: 저장할 때 taken_at이 다르면 쓰지
        # 않고, 아직 같으면 뒤따르는 save_capture가 지운다
        source = store.capture_source(cid)
        if source is None or source[1:] != (image, g):      # 버렸거나, 다른 칸으로 다시 찍음
            log(RETAKEN.format(cid=cid))
            continue
        try:
            _, _, rows = read_png(os.path.join(image_dir, image))
        except Exception as err:    # 없거나 깨진 파일(read_png는 여러 오류를 낸다). 분석하지 않은 채로 둔다
            log(f"[분석] 캡처 #{cid}의 이미지를 읽지 못해 건너뜁니다: {err}")
            continue
        grid = grid_from(g)
        if grid.cell not in recognizers:
            recognizers[grid.cell] = load_recognizer(grid)
        rec = recognizers[grid.cell]
        read = rec.read(rows, grid, store.named_cells(cid))      # 다시 분석해도 손으로 정한 칸은 장비에 넣지 않는다
        cells = to_records(read, rec.names, rec.excluded)
        # 뺄 아이콘이 아직 없으면 그 종류는 가려 보지 않은 것으로 남고(judged), 받은 뒤 recheck가 모름 칸을 다시 본다
        out = excluded_cells(read)
        missed = store.save_rewards(cid, cells, now, out if out or rec.excluded else None, rec.judged, source[0])
        if missed is None:
            log(RETAKEN.format(cid=cid))
            continue
        unknown += missed
        done += 1
        if rec.count_layout is not None:        # 익히지 않은 숫자가 있을 때만
            _note_unlearned(more, rec, rows, grid, cid, [(c.row, c.col) for c in read if c.count is None and not c.excluded])
        log(f"[분석] {n}/{len(captures)} 캡처 #{cid}: 아이템 {len(cells) - missed}칸, 모름 {missed}칸"
            + (f", {excluded_text(excluded_kinds([json.dumps(out)]))}" if out else ""))
    for cell, cells in more.items():
        marks_files.note_more(cell, cells)
    return done, unknown


def _note_unlearned(more, rec, rows, grid, cid, cells):
    """개수를 모르는 cells 가운데 기준 모양에 없는 숫자가 있어 보이는 칸을 more에 더한다(숫자가 다 있으면 보지 않는다)."""
    if rec.count_layout is None:
        return
    from . import marks_learn
    found = [(cid, row, col) for row, col in cells
             if marks_learn.unlearned(rows, *grid.origin(col, row), rec.count_layout, rec.reader)]
    if found:
        more.setdefault(rec.reader.profile_cell, []).extend(found)


def reread(store, image_dir, load_recognizer, made_at, now, log=print, stop=None):
    """기준 모양을 만들기 전이나 지금의 읽는 방법(inventory.READ)이 생기기 전에 분석한 캡처에서 모름 칸(아이템이나 개수)만 한 번 다시 읽어, 새로 알게 된 것을 채운다.
    사용자의 편집이 살아 있는 칸과 이미 아는 칸은 건드리지 않는다(고쳤다가 되돌린 모름 칸은 다시 읽는다). 채우지 못한 칸은 모름 그대로다.
    made_at(칸 크기) -> 지금 쓰는 기준 모양을 만든 때(이 PC에서 만든 것이 없으면 None). 다시 본 캡처는 분석한 때(analyzed_at)를
    now로, 읽은 방법을 captures.judged에 적어 두 번 보지 않는다. (다시 본 캡처 수, 채운 칸 수)."""
    from . import vision
    from .marks import pick_item

    edited, todo = store._edited_rewards(live=True), {}
    for wid, cid, row, col, dx, dy, item in store.db.execute(
            "SELECT w.id, w.capture_id, w.row, w.col, w.dx, w.dy, w.item_id FROM rewards w JOIN captures c ON c.id = w.capture_id"
            " JOIN runs r ON r.id = c.run_id WHERE r.status = 'completed' AND c.source IS NULL AND c.analyzed_at IS NOT NULL"
            " AND w.source IS NULL AND w.row >= 0 AND w.rows IS NULL AND (w.item_id IS NULL OR w.count IS NULL)"):
        if wid not in edited:
            todo.setdefault(cid, {})[row, col] = (wid, item)
    recognizers, more, done, filled = {}, {}, 0, 0
    for cid, cells in sorted(todo.items()):
        taken, image, g = store.capture_source(cid)
        grid = grid_from(g)
        made = made_at(grid.cell)
        before, judged, excluded = store.db.execute("SELECT analyzed_at, judged, excluded FROM captures WHERE id=?", (cid,)).fetchone()
        judged = judged_kinds(judged, excluded)
        if not made or (before >= made and READ in judged):
            continue
        if stop and stop():
            break
        try:
            _, _, rows = read_png(os.path.join(image_dir, image))
        except Exception:       # 없거나 깨진 파일. 그대로 둔다
            continue
        if grid.cell not in recognizers:
            recognizers[grid.cell] = load_recognizer(grid)
        rec = recognizers[grid.cell]
        found = {}
        nameless = {at for at, (_, item) in cells.items() if item is None}
        shifts = store.db.execute("SELECT dx, dy FROM rewards WHERE capture_id=? AND source IS NULL AND item_id IS NOT NULL"
                                  " AND row >= 0 AND rows IS NULL", (cid,)).fetchall()
        for row, col, match in vision.scan(rows, grid, rec.matcher, 0, nameless, shifts) if nameless else ():
            match = vet.look(rows, grid, row, col, match, rec.matcher, rec.reader, rec.vet)
            candidates = rec.names.get(match.key, []) if match.key else []
            if candidates and match.key not in rec.excluded:
                item = pick_item(candidates, rec.reader.mark(rows, *grid.origin(col, row)) if len(candidates) > 1 else None,
                                 rec.rules, rec.reader.mark_letters)
                if item:
                    found[row, col] = item
        unread = []
        with store.db:
            if not store.db.in_transaction:
                store.db.execute("BEGIN IMMEDIATE")
            if store.db.execute("SELECT 1 FROM captures WHERE id=? AND taken_at=?", (cid, taken)).fetchone() is None:
                continue        # 그 사이 다시 찍거나 버렸다
            for (row, col), (wid, _) in cells.items():
                count = rec.reader.count(rows, *grid.origin(col, row))
                item = found.get((row, col))
                if count is None:
                    unread.append((row, col))
                got = 0
                if item:
                    got = store.db.execute(
                        "UPDATE rewards SET item_id=?, category=?, name=?, guess=NULL WHERE id=? AND source IS NULL AND item_id IS NULL",
                        (item["id"], item["category"], item["ko"], wid)).rowcount
                if count is not None:
                    got += store.db.execute("UPDATE rewards SET count=? WHERE id=? AND source IS NULL AND count IS NULL",
                                            (count, wid)).rowcount
                filled += bool(got)
            store.db.execute("UPDATE captures SET analyzed_at=?, unknown=?, judged=? WHERE id=?",
                             (now, count_unknown(store.db, cid), ",".join(sorted(judged | {READ})), cid))
        done += 1
        _note_unlearned(more, rec, rows, grid, cid, unread)
    for cell, cells in more.items():
        marks_files.note_more(cell, cells)
    if done:
        log(f"전에 분석한 캡처 {done}개의 모름 칸을 다시 읽어 {filled}칸을 채웠습니다.")
    return done, filled


def recheck(store, image_dir, load_matcher, log=print, kinds=ICON_KINDS):
    """뺄 아이콘(경로석·서판·주얼, kinds)을 가려 보기 전에 분석한 캡처에서 모름 칸만 다시 보고, 그것이면 뺀다. 캡처마다 한 번만 한다
    (한 뒤에는 captures.judged에 kinds가 남는다. kinds: 아이콘을 받아 둔 뺄 종류들). 다른 보상 줄은 건드리지 않고, 모름 칸이 다른 아이템으로 보여도 바꾸지 않는다.
    사용자가 고친 적이 있는 칸은 store.unjudged가 빼고 준다. load_matcher(grid) -> (vision.Matcher, {아이콘 키: 뺄 아이템}).
    (다시 본 캡처 수, 뺀 칸 수)."""
    from . import vision

    todo = store.unjudged(kinds)
    look = [t for t in todo if t["cells"]]
    if look:
        log(f"지난 캡처 {len(look)}개의 모름 칸 {sum(len(t['cells']) for t in look)}개가 {kind_names(kinds)}인지 한 번 다시 봅니다.")
    matchers = {}
    done = removed = unread = 0
    for t in todo:
        out = {}
        if t["cells"]:
            try:
                _, _, rows = read_png(os.path.join(image_dir, t["image"]))
            except Exception:       # 없거나 깨진 파일(read_png는 여러 오류를 낸다). 가려 보지 않은 채로 둔다
                unread += 1
                continue
            grid = grid_from(t["grid"])
            if grid.cell not in matchers:
                matchers[grid.cell] = load_matcher(grid)
            matcher, excluded = matchers[grid.cell]
            if not excluded:        # 서명이 아직 없다(아이콘을 하나도 받지 못함): 가려 보지 않은 채로 둔다
                continue
            # 분석 때 빈 칸이 아니라고 본 칸들이므로 밝기로 거르지 않는다(empty_below=0)
            for row, col, m in vision.scan(rows, grid, matcher, 0, t["cells"], t["shifts"]):
                if m.key in excluded:
                    out[t["cells"][row, col]] = [row, col, excluded[m.key]["kind"]]
            done += 1
        removed += store.save_excluded(t["id"], t["taken_at"], out, kinds)
    if look:
        log(f"  모름 칸 {removed}개를 뺐습니다({kind_names(kinds)})."
            + (f" 이미지를 읽지 못한 캡처 {unread}개는 그대로 두었습니다." if unread else ""))
    return done, removed


def recheck_doubt(store, image_dir, load_matcher, names, params, log=print, stop=None):
    """빈칸 같은 맞음(vet.doubtful)을 가려 보기 전에 분석한 캡처에서, 알아본 칸이 그런 것이면 한 번 모름으로 되돌린다(장비의 거의 빈
    조각을 작은 아이콘으로 기록한 것). 사용자가 고친 적이 있는 칸은 건드리지 않는다. 되돌린 캡처는 recheck_large가 덩어리를 다시 찾는다.
    names: {아이콘 키: [아이템]}. params: vet.params. (다시 본 캡처 수, 되돌린 칸 수)."""
    from . import marks, vision
    icons = {item["id"]: key for key, items in names.items() for item in items}
    matchers, done, undone = {}, 0, 0
    for t in store.unjudged((vet.DOUBT,)):
        if stop and stop():
            break
        bad = []
        if t["sure"]:
            try:
                _, _, rows = read_png(os.path.join(image_dir, t["image"]))
            except Exception:       # 없거나 깨진 파일. 가려 보지 않은 채로 둔다
                continue
            grid = grid_from(t["grid"])
            if grid.cell not in matchers:
                matchers[grid.cell] = load_matcher(grid)[0]
            matcher, checked = matchers[grid.cell], marks.checked(params["checked"], grid.cell)
            for (row, col), (wid, item, shift) in t["sure"].items():
                x, y = grid.origin(col, row)
                red, key = vet.is_red(rows, x, y, grid.cell, params), icons.get(item)
                if not (checked or red) or not matcher.knows(key):
                    continue
                score = matcher.rank(vision.cell_signature(rows, x + shift[0], y + shift[1], grid.cell), (key,))[0][0]
                if vet.doubtful(rows, x, y, grid.cell, matcher, key, score, shift, params, red):
                    bad.append(wid)
            done += 1
        undone += store.save_doubt(t["id"], t["taken_at"], bad, vet.DOUBT, large.PLAIN)
    if undone:
        log(f"  장비의 한 조각을 아이템으로 잘못 적은 것 같은 {undone}칸을 모름으로 되돌렸습니다.")
    return done, undone


def recheck_red(store, image_dir, load_matcher, names, params, log=print):
    """붉은 바탕(vet.unusable)을 가려 보기 전에 분석한 캡처의 모름 칸을 한 번 다시 보고, 붉은 칸이면 뺀다. (다시 본 캡처 수, 뺀 칸 수)."""
    from . import vision
    matchers, done, removed = {}, 0, 0
    for t in store.unjudged((vet.KIND,)):
        out = {}
        if t["cells"]:
            try:
                _, _, rows = read_png(os.path.join(image_dir, t["image"]))
            except Exception:       # 없거나 깨진 파일. 가려 보지 않은 채로 둔다
                continue
            grid = grid_from(t["grid"])
            red = {at for at in t["cells"] if vet.is_red(rows, *grid.origin(at[1], at[0]), grid.cell, params)}
            if red and grid.cell not in matchers:
                matchers[grid.cell] = load_matcher(grid)[0]
            for row, col, match in vision.scan(rows, grid, matchers[grid.cell], 0, red, t["shifts"]) if red else ():
                match = vet.look(rows, grid, row, col, match, matchers[grid.cell], None, params)
                if match.key not in matchers[grid.cell].excluded and vet.unusable(rows, grid, row, col, match, t["counts"][row, col], names, params):
                    out[t["cells"][row, col]] = [row, col, vet.KIND]
            done += 1
        removed += store.save_excluded(t["id"], t["taken_at"], out, (vet.KIND,))
    if removed:
        log(f"  지난 캡처의 모름 칸 가운데 붉은 바탕(미확인이거나 쓸 수 없는 장비) {removed}칸을 뺐습니다.")
    return done, removed


def recheck_multi(store, image_dir, params, matcher, names, log=print, empty_below=60.0):
    """여러 칸짜리 시세 아이템을 알아보기 전에 분석한 캡처에서, 장비로 뺀 덩어리를 한 번 시세 아이콘과 견줘 그것이면 보상으로 옮긴다.
    matcher: multicell.MultiMatcher. names: {아이콘 키: [아이템]}. 사용자가 손댄 칸은 그대로 둔다. (견준 캡처 수, 옮긴 개수).
    empty_below: 설정 match의 값. 아이템과 겹쳐 없어지는 덩어리에서 아이템 밖에 남은 칸은, 비어 있지 않으면 새로 분석할 때처럼 모름으로 둔다."""
    from . import vision
    done = moved = 0
    if matcher is None:
        return done, moved
    for t in store.unjudged((multicell.KIND,)):
        boxes = [large.Box(row, col, rows, cols) for row, col, kind, rows, cols in t["excluded"] if kind == large.KIND]
        items, full = [], ()
        if boxes or t["cells"]:
            try:
                _, _, rows = read_png(os.path.join(image_dir, t["image"]))
            except Exception:       # 없거나 깨진 파일. 견주지 않은 채로 둔다
                continue
            grid = grid_from(t["grid"])
            gone = {at for b in boxes for at in large.cells_of(b)}
            for box, match in multicell.pick(rows, grid, boxes, matcher, t["cells"], t["known"] - gone, t["named"])[1]:
                item = names[match.key][0]
                items.append({"row": box.row, "col": box.col, "rows": box.rows, "cols": box.cols, "item_id": item["id"],
                              "category": item["category"], "name": item["ko"],
                              "count": multicell.count_of(rows, grid, box, params.get("count"))})
            if items:
                full = [(r, c) for r, c in gone if vision.brightness(vision.cell_signature(rows, *grid.origin(c, r), grid.cell)) >= empty_below]
            done += 1
        moved += store.save_multi(t["id"], t["taken_at"], items, multicell.KIND, full)
    if moved:
        log(f"  장비로 뺐던 것 가운데 시세 항목에 있는 여러 칸짜리 아이템 {moved}개를 보상으로 옮겼습니다.")
    return done, moved


def recheck_large(store, image_dir, params, log=print):
    """여러 칸짜리 아이템(장비)을 지금 방법(large.judged)으로 찾기 전에 분석한 캡처에서 한 번 찾아, 그 안의 모름 칸을 뺀다(large.find). 아이콘은 대조하지 않는다.
    아는 칸의 보상 줄은 건드리지 않고(장비의 한 칸을 잘못 알아본 것이어도 --reanalyze로만 고쳐진다), 사용자가 고친 적이 있는 칸은 그대로 둔다.
    (다시 본 캡처 수, 찾은 덩어리 수)."""
    kinds = large.judged(params)
    todo = store.unjudged(kinds)
    if any(t["cells"] for t in todo):
        log(f"지난 캡처 {len(todo)}개에서 여러 칸짜리 아이템(장비)을 한 번 찾습니다.")
    done = found = 0
    for t in todo:
        boxes = []
        if t["cells"]:      # 모름 칸이 없으면 뺄 것이 없다
            try:
                _, _, rows = read_png(os.path.join(image_dir, t["image"]))
            except Exception:       # 없거나 깨진 파일. 가려 보지 않은 채로 둔다
                continue
            boxes = [b for b in large.find(rows, grid_from(t["grid"]), params, t["known"], t["named"])
                     if not t["gone"] & set(large.cells_of(b))]     # 전에 찾아 뺀 것과 겹치면 두 번 빼지 않는다
            done += 1
        out = {t["cells"][at]: None for b in boxes for at in large.cells_of(b) if at in t["cells"]}
        store.save_excluded(t["id"], t["taken_at"], out, kinds, [[b.row, b.col, large.KIND, b.rows, b.cols] for b in boxes])
        found += len(boxes)
    if found:
        log(f"  장비 {found}개를 찾아 보상과 모름 칸에서 뺐습니다.")
    return done, found
