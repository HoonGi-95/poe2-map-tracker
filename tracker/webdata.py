"""stats가 여는 통계 화면(web/)의 데이터를 만든다.

- 응답 모양은 docs/web-api.md 그대로다(GET /api/leagues, /api/batches, /api/batches/<id>, /api/runs/<id>).
  서버를 두지 않으므로 응답을 미리 만들어 파일로 쓰고, web/api.js의 "static" 구현이 읽는다. 파일로 열면(file://)
  fetch가 막혀서 <script>로 읽히는 JS 파일로 쓴다.
- 나눠 만들고 나눠 쓴다(리뷰 #18: 기록 전체를 메모리와 한 파일에 올리지 않는다).
  - data.js(window.TRACKER_DATA): 목록 수준만. 리그 목록, 리그별 묶음 요약과 시세 상태, 판 번호 -> 묶음 번호.
  - batch-<id>.js: 묶음 하나의 묶음 상세와 그 판들의 판 상세. 화면이 그 묶음이나 판을 열 때 <script>로 붙여 읽는다.
  - options.js(window.TRACKER_OPTIONS): 리그별 옵션 분석(options_report). 화면이 옵션 분석을 열 때 읽는다.
  - unknown.js(window.TRACKER_UNKNOWN): 리그별 모름 칸 몰아 보기(unknown_cells). 화면이 그 탭을 열 때 읽는다(보기만).
  - 묶음 하나씩 DB에서 읽고(묶음 단위 질의) 응답을 만들어 쓰고 버린다. 최대 메모리는 가장 큰 묶음 하나에 비례한다.
  - 묶음 파일을 먼저 쓰고 data.js를 마지막에 쓴다. 파일마다 임시 파일에 쓰고 바꿔 넣으므로 반쯤 쓴 파일은 없다.
    그 뒤 지금 목록에 없는 묶음 파일(지운 묶음 등)을 지운다.
- 계산 규칙은 report.collect와 같다(판은 캡처가 있는 완료 판, 가치는 개수 x 지금 시세, 단가가
  min_unit_divine 미만이면 뺀다, 분석 전 캡처가 있는 판은 묶음 합계에서 뺀다).
- 화면 파일은 web/에서 복사하고, index.html은 mock-data.js 대신 data.js를 부르게 바꿔 쓴다. web/ 원본은 고치지 않는다.
- 캡처 이미지는 복사하지 않고 captures 폴더의 파일을 상대 주소로 가리킨다. 판 상세를 열 때만 브라우저가 읽는다.
"""
import json
import os
import re
import shutil
from urllib.parse import quote

from .itemtext import tablet_label
from .png import png_size
from .pricing import PriceBasis
from .runs import ACTIVE, COMPLETED
from .statswindow import READ_ONLY_TITLE, TITLE
from .store import AREA_NAME, SKIPPED, excluded_kinds, excluded_list

SHOWN = (COMPLETED, SKIPPED, ACTIVE)     # 묶음 상세에 넣는 판. abandoned는 통계에 없다
WEB_FILES = ("style.css", "api.js", "app.js", "options.css", "options-view.js", "unknown-view.js", "glyphs-view.js", "answers-view.js",
             "regex-view.js", "deaths-view.js")
# index.html에서 데이터를 부르는 줄의 자리. 개발용 web/index.html은 모의 데이터 줄(MOCK_SLOT)이고, 실행 파일에 넣는
# index.html은 그 줄을 뺀 자리 표시(PACKED_SLOT, tools/build_exe.py가 바꿈. docs/distribution.md). 어느 쪽이든 바꿔 쓴다
MOCK_SLOT = '<script src="mock-data.js"></script>'
PACKED_SLOT = "<!-- tracker-data -->"


def icon_png():
    """화면의 아이콘(index.html이 부르는 icon.png). 트레이 아이콘과 같은 그림을 그려서 만든다(저장소에 그림 파일을 두지 않는다)."""
    from .tray import icon_png as draw_png
    return draw_png(64)


def fill_slot(page, replacement):
    """index.html의 데이터 자리(MOCK_SLOT 또는 PACKED_SLOT)를 replacement로 바꾼다. 없으면 ValueError."""
    for slot in (MOCK_SLOT, PACKED_SLOT):
        if slot in page:
            return page.replace(slot, replacement)
    raise ValueError("web/index.html에서 데이터를 부르는 줄(mock-data.js)을 찾지 못했습니다.")


def prices_block(basis, league, min_unit_divine):
    """docs/web-api.md의 prices. report.basis_lines와 같은 내용."""
    times = sorted(t for (lg, _), t in basis.times.items() if lg == league)
    stale = [c for lg, c in basis.stale if lg == league and (lg, c) in basis.times]
    return {
        "state": "none" if not times else "stale" if stale else "fresh",
        "source": "poe.ninja",
        "from": times[0] if times else None,
        "to": times[-1] if times else None,
        "stale_categories": stale,
        "missing_categories": [c for lg, c in basis.missing if lg == league],
        "error": basis.error,
        "min_unit_divine": min_unit_divine,
    }


def _info(text):
    """저장된 해석 결과(JSON). 없거나 읽지 못하면 None(원문은 따로 보인다)."""
    try:
        value = json.loads(text) if text else None
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _mod_texts(info):
    return [m["text"] for m in info.get("mods") or [] if isinstance(m, dict) and m.get("text")]


def tablet_view(info, tablet_id=None):
    """서판 해석 결과를 화면에 보일 요약으로(docs/web-api.md TabletView). 해석이 없으면 이름만 '서판'.
    tablet_id: tablets.id(편집 화면이 떼기에 쓴다)."""
    if not info:
        return {"id": tablet_id, "name": "서판", "item_name": None, "rarity": None, "type": None, "uses": None,
                "mods": []}
    name = tablet_label(info)
    return {"id": tablet_id, "name": name,
            "item_name": info.get("name") if info.get("name") not in (None, name) else None,
            "rarity": info.get("rarity_text"), "type": info.get("tablet_type"), "uses": info.get("uses"),
            "mods": _mod_texts(info)}


def waystone_view(info):
    """경로석 해석 결과를 화면에 보일 요약으로(docs/web-api.md WaystoneView). 해석이 없으면 None."""
    if not info:
        return None
    summary = [[s[0], s[2]] for s in info.get("summary") or [] if isinstance(s, (list, tuple)) and len(s) >= 3]
    return {"tier": info.get("tier"), "rarity": info.get("rarity_text"), "name": info.get("name"),
            "summary": summary, "mods": _mod_texts(info)}


def image_grid(g):
    """captures.grid(화면 좌표)를 이미지 좌표로."""
    return {"x": g["x"] - g.get("left", 0), "y": g["y"] - g.get("top", 0), "pitch": g["pitch"],
            "cols": g["cols"], "rows": g["rows"]}


def grid_size(g):
    """이미지가 없을 때 격자로 계산한 이미지 크기(둘레 8픽셀 포함)."""
    return (round(g["x"] + (g["cols"] - 1) * g["pitch"]) + round(g["pitch"]) + 8,
            round(g["y"] + (g["rows"] - 1) * g["pitch"]) + round(g["pitch"]) + 8)


class Builder:
    """묶음 하나씩 응답을 만든다. 시세 상태(prices)는 리그마다 한 번만 계산한다."""

    def __init__(self, db, basis=None, current_league="", min_unit_divine=0.0, captures_dir=None, image_base="",
                 editable=False):
        self.db = db
        self.regexes = []                   # 정규식 목록(regexes.py). 읽기 전용 화면에 함께 싣는다
        self.editable = editable            # 편집 서버(editserver.py): 판 상세에 보상 줄(rewards)을 함께 싣는다
        self.basis = basis or PriceBasis()
        self.current = current_league or ""
        self.min_unit = min_unit_divine
        self.captures_dir = captures_dir
        self.image_base = image_base        # 화면 폴더에서 captures 폴더로 가는 상대 주소(끝에 /)
        self.masters = []                   # 아틀라스 대가 목록 [{id, name}](masters.choices, stats와 편집 서버가 넣는다)
        self.marks = None                   # 글자 기준 모양의 상태(stats가 넣는다. marks_files.status)
        self._prices = {}
        self._priced = {}

    # ---- 읽기 (묶음 단위)

    def batches(self):
        """묶음 목록(작은 행). DB 커서를 그대로 돌려주지 않고 묶음 머리만 읽는다."""
        return [dict(zip(("id", "league", "started_at", "closed_at", "source", "name"), row)) for row in self.db.execute(
            "SELECT id, league, started_at, closed_at, source, name FROM batches ORDER BY id")]

    def run_ids_by_batch(self):
        """{묶음 id: [판 id(묶음 안의 순서)]}를 묶음 순서대로 하나씩 내준다. 판 번호만 한 번 훑는다(묶음마다 runs 표를
        다시 훑지 않게. runs에는 batch_id 색인이 없다)."""
        current, ids = None, []
        for bid, rid in self.db.execute(
                "SELECT batch_id, id FROM runs WHERE status IN (?, ?, ?) ORDER BY batch_id, started_at, id", SHOWN):
            if bid != current:
                if current is not None:
                    yield current, ids
                current, ids = bid, []
            ids.append(rid)
        if current is not None:
            yield current, ids

    def _read(self, bid, run_ids=None):
        """묶음 하나의 판, 캡처, 보상, 서판 원문. run_ids: 그 묶음의 판 번호(순서대로). 없으면 찾는다."""
        cols = ("id", "batch_id", "area", "level", "seed", "started_at", "ended_at", "seconds", "deaths", "status",
                "waystone", "waystone_info", "source", "master", "died")
        if run_ids is None:
            run_ids = [rid for (rid,) in self.db.execute(
                "SELECT id FROM runs WHERE batch_id=? AND status IN (?, ?, ?) ORDER BY started_at, id", (bid, *SHOWN))]
        by_id = {}
        for chunk in _chunks(run_ids):
            for row in self.db.execute(
                    f"SELECT {', '.join(cols)}, {AREA_NAME} FROM runs"
                    f" WHERE id IN ({', '.join('?' * len(chunk))})", chunk):
                by_id[row[0]] = dict(zip((*cols, "area_name"), row))
        runs = [by_id[rid] for rid in run_ids if rid in by_id]
        # 캡처와 보상은 그 묶음의 판·캡처 번호로 찾는다(색인을 쓴다. 표 전체를 훑지 않는다)
        caps, rewards = {}, {}
        for chunk in _chunks(run_ids):
            for row in self.db.execute(
                    "SELECT run_id, id, taken_at, image, grid, analyzed_at, unknown, source, excluded FROM captures"
                    f" WHERE run_id IN ({', '.join('?' * len(chunk))}) ORDER BY id", chunk):
                caps.setdefault(row[0], []).append(dict(zip(("id", "taken_at", "image", "grid", "analyzed_at",
                                                             "unknown", "source", "excluded"), row[1:])))
        cap_ids = sorted(c["id"] for cs in caps.values() for c in cs)
        cols = ("id", "capture_id", "row", "col", "item_id", "category", "name", "count", "guess", "source", "rows", "cols", "remembered")
        for chunk in _chunks(cap_ids):
            for row in self.db.execute(
                    f"SELECT {', '.join(cols)} FROM rewards WHERE capture_id IN ({', '.join('?' * len(chunk))})"
                    " ORDER BY capture_id, row, col", chunk):
                rewards.setdefault(row[1], []).append(dict(zip(cols, row)))
        rows = self.db.execute("SELECT id, text, info FROM tablets WHERE batch_id=? ORDER BY id", (bid,)).fetchall()
        texts = [t for _, t, _ in rows]
        tablets = ("\n\n".join(texts) if texts else None, [tablet_view(_info(i), tid) for tid, _, i in rows])
        return runs, caps, rewards, tablets

    # ---- 계산

    def use_basis(self, basis):
        self.basis = basis
        self._prices.clear()
        self._priced.clear()

    def prices(self, league):
        if league not in self._prices:
            self._prices[league] = prices_block(self.basis, league, self.min_unit)
            self._priced[league] = self.basis.has(league)
        return self._prices[league]

    def _is_priced(self, league):
        self.prices(league)
        return self._priced[league]

    def _unit(self, league, category, item_id):
        return self.basis.prices.get((league, category, item_id))

    def item_totals(self, league, rewards):
        priced = self._is_priced(league)
        out = {}
        for w in rewards:
            if w["item_id"] is None or w["count"] is None:
                continue
            key = (w["category"], w["item_id"])
            if key not in out:
                unit = self._unit(league, w["category"], w["item_id"]) if priced else None
                out[key] = {"item_id": w["item_id"], "category": w["category"], "name": w["name"], "count": 0,
                            "unit_divine": unit[0] if unit else None, "unit_chaos": unit[1] if unit else None,
                            "divine": None, "chaos": None, "excluded": bool(unit and unit[0] < self.min_unit)}
            out[key]["count"] += w["count"]
        items = list(out.values())
        for it in items:
            if it["unit_divine"] is not None and not it["excluded"]:
                it["divine"] = it["count"] * it["unit_divine"]
                it["chaos"] = it["count"] * (it["unit_chaos"] or 0)
        items.sort(key=lambda it: (-(it["divine"] if it["divine"] is not None else -1), -it["count"],
                                   it["name"] or ""))
        return items

    def run_summary(self, league, run, number, caps, rewards):
        """caps에는 손으로 추가한 판의 보상 자리(source='manual', 이미지 없음)도 있다. 화면의 캡처 수에는 넣지 않는다."""
        shots = [c for c in caps if not c.get("source")]
        status = run["status"]
        if status == COMPLETED and not caps:
            status = "pending"
        divine = chaos = unpriced = None
        if status == COMPLETED and self._is_priced(league):
            divine = chaos = 0.0
            unpriced = 0
            for w in rewards:
                if w["item_id"] is None or w["count"] is None:
                    continue
                unit = self._unit(league, w["category"], w["item_id"])
                if unit is None:
                    unpriced += 1
                elif unit[0] >= self.min_unit:
                    divine += w["count"] * unit[0]
                    chaos += w["count"] * (unit[1] or 0)
        kinds = excluded_kinds(c.get("excluded") for c in caps)
        return {
            "id": run["id"], "batch_id": run["batch_id"], "number": number, "area": run["area"],
            "area_name": run.get("area_name"),      # 게임이 로그에 적은 맵 이름. None이면 아직 모름(지역 ID를 보인다)
            "level": run["level"], "seed": run["seed"], "started_at": run["started_at"],
            "ended_at": run["ended_at"], "seconds": run["seconds"], "deaths": run["deaths"], "status": status,
            "died": bool(run.get("died")) and status != ACTIVE,     # 죽어서 끝난 판(맵 안이면 아직 모른다)
            "captures": len(shots), "last_capture_at": max((c["taken_at"] for c in shots), default=None),
            "analyzed": bool(caps) and all(c["analyzed_at"] is not None for c in caps),
            "unknown_cells": sum(c["unknown"] or 0 for c in caps),
            "excluded_cells": sum(n for k, n in kinds.items() if k != "large"),     # 보상에서 뺀 한 칸짜리(경로석·서판·주얼)
            "excluded_kinds": kinds,        # 종류마다 센 것. "large"는 여러 칸짜리(장비)의 개수
            "unpriced_cells": unpriced, "divine": divine, "chaos": chaos, "waystone": run["waystone"],
            "waystone_info": waystone_view(_info(run.get("waystone_info"))),
            "source": run.get("source"), "master": run.get("master"),      # 대가 id. None이면 모름
        }

    @staticmethod
    def in_totals(r):
        """묶음 합계에 드는 판: 캡처를 모두 분석한 완료 판(분석 전 판은 뺀다, 사용자 결정 2026-12-09)."""
        return r["status"] == COMPLETED and r["analyzed"]

    def batch_summary(self, batch, runs, tablets):
        """tablets: (원문들을 빈 줄로 이은 것, [TabletView])."""
        text, tablet_list = tablets if isinstance(tablets, tuple) else (tablets, [])
        counted = [r for r in runs if self.in_totals(r)]
        tiers = [r["waystone_info"]["tier"] for r in counted
                 if r.get("waystone_info") and r["waystone_info"].get("tier") is not None]
        by_master = {}
        for r in counted:
            by_master[r["master"]] = by_master.get(r["master"], 0) + 1
        priced = self._is_priced(batch["league"])
        seconds = sum(r["seconds"] for r in counted)
        divine = sum(r["divine"] or 0 for r in counted) if priced else None
        chaos = sum(r["chaos"] or 0 for r in counted) if priced else None
        per_hour = lambda v: v / (seconds / 3600) if v is not None and seconds else None
        unanalyzed = sum(1 for r in runs if r["status"] == COMPLETED and not r["analyzed"])
        return {
            "id": batch["id"], "name": batch.get("name"), "league": batch["league"], "started_at": batch["started_at"],
            "closed_at": batch["closed_at"], "source": batch.get("source"),
            "status": "open" if batch["closed_at"] is None else "unanalyzed" if unanalyzed else "done",
            "run_count": len(counted), "died_count": sum(1 for r in counted if r["died"]),     # 합계에 든 판 가운데 사망한 판
            "skipped_count": sum(1 for r in runs if r["status"] == SKIPPED),
            "seconds": seconds, "divine": divine, "chaos": chaos,
            "divine_per_hour": per_hour(divine), "chaos_per_hour": per_hour(chaos),
            "unknown_cells": sum(r["unknown_cells"] for r in counted),
            "excluded_cells": sum(r["excluded_cells"] for r in counted),
            "excluded_kinds": {k: sum(r["excluded_kinds"].get(k, 0) for r in counted)
                               for k in sorted({k for r in counted for k in r["excluded_kinds"]})},
            "unpriced_cells": sum(r["unpriced_cells"] or 0 for r in counted) if priced else None,
            "unanalyzed_runs": unanalyzed, "tablets": text, "tablet_list": tablet_list,
            # 합계에 든 판 중 경로석을 등록한 판 수와 등급 범위(묶음끼리 비교할 때 조건을 보려고)
            "waystones": {"registered": sum(1 for r in counted if r.get("waystone_info")), "runs": len(counted),
                          "tier_min": min(tiers, default=None), "tier_max": max(tiers, default=None)},
            # 합계에 든 판의 대가별 판 수(많은 순, 모름은 id가 None이고 맨 뒤)
            "masters": [{"id": k, "runs": n} for k, n in sorted(
                by_master.items(), key=lambda kv: (kv[0] is None, -kv[1], kv[0] or ""))],
        }

    def capture_view(self, c):
        g = json.loads(c["grid"])
        name = os.path.basename(c["image"] or "")      # 기록의 파일 이름만 쓴다(경로가 섞여 있어도)
        size = png_size(os.path.join(self.captures_dir, name)) if self.captures_dir and name else None
        width, height = size or grid_size(image_grid(g))
        return {"id": c["id"], "taken_at": c["taken_at"], "analyzed_at": c["analyzed_at"],
                "unknown_cells": c["unknown"], "image_url": self.image_base + quote(name),
                "width": width, "height": height, "grid": image_grid(g)}

    # ---- 묶음 하나

    def batch_files(self, batch, run_ids=None):
        """묶음 하나의 (묶음 요약, 묶음 상세 응답, {판 id: 판 상세 응답})."""
        league = batch["league"]
        name = league or ""
        prices = self.prices(league)
        runs, caps, rewards, tablets = self._read(batch["id"], run_ids)
        summaries, details = [], []
        for n, run in enumerate(runs, 1):
            run_caps = caps.get(run["id"], [])
            run_rewards = [w for c in run_caps for w in rewards.get(c["id"], [])]
            s = self.run_summary(league, run, n, run_caps, run_rewards)
            summaries.append(s)
            details.append((s, run_caps, run_rewards))
        summary = self.batch_summary(batch, summaries, tablets)
        counted = [w for s, _, rw in details if self.in_totals(s) for w in rw]
        batch_resp = {"league": name, "prices": prices, "masters": self.masters, "batch": summary, "runs": summaries,
                      "items": self.item_totals(league, counted)}
        run_resps = {}
        for s, run_caps, run_rewards in details:
            unknown = [{"id": w["id"], "capture_id": w["capture_id"], "row": w["row"], "col": w["col"],
                        "kind": "item" if w["item_id"] is None else "count", "name": w["name"],
                        "guess": w["guess"], "count": w["count"], "rows": w["rows"] or 1, "cols": w["cols"] or 1}
                       for w in run_rewards if w["item_id"] is None or w["count"] is None]
            resp = {"league": name, "prices": prices, "masters": self.masters, "run": s,
                    "captures": [self.capture_view(c) for c in run_caps if not c.get("source")],
                    "items": self.item_totals(league, run_rewards), "unknown": unknown,
                    "excluded": [{"capture_id": c["id"], "row": row, "col": col, "kind": kind, "rows": rows, "cols": cols}
                                 for c in run_caps for row, col, kind, rows, cols in excluded_list(c.get("excluded"))]}
            if self.editable:       # 편집 화면: 보상 줄 하나하나(고치고 지울 단위)
                resp["rewards"] = [{k: w[k] for k in ("id", "capture_id", "row", "col", "item_id", "category", "name",
                                                       "count", "guess", "source")}
                                   | {"rows": w["rows"] or 1, "cols": w["cols"] or 1, "remembered": bool(w["remembered"])}
                                   for w in run_rewards]
            run_resps[str(s["id"])] = resp
        return summary, batch_resp, run_resps

    def index(self, lists, run_batch):
        """data.js의 내용(목록 수준). lists: {리그: [묶음 요약]}."""
        batches = {name: {"league": name, "prices": self.prices(league), "masters": self.masters,
                          "batches": items}
                   for name, (league, items) in lists.items()}
        if self.current not in batches:         # 묶음이 없어도 지금 리그는 목록에 넣는다
            batches[self.current] = {"league": self.current, "prices": self.prices(self.current),
                                     "masters": self.masters, "batches": []}
        leagues = {"current": self.current,
                   "leagues": [{"name": k, "batches": len(v["batches"])} for k, v in batches.items()]}
        if self.marks is not None:      # 글자 기준 모양의 상태(marks_files.status). 화면이 없으면 안내한다
            leagues["marks"] = self.marks
        return {"leagues": leagues, "batches": batches, "run_batch": run_batch,
                "empty_prices": prices_block(PriceBasis(), "", self.min_unit)}


def _chunks(ids, size=500):
    for i in range(0, len(ids), size):
        yield ids[i:i + size]


def url_path(target, start):
    """start 폴더에서 target 폴더로 가는 상대 주소(끝에 /). 드라이브가 다르면 file:// 주소."""
    try:
        rel = os.path.relpath(target, start)
    except ValueError:
        from pathlib import Path
        return Path(target).resolve().as_uri() + "/"
    return "/".join(quote(p) for p in rel.split(os.sep)) + "/"


BATCH_FILE = re.compile(r"^batch-(\d+)\.js$")


def write_site(out_dir, web_dir, builder, generated_at):
    """화면 폴더를 만든다. web/의 파일 복사, index.html(mock-data.js 대신 data.js), 묶음 파일들, 마지막에 data.js.
    묶음 하나씩 만들고 쓰고 버린다. index.html 경로."""
    os.makedirs(out_dir, exist_ok=True)
    for name in WEB_FILES:
        shutil.copyfile(os.path.join(web_dir, name), os.path.join(out_dir, name))
    with open(os.path.join(web_dir, "index.html"), encoding="utf-8") as f:
        page = f.read()
    page = page.replace(f"<title>{TITLE}</title>", f"<title>{READ_ONLY_TITLE}</title>")
    _write(os.path.join(out_dir, "index.html"), fill_slot(page, '<script src="data.js"></script>'))
    with open(os.path.join(out_dir, "icon.png"), "wb") as f:
        f.write(icon_png())
    lists, run_batch, written = {}, {}, set()
    runs_of = builder.run_ids_by_batch()        # 묶음 순서대로 함께 넘긴다
    pending = next(runs_of, None)
    for batch in builder.batches():
        while pending is not None and pending[0] < batch["id"]:
            pending = next(runs_of, None)       # 묶음 표에 없는 묶음의 판(있으면 안 되지만)
        run_ids = []
        if pending is not None and pending[0] == batch["id"]:
            run_ids, pending = pending[1], next(runs_of, None)
        summary, batch_resp, run_resps = builder.batch_files(batch, run_ids)
        name = f"batch-{batch['id']}.js"
        body = _json({"generated_at": generated_at, "batch": batch_resp, "runs": run_resps})
        _write(os.path.join(out_dir, name),
               f"(window.TRACKER_BATCHES = window.TRACKER_BATCHES || {{}})[{batch['id']}] = {body};\n")
        written.add(name)
        lists.setdefault(batch["league"] or "", (batch["league"], []))[1].append(summary)
        for rid in run_resps:
            run_batch[rid] = batch["id"]
        del batch_resp, run_resps           # 다음 묶음 전에 버린다
    write_options(out_dir, builder, generated_at)
    write_unknown(out_dir, builder, generated_at)
    write_deaths(out_dir, builder, generated_at)
    data = dict(builder.index(lists, run_batch), generated_at=generated_at, regexes=builder.regexes)
    _write(os.path.join(out_dir, "data.js"),
           "/* python -m tracker stats가 만든 파일. 고치지 마세요(다음 stats 때 다시 만듭니다). */\n"
           f"window.TRACKER_DATA = {_json(data)};\n")
    for name in os.listdir(out_dir):        # 지금 목록에 없는 묶음 파일(지운 묶음, 예전 기록)
        if BATCH_FILE.match(name) and name not in written:
            os.remove(os.path.join(out_dir, name))
    return os.path.join(out_dir, "index.html")


def write_options(out_dir, builder, generated_at):
    """옵션 분석(options_report)을 options.js(window.TRACKER_OPTIONS)로 쓴다. 화면이 옵션 분석을 열 때만 읽는다.
    leagues: 리그마다 모든 묶음의 분석."""
    body = _json(options_file(builder.db, builder.basis, builder.min_unit, builder.prices, generated_at,
                              builder.masters))
    _write(os.path.join(out_dir, "options.js"), f"window.TRACKER_OPTIONS = {body};\n")


def options_file(db, basis, min_unit, prices, generated_at, masters=()):
    """options.js의 내용 {generated_at, settings, masters, leagues}. masters: 대가 목록 [{id, name}]. prices(리그 또는 None) -> 시세 상태(prices_block).
    모의 화면의 mock-options.js(tests/options_fixture.py)도 이것으로 만든다."""
    from . import options_report
    leagues = {name: dict(rep, league=name, prices=prices(name or None))
               for name, rep in options_report.build(db, basis, min_unit).items()}
    return {"generated_at": generated_at, "settings": options_report.settings(), "masters": list(masters),
            "leagues": leagues}


def write_deaths(out_dir, builder, generated_at):
    """리그별 사망한 판(deaths_report)을 deaths.js(window.TRACKER_DEATHS)로 쓴다. 화면이 그 탭을 열 때만 읽는다."""
    from . import deaths_report
    body = _json({"generated_at": generated_at, "masters": builder.masters, "leagues": deaths_report.build(builder.db)})
    _write(os.path.join(out_dir, "deaths.js"), f"window.TRACKER_DEATHS = {body};\n")


def write_unknown(out_dir, builder, generated_at, log=None):
    """리그별 모름 칸 몰아 보기(unknown_cells)를 unknown.js(window.TRACKER_UNKNOWN)로 쓴다. 화면이 그 탭을 열 때만 읽는다.
    칸의 그림 서명은 처음 한 번 캡처 이미지에서 내고 DB의 cell_sigs 표에 남긴다(다음 stats와 편집 서버가 다시 쓴다)."""
    from . import unknown_cells
    memo = {}
    leagues = {name: unknown_cells.build(builder.db, name, builder.capture_view, builder.captures_dir, memo,
                                         persist=True, log=log)
               for name in unknown_cells.leagues(builder.db)}
    body = _json({"generated_at": generated_at, "leagues": leagues})
    _write(os.path.join(out_dir, "unknown.js"), f"window.TRACKER_UNKNOWN = {body};\n")


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)
