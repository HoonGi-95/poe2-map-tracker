"""글자 기준 모양 파일을 어디서 읽을지(docs/recognition.md "기준 모양 만들기").

읽는 순서(칸 크기마다)
1. 데이터 폴더의 marks/marks-<칸>px.json: 이 PC의 캡처로 만든 것(tracker/marks_learn.py). 칸 크기가 같은 것, 없으면
   1픽셀 차이까지(marks.CELL_TOLERANCE).
2. 프로그램 폴더의 marks_path(config.json, 기본 assets/marks-53px.json): 소스로 실행하는 개발 PC에만 있다. 실행
   파일에는 넣지 않는다(docs/decisions.md 2026-12-09). 그 파일의 칸 크기와 1픽셀 차이까지만 쓴다.
3. 둘 다 없으면 None: 그 칸 크기의 캡처는 분석을 미룬다(캡처는 그대로 남는다). 다만 사용자가 [숫자 알려 주기]의 [자세히]에서
   그 칸 크기를 '모양 없이 분석'으로 고르면(이 PC의 설정 analyze_without_marks, 사용자 결정 2026-12-11) 미루지 않고
   아이콘만 알아보고 개수·등급은 모름으로 분석한다(marks.NoGlyphs). 그 칸 크기의 기준 모양을 만들면 꺼진다.

이 모듈은 인식 모듈(vision, marks)을 불러오지 않는다. 설정 창과 stats가 가볍게 상태만 볼 때 쓴다.
"""
import json
import os
import sqlite3

from . import paths

TOLERANCE = 1       # marks.CELL_TOLERANCE와 같다(불러오지 않으려고 따로 둔다)
WITHOUT = "analyze_without_marks"   # 이 PC의 설정(settings.json): 모양 없이 분석할 칸 크기 목록


def data_dir():
    return paths.path("marks")


def data_file(cell):
    return os.path.join(data_dir(), f"marks-{int(cell)}px.json")


def program_file(cfg, root):
    return os.path.normpath(os.path.join(root, cfg["marks_path"])) if cfg.get("marks_path") else None


def program_cell(cfg, root):
    """프로그램 폴더의 기준 모양 파일의 칸 크기. 없거나 읽지 못하면 None."""
    path = program_file(cfg, root)
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return int(json.load(f)["cell"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def made_cells():
    """데이터 폴더에 있는 기준 모양의 칸 크기들."""
    try:
        names = os.listdir(data_dir())
    except OSError:
        return []
    out = []
    for name in names:
        if name.startswith("marks-") and name.endswith("px.json"):
            try:
                out.append(int(name[len("marks-"):-len("px.json")]))
            except ValueError:
                pass
    return sorted(out)


def _more_file(cell):
    return os.path.join(data_dir(), f"more-{int(cell)}px.json")


def more_cells(cell):
    """아직 익히지 않은 숫자가 있어 보인 칸들 [[캡처 id, 행, 열]](분석이 남긴 것). 없으면 빈 목록."""
    try:
        with open(_more_file(cell), encoding="utf-8") as f:
            return [tuple(c) for c in json.load(f) if len(c) == 3]
    except (OSError, ValueError, TypeError):
        return []


def note_more(cell, cells):
    """익히지 않은 숫자가 있어 보인 칸들을 더해 적는다(통계 위쪽 안내가 "숫자 N개만 더 알려 주세요"로 쓴다). None이면 지운다."""
    if cells is None:
        try:
            os.remove(_more_file(cell))
        except OSError:
            pass
        return
    cells = sorted(set(map(tuple, cells)) | set(more_cells(cell)))[-200:]
    os.makedirs(data_dir(), exist_ok=True)
    tmp = _more_file(cell) + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cells, f)
    os.replace(tmp, _more_file(cell))


def for_cell(cfg, root, cell):
    """칸 크기 cell에 쓸 기준 모양 파일과 출처 ("data" 또는 "program"). 없으면 (None, None)."""
    made = made_cells()
    for c in sorted(made, key=lambda c: abs(c - cell)):
        if abs(c - cell) <= TOLERANCE:
            return data_file(c), "data"
    pc = program_cell(cfg, root)
    if pc is not None and abs(pc - cell) <= TOLERANCE:
        return program_file(cfg, root), "program"
    return None, None


def without_cells(cfg):
    """'모양 없이 분석'을 고른 칸 크기들(이 PC의 설정). 잘못된 값은 무시한다."""
    out = set()
    for c in cfg.get(WITHOUT) or []:
        if isinstance(c, int) and not isinstance(c, bool) and 10 <= c <= 400:
            out.add(c)
    return out


def analyze_mode(cfg, root, cell, without=None):
    """칸 크기 cell의 캡처를 어떻게 분석하는가: "marks"(기준 모양으로), "without"(모양 없이: 개수·등급 모름),
    None(미룬다). without: without_cells(cfg)를 미리 구한 것(여러 번 부를 때)."""
    if for_cell(cfg, root, cell)[0] is not None:
        return "marks"
    return "without" if cell in (without_cells(cfg) if without is None else without) else None


def setting_cell(cfg):
    return round(cfg["inventory_grid"]["pitch"])


def capture_cells(db):
    """{칸 크기: [캡처 수, 분석을 기다리는 캡처 수]}. 이미지가 있는 캡처(손으로 추가한 판의 자리는 뺀다)만."""
    out = {}
    try:
        rows = db.execute("SELECT c.grid, c.analyzed_at IS NULL AND r.status = 'completed' FROM captures c"
                          " JOIN runs r ON r.id = c.run_id WHERE c.source IS NULL")
        for grid, waiting in rows:
            try:
                cell = round(json.loads(grid)["pitch"])
            except (ValueError, KeyError, TypeError):
                continue
            got = out.setdefault(cell, [0, 0])
            got[0] += 1
            got[1] += 1 if waiting else 0
    except sqlite3.Error:       # 표가 아직 없는 DB 등
        return {}
    return out


def status(db, cfg, root):
    """화면(통계, 설정 창)에 보일 상태. db는 None일 수 있다(기록이 아직 없음).
    {"setting_cell", "cells": [{cell, captures, waiting, source, made_at, setting, without}], "missing": [칸 크기],
     "waiting": 미뤄진 캡처 수, "without": [칸 크기], "pending": 모양 없이 분석할 차례인 캡처 수, "more": None 또는 {"cell", "digits"}}
    more: 만든 기준 모양에 아직 없는 숫자들(digits)이 있고, 그런 숫자가 든 것 같은 칸이 캡처에 나왔다.
    missing: 캡처가 있거나 지금 설정한 칸 크기인데 기준 모양이 없고 '모양 없이 분석'도 고르지 않은 칸 크기.
    without: 기준 모양이 없어 '모양 없이 분석'하는 칸 크기(그 캡처는 다음 stats에서 개수·등급 모름으로 분석된다)."""
    setting = setting_cell(cfg)
    caps = capture_cells(db) if db is not None else {}
    chosen = without_cells(cfg)
    cells = sorted(set(caps) | {setting} | set(made_cells()))
    out, missing, waiting, without, pending, more = [], [], 0, [], 0, None
    for cell in cells:
        path, source = for_cell(cfg, root, cell)
        n, w = caps.get(cell, (0, 0))
        made_at = None
        if source == "data":
            try:
                with open(path, encoding="utf-8") as f:
                    made = json.load(f)
                made_at = (made.get("made") or {}).get("at")
                digits = [d for d in "0123456789" if d not in made["count"]["glyphs"]]
                if digits and more is None and more_cells(made["cell"]):
                    more = {"cell": cell, "digits": digits}
            except (OSError, ValueError, AttributeError, KeyError, TypeError):
                pass
        off = source is None and cell in chosen
        out.append({"cell": cell, "captures": n, "waiting": w, "source": source, "made_at": made_at,
                    "setting": cell == setting, "without": off})
        if off:
            without.append(cell)
            pending += w
        elif source is None and (n or cell == setting):
            missing.append(cell)
            waiting += w
    return {"setting_cell": setting, "cells": out, "missing": missing, "waiting": waiting,
            "without": without, "pending": pending, "more": more}
