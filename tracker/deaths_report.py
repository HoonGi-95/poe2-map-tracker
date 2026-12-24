"""사망한 판의 목록과 경로석 옵션별 사망률(통계 화면의 [사망], 사용자 결정 2026-12-25). 상관일 뿐 인과가 아니다.

- 끝난 판을 모두 본다(캡처하지 않아 통계에서 뺀 판도). 끝을 모르는 판(abandoned)과 맵 안의 판은 넣지 않는다.
- 옵션은 옵션 비교(options_report)와 같이 해석된 문구의 틀로 센다. 경로석을 등록하지 않은 판은 '경로석 모름'으로 따로 센다.
- 사망률에는 이 기능이 들어온 뒤의 판만 넣는다(runs.death_rated, 산 판도 죽은 판도). 그 전에는 죽은 판을 기록에서 지웠으므로
  그때의 판을 넣으면 사망률이 틀어진다. 그 전의 판은 수만 알리고(old_runs), 사망한 판이면 목록에 old로 표시해 넣는다.
- 죽었다가 같은 맵에 다시 들어가(또는 체크포인트에서) 살아 나온 판은 사망이 아니라 revived로 따로 센다(runs.deaths가 1 이상인 산 판).
- 죽었는지는 판 판정(runs.py)을 그대로 쓴다. 파티원의 죽음이 내 죽음으로 잡힐 수 있다(docs/run-tracking.md).
watch는 이 모듈을 부르지 않는다. 응답 모양은 docs/web-api.md의 "사망한 판".
"""
from .options_report import MIN_RUNS, _info, _mods
from .runs import ACTIVE, COMPLETED
from .store import AREA_NAME, SKIPPED
from .webdata import tablet_view, waystone_view


def empty(league):
    return {"league": league, "min_runs": MIN_RUNS, "old_runs": 0, "all": _count(0, 0, 0), "waystone": _count(0, 0, 0),
            "no_waystone": _count(0, 0, 0), "options": [], "deaths": []}


def _count(runs, died, revived):
    return {"runs": runs, "died": died, "revived": revived, "rate": died / runs if runs else None, "few": runs < MIN_RUNS}


def build(db, league=None):
    """{리그: 응답}. league를 주면 그 리그만(NULL과 ""는 같은 '리그 기록 없음')."""
    heads, out, tallies = {}, {}, {}
    for bid, name, lg, closed in db.execute("SELECT id, name, league, closed_at FROM batches ORDER BY id"):
        lg = lg or ""
        if league is None or lg == league:
            heads[bid] = {"name": name, "league": lg, "open": closed is None}
            if lg not in out:
                out[lg], tallies[lg] = empty(lg), {"with": [0, 0, 0], "without": [0, 0, 0], "options": {}}
    # 판 번호는 묶음 상세와 같게 센다(webdata.SHOWN: 맵 안의 판도 차례를 차지한다)
    for (rid, bid, area, area_name, level, started, ended, seconds, info, master, source, died, deaths, rated, status, number, captures,
         waiting) in db.execute(
            f"SELECT id, batch_id, area, {AREA_NAME}, level, started_at, ended_at, seconds, waystone_info, master, source, died, deaths, death_rated, status,"
            " ROW_NUMBER() OVER (PARTITION BY batch_id ORDER BY started_at, id),"
            " (SELECT COUNT(*) FROM captures c WHERE c.run_id = runs.id),"
            " (SELECT COUNT(*) FROM captures c WHERE c.run_id = runs.id AND c.analyzed_at IS NULL)"
            " FROM runs WHERE status IN (?, ?, ?) ORDER BY started_at, id", (COMPLETED, SKIPPED, ACTIVE)):
        head = heads.get(bid)
        if head is None or status == ACTIVE:
            continue
        rep, tally = out[head["league"]], tallies[head["league"]]
        info = _info(info)
        one = (1, int(bool(died)), int(not died and deaths > 0))
        if rated:
            side = tally["with" if info else "without"]
            side[:] = [a + b for a, b in zip(side, one)]
        else:
            rep["old_runs"] += 1
        seen = set()
        for template, values in _mods(info or {}) if rated else ():
            o = tally["options"].setdefault(template, {"n": [0, 0, 0], "ranges": []})
            if template not in seen:        # 같은 틀의 옵션이 둘이어도 판은 하나
                seen.add(template)
                o["n"] = [a + b for a, b in zip(o["n"], one)]
            for i, v in enumerate(values):
                if i < len(o["ranges"]):
                    lo, hi = o["ranges"][i]
                    o["ranges"][i] = [min(lo, v), max(hi, v)]
                else:
                    o["ranges"].append([v, v])
        if died:
            rep["deaths"].append({
                "id": rid, "batch_id": bid, "batch_name": head["name"], "batch_open": head["open"], "number": number,
                "area": area, "area_name": area_name, "level": level, "started_at": started, "ended_at": ended, "seconds": seconds,
                "master": master, "source": source, "waystone_info": waystone_view(info), "old": not rated,
                # 묶음 상세의 status와 같은 뜻에 분석 전(unanalyzed)을 더한 것. counted만 묶음 합계와 옵션 비교에 든다
                "state": "skipped" if status == SKIPPED else "pending" if not captures else "unanalyzed" if waiting else "counted"})
    tablets = {}
    for bid, info in db.execute("SELECT batch_id, info FROM tablets WHERE batch_id IS NOT NULL ORDER BY id"):
        tablets.setdefault(bid, []).append(tablet_view(_info(info))["name"])
    for lg, rep in out.items():
        tally = tallies[lg]
        w, wo = tally["with"], tally["without"]
        rep["waystone"], rep["no_waystone"], rep["all"] = _count(*w), _count(*wo), _count(*(a + b for a, b in zip(w, wo)))
        # 판이 적은 옵션은 뒤로, 그 안에서 사망률이 높은 것부터
        rep["options"] = sorted((dict(_count(*o["n"]), label=k, ranges=o["ranges"]) for k, o in tally["options"].items()),
                                key=lambda o: (o["few"], -o["rate"], -o["runs"], o["label"]))
        rep["deaths"].reverse()             # 최근 것부터
        for d in rep["deaths"]:
            d["tablets"] = tablets.get(d["batch_id"], [])
    return out
