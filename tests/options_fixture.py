"""옵션 분석 시험용 가짜 기록. 실제 기록이 아니고 게임 문구도 아니다("모의 옵션 가 #%" 같은 자리 표시).

- synthetic(db, ...): Store가 만든 빈 DB에 묶음·판·캡처·보상·서판·경로석 해석 결과를 넣는다. 몇몇 옵션은 일부러
  가치를 올리거나 내려서(효과) 화면에서 차이가 보이게 한다.
- mock_options(): web/mock-options.js의 내용(파이썬 options_report로 계산한 모의 응답). 이 파일을 직접 돌리면
  web/mock-options.js를 다시 쓴다: python tests/options_fixture.py
"""
import json
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (문구 틀, 수치 범위들, 시간당 가치에 곱할 효과). 자리 표시 문구다
TABLET_TYPES = [("모의 서판 종류 가: 지도에 모의 상자 #개 추가", "모의 서판 가"),
                ("모의 서판 종류 나: 지도에 모의 제단 #개 추가", "모의 서판 나"),
                ("모의 서판 종류 다: 지도에 모의 균열 #개 추가", "모의 서판 다")]
TABLET_MODS = [("모의 옵션 가: 몬스터 수 #% 증가", [(10, 20)], 1.25),
               ("모의 옵션 나: 아이템 수량 #% 증가", [(5, 12)], 1.10),
               ("모의 옵션 다: 몬스터 피해 #% 증가", [(15, 30)], 0.95),
               ("모의 옵션 라: 모의 상자에서 #~#개 추가로 나옴", [(1, 2), (3, 5)], 1.0),
               ("모의 옵션 마: 정예 몬스터 #% 증가", [(8, 16)], 1.05),
               ("모의 옵션 바: 이동 속도 #% 감소", [(5, 10)], 0.90)]
WAYSTONE_MODS = [("모의 경로석 옵션 가: 몬스터 무리 규모 #% 증가", [(10, 30)], 1.15),
                 ("모의 경로석 옵션 나: 희귀 몬스터 #% 증가", [(20, 40)], 1.08),
                 ("모의 경로석 옵션 다: 몬스터 생명력 #% 증가", [(20, 40)], 1.0),
                 ("모의 경로석 옵션 라: 플레이어 회복 #% 감소", [(20, 50)], 0.97),
                 ("모의 경로석 옵션 마: 몬스터가 #% 확률로 추가 투사체", [(10, 20)], 1.0)]
GRID = json.dumps({"x": 8, "y": 8, "pitch": 53, "cols": 10, "rows": 5, "left": 0, "top": 0})
ITEMS = [("mock-currency-a", "Currency", 0.0005, 8), ("mock-currency-g", "Currency", 0.17, 1),
         ("mock-material-a", "Verisium", 0.18, 1), ("mock-currency-i", "Currency", 0.85, 0)]


MASTERS = [{"id": "doryani", "name": "도리아니"}, {"id": "jado", "name": "자도"}, {"id": "hilda", "name": "힐다"}]


def _mod(template, ranges, rng):
    values = [rng.randint(lo, hi) for lo, hi in ranges]
    text = template
    for v in values:
        text = text.replace("#", str(v), 1)
    return {"template": template, "text": text, "values": values, "ranges": [list(r) for r in ranges],
            "kind": "prefix", "affix": None, "tier": None}


def tablet_info(rng):
    t_key, t_name = rng.choice(TABLET_TYPES)
    mods = [_mod(tpl, rg, rng) for tpl, rg, _ in rng.sample(TABLET_MODS, rng.randint(1, 3))]
    return {"kind": "tablet", "name": t_name, "base": t_name, "rarity_text": "마법", "tablet_type": t_key,
            "tablet_key": t_key, "uses": rng.randint(1, 10), "mods": mods}


def waystone_info(rng):
    mods = [_mod(tpl, rg, rng) for tpl, rg, _ in rng.sample(WAYSTONE_MODS, rng.randint(2, 4))]
    return {"kind": "waystone", "name": "모의 경로석", "tier": rng.randint(14, 16), "rarity_text": "희귀",
            "summary": [], "mods": mods}


def _effect(infos, table):
    effect = 1.0
    templates = {m["template"] for i in infos for m in i.get("mods") or []}
    for tpl, _, e in table:
        if tpl in templates:
            effect *= e
    return effect


def synthetic(db, batches=50, runs_per_batch=10, seed=20261210, league="Standard", unanalyzed_every=37,
              tablet_chance=0.8, waystone_chance=0.7, rewards_per_run=20,
              masters=()):
    """가짜 기록을 넣는다. 반환: 넣은 판 수."""
    # masters: 판에 차례로 돌려 가며 적을 대가 id들(None이면 모름). 5판마다 다음 것으로 바꾼다. 효과는 없다
    rng = random.Random(seed)
    run_n = 0
    for b in range(batches):
        day = 1 + b // 20
        start = f"2026-12-{day:02d} 20:{b % 60:02d}:00"
        bid = db.execute("INSERT INTO batches (started_at, league, closed_at) VALUES (?, ?, ?)",
                         (start, league, start)).lastrowid
        tablets = []
        if rng.random() < tablet_chance:
            for _ in range(rng.randint(1, 3)):
                info = tablet_info(rng)
                tablets.append(info)
                db.execute("INSERT INTO tablets (league, batch_id, registered_at, text, same_key, info)"
                           " VALUES (?, ?, ?, ?, ?, ?)", (league, bid, start, "(모의 서판 원문)", str(rng.random()),
                                                         json.dumps(info, ensure_ascii=False)))
        t_effect = _effect(tablets, TABLET_MODS)
        for r in range(runs_per_batch):
            run_n += 1
            way = waystone_info(rng) if rng.random() < waystone_chance else None
            effect = t_effect * (_effect([way], WAYSTONE_MODS) if way else 1.0)
            seconds = rng.uniform(150, 330)
            rid = db.execute(
                "INSERT INTO runs (batch_id, area, seed, level, started_at, ended_at, seconds, status, waystone,"
                " waystone_info, master) VALUES (?, ?, ?, 80, ?, ?, ?, 'completed', ?, ?, ?)",
                (bid, f"MapSample{r % 5}", run_n, start, start, seconds, "(모의 경로석 원문)" if way else None,
                 json.dumps(way, ensure_ascii=False) if way else None,
                 masters[(run_n - 1) // 5 % len(masters)] if masters else None)).lastrowid
            analyzed = None if unanalyzed_every and run_n % unanalyzed_every == 0 else "2026-12-10 00:00:00"
            cid = db.execute("INSERT INTO captures (run_id, taken_at, image, grid, analyzed_at, unknown)"
                             " VALUES (?, ?, 'x.png', ?, ?, 0)", (rid, start, GRID, analyzed)).lastrowid
            if analyzed is None:
                continue
            rows = []
            for k in range(rewards_per_run):
                item, cat, _, weight = ITEMS[0] if rng.random() < 0.8 else rng.choice(ITEMS[1:3])
                count = max(1, round(rng.randint(1, 6) * effect * (seconds / 240)))
                rows.append((cid, k // 10, k % 10, item, cat, item, count))
            if rng.random() < 0.02 * effect:            # 가끔 큰 드롭
                rows.append((cid, 4, 9, "mock-currency-i", "Currency", "mock-currency-i", rng.randint(1, 3)))
            db.executemany("INSERT INTO rewards (capture_id, row, col, item_id, category, name, count)"
                           " VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    return run_n


def basis(league="Standard"):
    from tracker.pricing import PriceBasis
    b = PriceBasis()
    for item, cat, unit, _ in ITEMS:
        b.prices[league, cat, item] = (unit, unit * 6.0)
        b.times[league, cat] = "2026-12-10 12:00:00"
    return b


def mock_options():
    """web/mock-options.js에 넣을 것: 시세가 있을 때와 없을 때의 응답."""
    sys.path.insert(0, ROOT)
    from tracker import webdata
    from tracker.pricing import PriceBasis
    from tracker.store import Store
    store = Store(":memory:", "Standard")
    synthetic(store.db, batches=24, runs_per_batch=10, seed=20261209,
              masters=("doryani", "jado", "doryani", "hilda", "jado", None))
    out = {}
    for key, b in (("priced", basis()), ("unpriced", PriceBasis())):
        out[key] = webdata.options_file(store.db, b, 0, lambda league, b=b: webdata.prices_block(b, league, 0),
                                        "모의 데이터", masters=MASTERS)
    return out


HEADER = """/* 모의 옵션 분석. 실제 기록이 아니다. 옵션 문구도 게임 문구가 아닌 자리 표시다.
 * tests/options_fixture.py가 가짜 기록을 만들어 tracker/options_report.py로 계산한 것이다(고치지 말고 다시 만든다:
 * python tests/options_fixture.py). 모의 묶음 목록(mock-data.js)과는 다른 가짜 기록이라 묶음 번호가 맞지 않는다.
 * api.js의 모의 구현이 옵션 분석 화면을 처음 열 때 읽는다.
 */
"""


def mock_file_text():
    return HEADER + "window.TrackerMockOptions = " + json.dumps(mock_options(), ensure_ascii=False, indent=1) + ";\n"


if __name__ == "__main__":
    with open(os.path.join(ROOT, "web", "mock-options.js"), "w", encoding="utf-8", newline="\n") as f:
        f.write(mock_file_text())
    print("web/mock-options.js를 다시 썼습니다.")
